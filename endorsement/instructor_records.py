"""Account-owned issuing-instructor records, separate from a pilot's endorsements."""
from datetime import date, datetime, time, timezone as datetime_timezone
from .models import Endorsement


def instructor_defaults(user):
    values = {'instructor_name': user.get_full_name(), 'instructor_email': user.email,
              'instructor_certificate':user.profile.instructor_certificate_number,
              'issuer_role':user.profile.instructor_kind,
              'instructor_date_type':user.profile.instructor_date_type,
              'instructor_end_date':user.profile.instructor_end_date}
    return values


def retention_until(record):
    # Three years is a minimum. Nothing automatically deletes signed records.
    result = getattr(record, 'test_result', None)
    day = max(record.created_at.date(), result.updated_at.date()) if result else record.created_at.date()
    try:
        return day.replace(year=day.year + 3)
    except ValueError:
        return date(day.year + 3, 2, 28)


def retained_instructor_records(queryset=None, *, today=None):
    """36-month Instructor Records window; signed documents are never removed."""
    from django.db.models import Q
    from django.utils import timezone
    today = today or timezone.localdate()
    # retention_until() keeps the entire anniversary date, including Feb 28
    # for a Feb 29 signing. On a leap-day query, Feb 28 three years earlier
    # has already completed its retention date, so the cutoff is March 1.
    try:
        cutoff = today.replace(year=today.year - 3)
    except ValueError:
        cutoff = date(today.year - 3, 3, 1)
    cutoff = datetime.combine(cutoff, time.min, tzinfo=datetime_timezone.utc)
    queryset = Endorsement.objects.all() if queryset is None else queryset
    return queryset.filter(Q(issuing_instructor=True) | Q(instructor_user__isnull=False)).exclude(kind__in=('LES', 'GND')).filter(
        Q(created_at__gte=cutoff) | Q(test_result__updated_at__gte=cutoff))


def tracks_test_result(record):
    from .catalog import CATALOG
    return (record.issuing_instructor or record.instructor_user_id is not None) and (record.kind == 'A03' or CATALOG[record.kind].get('group') in ('knowledge', 'practical'))


from django import forms
from django.utils import timezone
from logbook.date_formats import DATE_INPUT_FORMATS
from logbook.date_fields import NamedDateInput
from .models import InstructorTestResult


class TestResultCheckboxes(forms.CheckboxSelectMultiple):
    def create_option(self, *args, **kwargs):
        option = super().create_option(*args, **kwargs)
        option['attrs']['class'] = 'form-check-input'
        return option


class SingleTestResultField(forms.MultipleChoiceField):
    def clean(self, value):
        if isinstance(value, str):
            value = [value] if value else []
        values = super().clean(value)
        if len(values) != 1:
            raise forms.ValidationError('Choose one test result.')
        return values[0]


class InstructorTestResultForm(forms.Form):
    outcome = SingleTestResultField(choices=InstructorTestResult.Outcome.choices,
        widget=TestResultCheckboxes, label='Student Test Result')
    first_attempt = forms.BooleanField(required=False, label='First Attempt', widget=forms.CheckboxInput(attrs={'class':'form-check-input'}))
    test_date = forms.DateField(required=False, input_formats=DATE_INPUT_FORMATS,
        widget=NamedDateInput(format='%b %d, %Y', attrs={'class': 'form-control pe-5', 'placeholder': 'Select Date', 'autocomplete':'off', 'data-date-not-future':'true'}), label='Test Date')

    def __init__(self, *args, record=None, **kwargs):
        super().__init__(*args, **kwargs)
        from .catalog import CATALOG
        self.record_kind = record.kind if record else None
        if self.record_kind not in GOLD_SEAL_KINDS:
            self.fields['first_attempt'].widget = forms.HiddenInput()
        if not record or CATALOG[record.kind].get('group') != 'practical':
            self.fields['outcome'].choices = [choice for choice in InstructorTestResult.Outcome.choices if choice[0] != 'discontinued']

    def clean(self):
        data = super().clean()
        day = data.get('test_date')
        if data.get('outcome') != 'pending' and not day:
            self.add_error('test_date', 'Select the test date.')
        if day and day > timezone.localdate():
            self.add_error('test_date', 'Choose today or an earlier date.')
        if self.record_kind not in GOLD_SEAL_KINDS:
            data['first_attempt'] = False
        return data


