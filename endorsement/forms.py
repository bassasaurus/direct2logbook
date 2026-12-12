"""Endorsement capture fields, account defaults, and validation."""
from flights.instrument_categories import INSTRUMENT_CATEGORY_CHOICES, instrument_category_for_aircraft
from datetime import timedelta
from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from logbook.date_fields import NamedDateInput
from logbook.date_formats import DATE_INPUT_FORMATS, display_date
from profile.signature_forms import StrokeSignatureWidget
from endorsement.strokes import validate_strokes
from endorsement.month_fields import MonthEndDateField
from .catalog import CATALOG, FORM_CHOICES as CHOICES, field_specs, make_field, authorization_applies, presentation, PILOT_GRADES, available_for_new
from .documents import CONSENT, build_document, digest, endorsement_text


def capture_request_digest(data, flight_index):
    # Normalize capture fields independently of today's mutable flight record.
    form = EndorsementForm(data, flight=None)
    cleaned = {}
    for name, field in form.fields.items():
        if name not in data and (name in ('issuing_instructor', 'supporting_flights', 'authorization_days', 'weather_limitations', 'issuer_role') or name.startswith('detail_')):
            continue
        if name == 'signature' or (name in ('completed_date', 'platform', 'category', 'flight_index', 'verification_id', 'verification_code', 'supersedes', 'correction_reason') and name not in data):
            continue
        value = field.clean(field.widget.value_from_datadict(data, {}, name))
        cleaned[name] = value.isoformat() if hasattr(value, 'isoformat') else str(value) if name in ('submission_id', 'verification_id') and value is not None else value
    return digest({'flight_index': flight_index, 'capture': cleaned})


