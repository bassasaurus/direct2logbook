from logbook.date_fields import NamedDateInput
from django import forms
from .models import Profile


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ('company',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['company'].required = True


class MedicalForm(forms.ModelForm):
    medical_issue_date = forms.DateField(
        input_formats=['%b %d, %Y', '%B %d, %Y', '%d/%m/%Y', '%Y-%m-%d'],
        widget=NamedDateInput(format='%b %d, %Y', attrs={'placeholder': 'Select date'}),
    )
    class Meta:
        model = Profile
        fields = ('medical_issue_date', 'first_class', 'second_class', 'third_class', 'over_40')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['medical_issue_date'].required = True
        for field in self.fields.values():
            field.help_text = 'Stored as Encrypted Data.'


class CertificatesForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = (
            'student_pilot_certificate', 'sport_pilot_certificate', 'recreational_pilot_certificate',
            'private_pilot_certificate', 'instrument_rating', 'commercial_pilot_certificate', 'atp_certificate',
            'flight_instructor_certificate', 'instrument_instructor', 'multi_engine_instructor',
            'ground_instructor', 'advanced_ground_instructor', 'flight_engineer',
        )
        labels = {
            'student_pilot_certificate': 'Student Pilot',
            'sport_pilot_certificate': 'Sport Pilot',
            'recreational_pilot_certificate': 'Recreational Pilot',
            'private_pilot_certificate': 'Private Pilot',
            'instrument_rating': 'Instrument Rating',
            'commercial_pilot_certificate': 'Commercial Pilot',
            'atp_certificate': 'Airline Transport Pilot (ATP)',
            'flight_instructor_certificate': 'Flight Instructor',
            'instrument_instructor': 'Instrument Instructor',
            'multi_engine_instructor': 'Multi-Engine Instructor',
            'ground_instructor': 'Ground Instructor',
            'advanced_ground_instructor': 'Advanced Ground Instructor',
            'flight_engineer': 'Flight Engineer',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-check-input'

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('instrument_instructor') or cleaned.get('multi_engine_instructor'):
            cleaned['flight_instructor_certificate'] = True
        if cleaned.get('advanced_ground_instructor'):
            cleaned['ground_instructor'] = True
        return cleaned


class DefaultsForm(forms.Form):
    from flights.operating_rules import FLIGHT_RULE_CHOICES
    from flights.form_fields import OperatingRuleField
    operating_rule = OperatingRuleField(label='Operating Rule')
    aircraft = forms.ModelChoiceField(queryset=None, required=False, empty_label='No Default', label='Aircraft')
    default_pic = forms.BooleanField(required=False, label='PIC')
    default_sic = forms.BooleanField(required=False, label='SIC')
    default_cross_country = forms.BooleanField(required=False, label='XC')

    def __init__(self, *args, user, **kwargs):
        from flights.models import Aircraft
        super().__init__(*args, **kwargs)
        aircraft = Aircraft.objects.filter(user=user)
        self.fields['aircraft'].queryset = aircraft
        self.aircraft_metadata = {str(row.pk): {'role': row.default_crew_role, 'xc': row.default_cross_country} for row in aircraft}
        for name in ('aircraft',):
            self.fields[name].widget.attrs['class'] = 'form-select'
        for name in ('default_pic', 'default_sic', 'default_cross_country'):
            self.fields[name].widget.attrs['class'] = 'form-check-input'

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('default_pic') and cleaned.get('default_sic'):
            self.add_error('default_sic', 'Choose PIC or SIC.')
        return cleaned


class CfiFeaturesForm(forms.ModelForm):
    instructor_attestation = forms.BooleanField(required=False,
        label='I confirm that I hold the appropriate instructor certificate and will sign only records I am authorized to certify.',
        widget=forms.CheckboxInput(attrs={'class':'form-check-input'}))
    from endorsement.month_fields import MonthEndDateField
    instructor_end_date = MonthEndDateField(required=False, label='Expiration / Recent Experience Month')
    class Meta:
        model = Profile
        fields = ('cfi_features_enabled', 'instructor_kind', 'instructor_certificate_number', 'instructor_date_type', 'instructor_end_date')
        labels = {'cfi_features_enabled': 'Enable Instructor Features', 'instructor_certificate_number':'Certificate Number', 'instructor_kind':'Instructor Type'}
        widgets = {'instructor_date_type':forms.Select(attrs={'class':'form-select'}), 'instructor_kind':forms.Select(attrs={'class':'form-select'}), 'cfi_features_enabled': forms.CheckboxInput(attrs={'class':'form-check-input'}),
                   'instructor_certificate_number': forms.TextInput(attrs={'class':'form-control', 'placeholder':'Certificate Number', 'autocomplete':'off', 'autocapitalize':'characters', 'spellcheck':'false'})}


    def __init__(self, *args, **kwargs):
        self.require_attestation = kwargs.pop('require_attestation', True)
        self.was_enabled = bool(kwargs.get('instance') and kwargs['instance'].cfi_features_enabled)
        self.preserve_disabled_settings = kwargs.pop('preserve_disabled_settings', True)
        if args and args[0] is not None and 'instructor_kind' not in args[0]:
            data = args[0].copy()
            data['instructor_kind'] = kwargs['instance'].instructor_kind
            args = (data, *args[1:])
        if args and args[0] is not None and 'instructor_date_type' not in args[0]:
            data = args[0].copy(); data['instructor_date_type'] = kwargs['instance'].instructor_date_type
            args = (data, *args[1:])
        if args and args[0] is not None and 'instructor_end_date' not in args[0]:
            data = args[0].copy(); data['instructor_end_date'] = kwargs['instance'].instructor_end_date
            args = (data, *args[1:])
        super().__init__(*args, **kwargs)
        if self.was_enabled or not self.require_attestation:
            self.fields.pop('instructor_attestation')
        else:
            self.fields['instructor_attestation'].widget.attrs['required'] = True
        self.fields['instructor_certificate_number'].help_text = 'Stored as Encrypted Data.'
        self.fields['instructor_end_date'].widget.attrs.update({'class':'form-control','placeholder':'Month/Year'})
        if self.preserve_disabled_settings and self.is_bound and not self.fields['cfi_features_enabled'].widget.value_from_datadict(
                self.data, self.files, self.add_prefix('cfi_features_enabled')):
            for name in ('instructor_kind', 'instructor_certificate_number', 'instructor_date_type', 'instructor_end_date'):
                self.fields[name].disabled = True

    def clean_instructor_end_date(self):
        import calendar
        value = self.cleaned_data.get('instructor_end_date')
        return value.replace(day=calendar.monthrange(value.year, value.month)[1]) if value else None

    def clean_instructor_certificate_number(self):
        if self.preserve_disabled_settings and not self.cleaned_data.get('cfi_features_enabled'):
            return self.instance.instructor_certificate_number
        from .certificate_numbers import instructor_certificate_number
        return instructor_certificate_number(self.cleaned_data.get('instructor_certificate_number'),
            flight_instructor=self.cleaned_data.get('instructor_kind', 'flight_instructor') != 'ground_instructor')

    def clean(self):
        data = super().clean()
        if self.require_attestation and not self.was_enabled and data.get('cfi_features_enabled') and not data.get('instructor_attestation'):
            self.add_error('instructor_attestation', 'Confirm the instructor attestation.')
        if data.get('cfi_features_enabled') and not data.get('instructor_certificate_number') and 'instructor_certificate_number' not in self.errors:
            self.add_error('instructor_certificate_number', 'Enter Certificate Number.')
        return data


class PilotCertificateForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ('pilot_certificate_number',)
        labels = {'pilot_certificate_number':'Pilot Certificate Number'}
        help_texts = {'pilot_certificate_number':'Stored as Encrypted Data.'}
        widgets = {'pilot_certificate_number':forms.TextInput(attrs={
            'class':'form-control', 'placeholder':'Certificate Number', 'autocomplete':'off',
            'autocapitalize':'characters', 'spellcheck':'false'})}

    def clean_pilot_certificate_number(self):
        return self.cleaned_data['pilot_certificate_number'].strip().upper()
