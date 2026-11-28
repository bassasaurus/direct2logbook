"""Month-only capture, retaining full-date parsing for existing API receipts."""
import calendar
import re
from datetime import date
from django import forms
from django.core.exceptions import ValidationError
from logbook.date_formats import DATE_INPUT_FORMATS


class MonthInput(forms.DateInput):
    input_type = 'month'

    def format_value(self, value):
        if not value:
            return ''
        if hasattr(value, 'strftime'):
            return value.strftime('%Y-%m')
        if re.fullmatch(r'\d{4}-\d{2}(?:-\d{2})?', str(value)):
            return str(value)[:7]
        return value


class MonthEndDateField(forms.DateField):
    def __init__(self, **kwargs):
        super().__init__(input_formats=DATE_INPUT_FORMATS, widget=MonthInput(), **kwargs)

    def to_python(self, value):
        if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}', value.strip()):
            year, month = map(int, value.strip().split('-'))
            try:
                return date(year, month, calendar.monthrange(year, month)[1])
            except (ValueError, calendar.IllegalMonthError):
                raise ValidationError('Choose a valid month and year.', code='invalid') from None
        # Already-signed requests retain their original full date and hash.
        return super().to_python(value)
