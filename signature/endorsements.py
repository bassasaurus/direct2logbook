"""Shared BFR/IPC capture, exact-text checks and idempotent signing."""
from datetime import timedelta
import hashlib
import json
from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from logbook.date_fields import NamedDateInput
from logbook.date_formats import DATE_INPUT_FORMATS, display_date
from signature.forms import StrokeSignatureWidget
from signature.strokes import validate_strokes
from signature.encryption import encrypt_payload

TEMPLATE_VERSION = 'FAA-61-65K-2025-11-14-v1'
RESPONSIBILITY = 'The pilot and instructor are responsible for reviewing, retaining, and presenting their endorsement records. Download and keep a copy of each signed endorsement.'
CONSENT = 'I am the instructor named above. I have reviewed this endorsement and sign it to certify the stated completion. Send a copy to the pilot and me.'
GRADES = [(s, s) for s in ('Student Pilot', 'Sport Pilot', 'Recreational Pilot', 'Private Pilot', 'Commercial Pilot', 'Airline Transport Pilot')]


def capture_request_digest(data, flight_index):
    # Normalize capture fields independently of today's mutable flight record.
    form = EndorsementForm(flight=None)
    cleaned = {}
    for name, field in form.fields.items():
        if name == 'signature':
            continue
        value = field.clean(field.widget.value_from_datadict(data, {}, name))
        cleaned[name] = value.isoformat() if hasattr(value, 'isoformat') else str(value) if name == 'submission_id' else value
    return digest({'flight_index': flight_index, 'capture': cleaned})


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def endorsement_text(document):
    base = f"I certify that {document['pilot_name']}, {document['pilot_grade']}, {document['pilot_certificate']}, has satisfactorily completed "
    completed = display_date(document['completed_date'])
    if document['kind'] == 'BFR':
        return base + f'a flight review of 14 CFR § 61.56(a) on {completed}.'
    platform = 'aircraft' if document['platform'] == 'aircraft' else {'FFS': 'full flight simulator', 'FTD': 'flight training device'}[document['platform']]
    return base + f"the instrument proficiency check of 14 CFR § 61.57(d) in a {document['aircraft_model']} {platform} on {completed}."


class EndorsementForm(forms.Form):
    submission_id = forms.UUIDField(widget=forms.HiddenInput)
    kind = forms.ChoiceField(choices=[('BFR', 'Flight Review (BFR)'), ('IPC', 'IPC')], label='Endorsement')
    pilot_name = forms.CharField(max_length=120, label='Pilot Name')
    pilot_grade = forms.ChoiceField(choices=[('', 'Choose Certificate')] + GRADES, label='Pilot Certificate')
    pilot_certificate = forms.CharField(max_length=40, label='Pilot Certificate Number')
    pilot_email = forms.EmailField(label='Pilot Email')
    aircraft_model = forms.CharField(max_length=120, label='Aircraft Type', widget=forms.TextInput(attrs={'readonly': True}))
    instructor_name = forms.CharField(max_length=120, label='Instructor Name')
    instructor_certificate = forms.CharField(max_length=40, label='Instructor Certificate Number')
    instructor_email = forms.EmailField(label='Instructor Email')
    instructor_date_type = forms.ChoiceField(choices=[('RE', 'Recent experience end date'), ('Exp.', 'Certificate expiration date')], label='Instructor Date')
    instructor_end_date = forms.DateField(input_formats=DATE_INPUT_FORMATS, widget=NamedDateInput(format='%b %d, %Y'), label='Recent Experience / Expiration Date')
    expected_body = forms.CharField(widget=forms.HiddenInput, max_length=1500)
    signature = forms.CharField(required=False, widget=StrokeSignatureWidget(backgroundColor='rgb(255,255,255)', penColor='rgb(0,0,0)'))
    strokes = forms.JSONField(widget=forms.HiddenInput, validators=[validate_strokes])
    stroke_aspect_ratio = forms.FloatField(min_value=.5, max_value=10, initial=3, widget=forms.HiddenInput)
    signed_at = forms.DateTimeField(widget=forms.HiddenInput)
    consent = forms.BooleanField(label=CONSENT)

    def __init__(self, *args, flight, **kwargs):
        self.flight = flight
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.error_messages['required'] = 'Required'
            if not isinstance(field.widget, (forms.HiddenInput, StrokeSignatureWidget)):
                field.widget.attrs['aria-label'] = field.label
                if not isinstance(field.widget, (forms.Select, forms.CheckboxInput)):
                    field.widget.attrs['placeholder'] = field.label
                field.widget.attrs['class'] = 'form-check-input' if isinstance(field.widget, forms.CheckboxInput) else 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'
        if not self.is_bound and flight is not None:
            import uuid
            self.initial.update(submission_id=uuid.uuid4(), pilot_name=flight.user.get_full_name(), pilot_email=flight.user.email,
                                aircraft_model=str(flight.aircraft_type), stroke_aspect_ratio=3)

    def clean_aircraft_model(self):
        value = self.cleaned_data['aircraft_model']
        if self.flight is not None and value != str(self.flight.aircraft_type):
            raise forms.ValidationError('Use the aircraft from this flight.')
        return value

    def clean(self):
        data = super().clean()
        signed_at = data.get('signed_at')
        if signed_at and signed_at > timezone.now() + timedelta(minutes=5):
            self.add_error('signed_at', 'Check the device clock and sign again.')
        if self.flight.date > timezone.localdate():
            raise forms.ValidationError('Choose a completed flight.')
        if self.flight.simulator and self.flight.device_type not in ('FFS', 'FTD'):
            raise forms.ValidationError('Use an aircraft, approved FFS or FTD for a BFR or IPC.')
        if data.get('kind') == 'IPC' and self.category not in ('A', 'R'):
            self.add_error('kind', 'IPC reminders currently support Airplane and Helicopter.')
        if not self.errors:
            document = self.document(data)
            if data['expected_body'] != endorsement_text(document):
                self.add_error('signature', 'Endorsement details changed. Review and sign again.')
        return data

    @property
    def category(self):
        aircraft = self.flight.aircraft_type
        return 'R' if aircraft.aircraft_category == 'R' and aircraft.aircraft_class == 'HELO' else aircraft.aircraft_category

    def document(self, data=None):
        data = data or self.cleaned_data
        keys = ('kind', 'pilot_name', 'pilot_grade', 'pilot_certificate', 'pilot_email', 'aircraft_model',
                'instructor_name', 'instructor_certificate', 'instructor_email', 'instructor_date_type')
        return {**{key: data[key] for key in keys}, 'instructor_end_date': data['instructor_end_date'].isoformat(),
                'completed_date': self.flight.date.isoformat(), 'platform': self.flight.device_type if self.flight.simulator else 'aircraft',
                'category': self.category, 'template_version': TEMPLATE_VERSION}