def test_result_summary(user):
    from decimal import Decimal, ROUND_HALF_UP
    from django.db.models import Count, Q
    from .catalog import CATALOG
    kinds = [kind for kind, row in CATALOG.items() if kind == 'A03' or row.get('group') in ('knowledge', 'practical')]
    from .participants import issued
    counts = InstructorTestResult.objects.filter(endorsement__in=issued(user,Endorsement.objects.all()), endorsement__kind__in=kinds,
        endorsement__replacement__isnull=True, endorsement__invalidation__isnull=True,
        test_date__isnull=False).aggregate(
            passed=Count('pk', filter=Q(outcome='passed')),
            failed=Count('pk', filter=Q(outcome='failed')))
    total = counts['passed'] + counts['failed']
    def percentage(count):
        if not total:
            return None
        value = (Decimal(count) * 100 / total).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)
        return format(value, 'f').rstrip('0').rstrip('.')
    return {**counts, 'total':total, 'passed_percent':percentage(counts['passed']), 'failed_percent':percentage(counts['failed'])}


# Certificate/rating recommendations, excluding prerequisites, completion checks and retests.
GOLD_SEAL_KINDS = ('A20', 'A30', 'A37', 'A39', 'A43', 'A47', 'A48', 'A55', 'A78', 'A79', 'A80', 'A81', 'A82')


def gold_seal_progress(user, today=None):
    from decimal import Decimal, ROUND_HALF_UP
    from dateutil.relativedelta import relativedelta
    today = today or timezone.localdate()
    start = today.replace(day=1) - relativedelta(months=24)
    from .participants import issued
    results = InstructorTestResult.objects.filter(endorsement__in=issued(user,Endorsement.objects.all()), endorsement__kind__in=GOLD_SEAL_KINDS).prefetch_related('history')
    attempts = []
    for result in results:
        history = sorted(result.history.all(), key=lambda event:(event.recorded_at, event.pk))
        first = next((event for event in history if event.first_attempt and event.outcome in ('passed', 'failed')), None)
        first = first or (result if result.first_attempt and result.outcome in ('passed', 'failed') else None)
        if first and first.test_date and start <= first.test_date <= today:
            attempts.append(first)
    total = len(attempts)
    passed = sum(attempt.outcome == 'passed' for attempt in attempts)
    percentage = (Decimal(passed) * 100 / total).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP) if total else None
    return {'total':total, 'passed':passed, 'passed_percent':format(percentage, 'f').rstrip('0').rstrip('.') if percentage is not None else None,
        'remaining':max(0, 10-total), 'performance_met':total >= 10 and passed * 5 >= total * 4,
        'start':start, 'end':today}


def save_test_result(endorsement, cleaned_data):
    """Shared web/native metadata update; never modify the signed document."""
    from django.db import transaction
    from .models import InstructorTestResult, InstructorTestResultEvent
    with transaction.atomic():
        Endorsement.objects.select_for_update().get(pk=endorsement.pk,user=endorsement.user_id)
        row,created = InstructorTestResult.objects.get_or_create(endorsement=endorsement,defaults=cleaned_data)
        if created or (row.outcome,row.test_date,row.first_attempt) != (cleaned_data['outcome'],cleaned_data['test_date'],cleaned_data['first_attempt']):
            if not created:
                row.outcome=cleaned_data['outcome']; row.test_date=cleaned_data['test_date']; row.first_attempt=cleaned_data['first_attempt']
                row.save(update_fields=['outcome','test_date','first_attempt','updated_at'])
            InstructorTestResultEvent.objects.create(record=row,outcome=row.outcome,test_date=row.test_date,first_attempt=row.first_attempt)
    return row
