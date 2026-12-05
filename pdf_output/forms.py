from django import forms
from .sections import SECTION_CHOICES, DEFAULT_SECTIONS, validate_sections


class PDFExportForm(forms.Form):
    sections = forms.MultipleChoiceField(
        choices=SECTION_CHOICES, initial=DEFAULT_SECTIONS,
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}),
        error_messages={'required': 'Choose at least one portion to include.'},
    )

    def clean_sections(self):
        try:
            return validate_sections(self.cleaned_data['sections'])
        except ValueError as error:
            raise forms.ValidationError(str(error)) from error
