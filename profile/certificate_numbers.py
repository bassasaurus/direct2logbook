"""FAA numeric certificate identifiers and instructor display suffixes.

FAA Airmen Services accepts up to nine numeric digits; AC 61-65K Appendix A
shows CFI on flight-instructor signatures and no suffix for ground instructors.
This validates format, not issuance or instructor qualifications.
"""
import re
from django.core.exceptions import ValidationError


def instructor_certificate_number(value, *, flight_instructor=True):
    value = (value or '').strip().upper()
    if not value:
        return ''
    if flight_instructor and re.fullmatch(r'[0-9]{1,9}', value):
        raise ValidationError('Append CFI to Certificate Number')
    pattern = r'([0-9]{1,9})\s*CFI' if flight_instructor else r'([0-9]{1,9})'
    match = re.fullmatch(pattern, value)
    if not match:
        raise ValidationError('Enter 1–9 digits followed by CFI.' if flight_instructor else 'Enter 1–9 digits without CFI.')
    return match.group(1) + ('CFI' if flight_instructor else '')
