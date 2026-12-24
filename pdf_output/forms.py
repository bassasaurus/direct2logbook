from django import forms
from .sections import SECTION_CHOICES, DEFAULT_SECTIONS, validate_sections


LAYOUT_CHOICES = (('standard', 'Compact Logbook'), ('traditional', 'Traditional Two-Page Logbook'))


class OptionalPDFSectionsField(forms.MultipleChoiceField):
    def valid_value(self, value):
        # Accept the old checkbox from clients already displaying the dialog.
        return value == 'flights' or super().valid_value(value)


class PDFExportForm(forms.Form):
    markers = forms.JSONField(required=False, widget=forms.HiddenInput)
    remember_markers = forms.BooleanField(required=False)

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_markers(self):
        from .markers import validate_config
        config = self.cleaned_data.get('markers')
        if config and self.user is None:
            raise forms.ValidationError('Sign in to choose Logbook Markers.')
        return validate_config(config, self.user)

    layout = forms.ChoiceField(choices=LAYOUT_CHOICES, initial='standard', required=False,
        widget=forms.Select(attrs={'class': 'form-select'}))

    def clean_layout(self):
        return self.cleaned_data.get('layout') or 'standard'

    sections = OptionalPDFSectionsField(
        choices=[choice for choice in SECTION_CHOICES if choice[0] != 'flights'],
        initial=[key for key in DEFAULT_SECTIONS if key != 'flights'], required=False,
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}),
    )

    def clean_sections(self):
        try:
            return validate_sections(['flights', *self.cleaned_data['sections']])
        except ValueError as error:
            raise forms.ValidationError(str(error)) from error
