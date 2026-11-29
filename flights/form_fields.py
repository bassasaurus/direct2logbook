"""Operating rules are a single stored choice presented as checkbox options."""
from django import forms
from flights.operating_rules import FLIGHT_RULE_CHOICES


class OperatingRuleCheckboxes(forms.CheckboxSelectMultiple):
    def create_option(self, *args, **kwargs):
        option = super().create_option(*args, **kwargs)
        option['attrs']['class'] = 'form-check-input'
        return option


class OperatingRuleField(forms.MultipleChoiceField):
    def __init__(self, **kwargs):
        super().__init__(choices=FLIGHT_RULE_CHOICES, required=False, widget=OperatingRuleCheckboxes, **kwargs)

    def clean(self, value):
        if isinstance(value, str):
            value = [value] if value else []
        values = super().clean(value)
        if len(values) > 1:
            raise forms.ValidationError('Choose one operating rule.')
        return values[0] if values else ''