@transaction.atomic
def sign_endorsement(user, flight, form):
    from signature.models import Endorsement, EndorsementDelivery
    if flight.user_id != user.pk:
        raise ValidationError('Flight does not belong to this account.')
    # Serialize concurrent retries and reminder updates for this account.
    get_user_model().objects.select_for_update().get(pk=user.pk)
    payload = {'document': form.document(), 'body': form.cleaned_data['expected_body'],
               'strokes': form.cleaned_data['strokes'], 'aspect_ratio': form.cleaned_data['stroke_aspect_ratio'],
               'flight_index': flight.pk, 'signed_at': form.cleaned_data['signed_at'].isoformat()}
    fingerprint = digest(payload)
    request_fingerprint = capture_request_digest(form.data, flight.pk)
    previous = Endorsement.objects.filter(user=user, submission_id=form.cleaned_data['submission_id']).first()
    if previous:
        if previous.request_fingerprint != request_fingerprint:
            raise ValidationError('This signing request was already used for different details. Review and sign again.')
        return previous
    endorsement = Endorsement.objects.create(user=user, flight=flight, flight_index=flight.pk,
        submission_id=form.cleaned_data['submission_id'], kind=payload['document']['kind'], completed_date=flight.date,
        encrypted_data=encrypt_payload({'endorsement': payload}, user.pk), fingerprint=fingerprint, request_fingerprint=request_fingerprint)
    for recipient in ('pilot', 'instructor'):
        EndorsementDelivery.objects.create(endorsement=endorsement, recipient=recipient)
    update_reminder(user, endorsement)
    from signature.tasks import queue_endorsement_delivery
    transaction.on_commit(lambda: queue_endorsement_delivery(endorsement.pk))
    return endorsement


def update_reminder(user, endorsement):
    from profile.models import Reminder
    from home.regulatory_preferences import clear_for_edit
    if endorsement.kind == 'BFR':
        reminder = Reminder.objects.filter(user=user, kind=Reminder.Kind.FLIGHT_REVIEW).first()
        if reminder and reminder.last_qualifying_date and reminder.last_qualifying_date > endorsement.completed_date:
            return
        reminder = reminder or Reminder(user=user, kind=Reminder.Kind.FLIGHT_REVIEW, title='BFR')
        reminder.last_qualifying_date = endorsement.completed_date
        reminder.completion_type = Reminder.CompletionType.FLIGHT_REVIEW
    else:
        category = endorsement.signed_data['document']['category']
        reminder = Reminder.objects.filter(user=user, kind=Reminder.Kind.IPC, ipc_category=category).order_by('-ipc_completed_date', '-pk').first()
        if reminder and reminder.ipc_completed_date and reminder.ipc_completed_date > endorsement.completed_date:
            return
        reminder = reminder or Reminder(user=user, kind=Reminder.Kind.IPC, title='IPC', ipc_category=category)
        reminder.ipc_completed_date = endorsement.completed_date
    reminder.dismissed_key = ''
    reminder.save()
    clear_for_edit(reminder)