class EndorsementForm(forms.Form):
    instructor_details_pending = forms.BooleanField(required=False, widget=forms.HiddenInput)
    issuing_instructor = forms.BooleanField(required=False, widget=forms.HiddenInput)
    verification_id = forms.UUIDField(required=False, widget=forms.HiddenInput)
    verification_code = forms.RegexField(r'^\d{6}$', required=False, label='Email Code', widget=forms.TextInput(attrs={'inputmode': 'numeric', 'autocomplete': 'one-time-code', 'placeholder': '6-digit email code'}))
    supersedes = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)
    correction_reason = forms.CharField(required=False, max_length=500, label='Correction Reason')
    submission_id = forms.UUIDField(widget=forms.HiddenInput)
    kind = forms.ChoiceField(choices=CHOICES, label='Endorsement')
    pilot_name = forms.CharField(max_length=120, label='Pilot Name')
    pilot_grade = forms.ChoiceField(required=False, label='Pilot Certificate Grade (Optional)', choices=[('', 'Pilot Certificate Grade (Optional)'), *[(value,value) for value in PILOT_GRADES]])
    pilot_certificate = forms.CharField(max_length=40, label='Pilot Certificate Number')
    pilot_email = forms.EmailField(label='Pilot Email')
    completed_date = forms.DateField(required=False, input_formats=DATE_INPUT_FORMATS,
        widget=NamedDateInput(format='%b %d, %Y'), label='Completion Date')
    flight_index = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput, label='Index')
    platform = forms.ChoiceField(required=False, choices=[('aircraft', 'Aircraft'), ('FFS', 'Full Flight Simulator'), ('FTD', 'Flight Training Device')], label='Training Platform')
    category = forms.ChoiceField(required=False, choices=[('', 'IPC Category'), *INSTRUMENT_CATEGORY_CHOICES], label='IPC Category')
    aircraft_model = forms.CharField(required=False, max_length=120, label='Aircraft Type')
    instructor_name = forms.CharField(max_length=120, label='Instructor Name')
    instructor_certificate = forms.CharField(max_length=40, label='Instructor Certificate Number')
    instructor_email = forms.EmailField(label='Instructor Email')
    instructor_date_type = forms.ChoiceField(choices=[('RE', 'Recent experience end date'), ('Exp.', 'Certificate expiration date')], label='Instructor Date')
    instructor_end_date = MonthEndDateField(label='Recent Experience / Expiration Month')
    expected_body = forms.CharField(widget=forms.HiddenInput, max_length=10000)
    signature = forms.CharField(required=False, widget=StrokeSignatureWidget(backgroundColor='rgb(255,255,255)', penColor='rgb(0,0,0)'))
    strokes = forms.JSONField(widget=forms.HiddenInput, validators=[validate_strokes])
    stroke_aspect_ratio = forms.FloatField(min_value=.5, max_value=10, initial=3, widget=forms.HiddenInput)
    signing_timezone = forms.CharField(max_length=100, required=False, widget=forms.HiddenInput)
    signed_at = forms.DateTimeField(widget=forms.HiddenInput)
    consent = forms.BooleanField(label=CONSENT)

    def clean_signing_timezone(self):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        value = self.cleaned_data.get('signing_timezone') or 'UTC'
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValidationError('Choose a valid signing time zone.')
        return value

    def __init__(self, *args, flight=None, user=None, details_only=False, origin=None, **kwargs):
        self.details_only = details_only
        self.origin = origin
        self.flight = flight
        self.user = user or (flight.user if flight else None)
        self.selected_flight = flight
        self.request_flight_index = flight.pk if flight else None
        if details_only and args and args[0] is not None:
            data = args[0].copy()
            for name in ('signature', 'strokes', 'stroke_aspect_ratio', 'signed_at', 'consent', 'verification_id', 'verification_code', 'expected_body'):
                data.pop(name, None)
            args = (data, *args[1:])
        super().__init__(*args, **kwargs)
        kind = self.data.get('kind') or self.initial.get('kind') or ('LES' if flight and origin == 'flight' else 'BFR' if flight else 'A03')
        self.catalog_entry = CATALOG.get(kind)
        self.detail_names = []
        if self.catalog_entry:
            labels=presentation(kind)
            self.fields['aircraft_model'].label=labels['aircraft_label']
            self.fields['pilot_certificate'].label=labels['pilot_certificate_label']
            self.fields['completed_date'].label=labels['date_label']
            self.fields['instructor_name'].label=labels['signer_name_label']
            self.fields['instructor_certificate'].label=labels['signer_certificate_label']
            self.fields['instructor_email'].label=labels['signer_email_label']
            if self.catalog_entry.get('issuer_roles'):
                # FAA inspectors have a position/authority rather than a DPE number.
                self.fields['instructor_certificate'].required=False
            if labels['date_label']=='Endorsement Date':
                self.initial.setdefault('completed_date',timezone.now().date())
            for spec in field_specs(kind):
                self.fields[spec['name']] = make_field(spec)
                self.detail_names.append(spec['name'])
            if kind not in ('BFR', 'IPC'):
                self.fields['instructor_date_type'].required = False
                self.fields['instructor_end_date'].required = (self.data.get('issuer_role') or self.initial.get('issuer_role') or field_specs(kind)[-1]['initial']) == 'flight_instructor'
                self.fields['aircraft_model'].required = '{aircraft_model}' in self.catalog_entry['body']
                self.fields['pilot_certificate'].required = '{pilot_certificate}' in self.catalog_entry['body']
        self.instructor_details_pending = bool(details_only and self.fields["instructor_details_pending"].clean(
            self.data.get("instructor_details_pending", self.initial.get("instructor_details_pending")))
            and not self.fields["issuing_instructor"].clean(self.data.get("issuing_instructor", self.initial.get("issuing_instructor"))))
        if self.instructor_details_pending:
            for name in ("instructor_name", "instructor_certificate", "instructor_date_type", "instructor_end_date", "issuer_role"):
                if name in self.fields:
                    self.fields[name].required = False
        if origin:
            self.fields['kind'].choices = [(key,label) for key,label in CHOICES if origin in CATALOG[key]['origins'] and available_for_new(key)]
        if details_only:
            for name in ('strokes', 'stroke_aspect_ratio', 'signed_at', 'consent', 'expected_body'):
                self.fields[name].required = False
        for name, field in self.fields.items():
            field.error_messages['required'] = 'Required'
            if not isinstance(field.widget, (forms.HiddenInput, StrokeSignatureWidget)):
                field.widget.attrs['aria-label'] = field.label
                if not isinstance(field.widget, (forms.Select, forms.CheckboxInput)):
                    field.widget.attrs['placeholder'] = field.label
                field.widget.attrs['class'] = 'form-check-input' if isinstance(field.widget, forms.CheckboxInput) else 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'
        for name in ('pilot_certificate', 'instructor_certificate'):
            self.fields[name].widget.attrs.update(autocapitalize='characters', spellcheck='false')
        for field in self.fields.values():
            if isinstance(field, forms.DateField) and not isinstance(field, MonthEndDateField):
                field.widget.is_endorsement_date = True
                field.widget.attrs.update(placeholder='Select Date', autocomplete='off')
        self.fields['completed_date'].widget.attrs.update(required=True, placeholder='Select Date', **{'data-date-not-future':'true'})
        self.fields['instructor_end_date'].widget.attrs['placeholder'] = 'Month/Year'
        if self.initial.get('supersedes') or self.data.get('supersedes'):
            if (self.data.get('kind') or self.initial.get('kind')) in ('LES', 'GND'):
                self.fields['correction_reason'].label = 'Changes (Optional)'
            else:
                self.fields['correction_reason'].widget.attrs['required'] = True
        if not self.is_bound:
            import uuid
            self.initial.update(submission_id=uuid.uuid4(), stroke_aspect_ratio=3)
            if self.user:
                if self.initial.get('issuing_instructor'):
                    from .instructor_records import instructor_defaults
                    defaults = instructor_defaults(self.user)
                    role_field = self.fields.get('issuer_role')
                    allowed = [key for key, label in role_field.choices] if role_field else ['flight_instructor']
                    if defaults['issuer_role'] not in allowed:
                        defaults.pop('instructor_certificate', None)
                        defaults.pop('issuer_role', None)
                    for key, value in defaults.items():
                        self.initial.setdefault(key, value)
                    for key in ('pilot_name', 'pilot_email', 'pilot_certificate', 'pilot_grade'):
                        self.initial.setdefault(key, '')
                else:
                    self.initial.setdefault('pilot_name', self.user.get_full_name())
                    self.initial.setdefault('pilot_email', self.user.email)
                    self.initial.setdefault('pilot_certificate', self.user.profile.pilot_certificate_number)
            self.initial.setdefault('kind', kind)
            self.initial.setdefault('platform', 'aircraft')
            if flight:
                self.initial.update(completed_date=flight.date, flight_index=flight.pk,
                    aircraft_model=str(flight.aircraft_type), platform=self.legacy_platform,
                    category=self.legacy_category)

    @property
    def legacy_platform(self):
        return self.flight.device_type if self.flight and self.flight.simulator else 'aircraft'

    @property
    def legacy_category(self):
        if not self.flight:
            return ''
        return instrument_category_for_aircraft(self.flight.aircraft_type)

    @property
    def ipc_category(self):
        return (self.data.get('category', '') if 'category' in self.data else self.legacy_category) or None

    def clean_flight_index(self):
        index = self.cleaned_data.get('flight_index')
        if 'flight_index' in self.data:
            self.selected_flight = None
            if index:
                from flights.models import Flight
                self.selected_flight = Flight.objects.select_related('aircraft_type').filter(pk=index, user=self.user).first() if self.user else None
                if self.selected_flight is None:
                    raise forms.ValidationError('Choose a flight index from your logbook.')
        if self.flight and self.selected_flight and self.selected_flight.pk != self.flight.pk:
            raise forms.ValidationError("Use this flight's index.")
        return index

    def clean(self):
        data = super().clean()
        if data.get("instructor_details_pending") and not self.details_only:
            self.add_error(None, "Complete instructor details before signing.")
        for name in ('pilot_certificate', 'instructor_certificate'):
            if data.get(name):
                data[name] = data[name].upper()
        if data.get('issuing_instructor') and (not self.user or
                data.get('instructor_email', '').casefold() != self.user.email.casefold()):
            self.add_error('instructor_email', 'Use your account email when you are the issuing instructor.')
        entry = CATALOG.get(data.get('kind'))
        if data.get('kind') == 'GND' and (self.selected_flight is not None or data.get('flight_index')):
            self.add_error('flight_index', 'Ground training must be recorded separately from a flight.')
        role = data.get('issuer_role') or (entry or {}).get('issuer')
        if data.get('kind') in ('BFR', 'IPC'):
            role = 'flight_instructor'
        if role in ('flight_instructor', 'ground_instructor') and data.get('instructor_certificate'):
            from profile.certificate_numbers import instructor_certificate_number
            try:
                data['instructor_certificate'] = instructor_certificate_number(
                    data['instructor_certificate'], flight_instructor=role == 'flight_instructor')
            except ValidationError as error:
                self.add_error('instructor_certificate', error)
        signed_at = data.get('signed_at')
        if signed_at and signed_at > timezone.now() + timedelta(minutes=5):
            self.add_error('signed_at', 'Check the device clock and sign again.')
        # Old mobile requests carry their immutable flight-derived values. New
        # capture requests supply the endorsement's own completion metadata.
        if 'completed_date' not in self.data and self.flight:
            data['completed_date'] = self.flight.date
        if not data.get('completed_date'):
            self.add_error('completed_date', 'Choose a completion date.')
        elif data['completed_date'] > timezone.localdate():
            self.add_error('completed_date', 'Choose today or an earlier date.')
        if 'platform' not in self.data:
            data['platform'] = self.legacy_platform
        if 'category' not in self.data:
            data['category'] = self.legacy_category
        if data.get('kind') in ('BFR','IPC') and data.get('platform') not in ('aircraft', 'FFS', 'FTD'):
            self.add_error('platform', 'Use an aircraft, approved FFS or FTD for a BFR or IPC.')
        if data.get('kind') == 'IPC':
            if data.get('category') not in dict(INSTRUMENT_CATEGORY_CHOICES):
                self.add_error('category', 'Choose the IPC aircraft category.')
                # Keep the legacy field-specific error contract.
                if 'category' not in self.data:
                    self.add_error('kind', 'Choose a supported IPC aircraft category.')
            if not data.get('aircraft_model'):
                self.add_error('aircraft_model', 'Enter the aircraft type.')
        if self.data.get('supporting_flights'):
            self.add_error(None, 'Record lessons in the logbook. Create the formal endorsement from Training or the originating Flight Detail page.')
        entry = CATALOG.get(data.get('kind'))
        if entry:
            for spec in field_specs(data['kind']):
                derived=spec.get('derived_from')
                if derived:
                    data[spec['name']]=derived['values'].get(data.get(derived['field']), '')
                condition=spec.get('visible_when')
                if condition and spec['name']!='authorization_days':
                    active=data.get(condition['field']) in condition['values']
                    if active and spec.get('required_when_visible') and not data.get(spec['name']):
                        self.add_error(spec['name'],'Required')
                    elif not active:
                        data[spec['name']]=None if spec['type']=='date' else ''
            if entry.get('issuer_roles') and data.get('issuer_role')=='designated_examiner' and not data.get('instructor_certificate'):
                self.add_error('instructor_certificate','Enter the DPE designation number.')

        if data.get('kind') == 'A77' and data.get('issuer_role')=='ground_instructor' and data.get('detail_1')!='ground':
            self.add_error('detail_1','Ground instructors may certify ground training only.')
        if data.get('kind') == 'A10' and data.get('detail_4') and data['detail_4'] < timezone.now().date():
            self.add_error('detail_4', 'Choose today or a future flight date.')
        if self.origin == 'training' and self.selected_flight:
            self.add_error('flight_index', 'Create formal endorsements separately from lesson records.')
        if entry and self.origin and self.origin not in entry['origins']:
            self.add_error('kind', 'Start this endorsement from ' + ('Flight Detail.' if 'flight' in entry['origins'] else 'Training.'))
        if entry and 'flight' in entry['origins'] and 'training' not in entry['origins'] and self.user is not None and self.selected_flight is None:
            self.add_error('flight_index', 'Link the flight or training session completed.')
        if data.get('kind') == 'LES' and self.selected_flight and data.get('completed_date') != self.selected_flight.date:
            self.add_error('completed_date', 'Use the lesson flight date.')
        if entry and entry['solo'] and self.selected_flight and data.get('completed_date') and data['completed_date'] != self.selected_flight.date:
            self.add_error('completed_date', 'Use the qualifying training date.')
        if entry and data.get('kind') not in ('BFR','IPC') and self.selected_flight and '{aircraft_model}' in entry['body'] and data.get('aircraft_model') != str(self.selected_flight.aircraft_type):
            self.add_error('aircraft_model', 'Use the linked aircraft type.')
        applies=authorization_applies(entry,data) if entry else False
        if entry and entry.get('authorization_when'):
            if applies and not data.get('authorization_days'):
                self.add_error('authorization_days','Required')
            elif not applies:
                data['authorization_days']=None
        training_field=entry.get('authorization_training_date_field') if entry else None
        training_date=data.get(training_field) if training_field else data.get('completed_date')
        if entry and applies and (entry['solo'] or training_field) and training_date and data.get('authorization_days'):
            # Anchored to training, never extended by a later endorsement.
            expires = training_date + timedelta(days=data['authorization_days'])
            if expires < timezone.now().date():
                self.add_error('authorization_days', 'Authorization expired. Record fresh qualifying training.')
        if entry:
            for spec in entry['fields']:
                value = data.get(spec['name'])
                if spec['type']=='date' and value and data.get('completed_date'):
                    if spec.get('on_or_before_endorsement'):
                        if value > timezone.localdate():
                            self.add_error(spec['name'], 'Choose today or an earlier date.')
                        elif value > data['completed_date']:
                            self.add_error(spec['name'], 'Training must be on or before endorsement.')
                    elif value < data['completed_date']:
                        self.add_error(spec['name'], 'Choose a date on or after completion.')
        if entry and data.get('kind') == 'A84' and self.selected_flight and self.selected_flight.simulator:
            self.add_error('flight_index', 'Use actual aircraft towing flights.')
        original_id = data.get('supersedes')
        self.original = None
        if original_id and self.user:
            from .models import Endorsement
            self.original = Endorsement.objects.filter(pk=original_id, user=self.user).first()
            if self.original is None or self.original.kind != data.get('kind'):
                self.add_error('supersedes', 'Choose an endorsement of the same type from your account.')
            elif self.original.signed_data['document']['instructor_email'].casefold() != data.get('instructor_email', '').casefold():
                self.add_error('instructor_email', 'Use the original instructor email for a correction.')
            elif Endorsement.objects.filter(supersedes=self.original).exists():
                self.add_error('supersedes', 'This endorsement already has a correction.')
            if data.get('kind') not in ('LES', 'GND') and not data.get('correction_reason'):
                self.add_error('correction_reason', 'Describe the correction.')
        elif data.get('correction_reason'):
            self.add_error('correction_reason', 'Choose the endorsement being corrected.')
        if self.details_only and not self.errors:
            data['expected_body'] = endorsement_text(self.document(data))
        if not self.errors:
            if data['expected_body'] != endorsement_text(self.document(data)):
                self.add_error('signature', 'Endorsement details changed. Review and sign again.')
        return data

    def authorization_preview(self):
        if not self.catalog_entry or not (self.catalog_entry.get('authorization_uses_endorsement_date') or self.catalog_entry.get('authorization_training_date_field')):
            return None
        self.is_valid()
        if not authorization_applies(self.catalog_entry,self.cleaned_data):
            return None
        anchor_field=self.catalog_entry.get('authorization_training_date_field') or 'completed_date'
        anchor=self.cleaned_data.get(anchor_field)
        days=self.cleaned_data.get('authorization_days')
        if not anchor or not days:
            return None
        expires=anchor+timedelta(days=days)
        return {'anchor_date':anchor.isoformat(), 'expires':expires.isoformat(),
                'text':'Authorization Until '+display_date(expires)}

    def document(self, data=None):
        return build_document(data or self.cleaned_data,
            detail_names=self.detail_names, catalog_entry=self.catalog_entry)
