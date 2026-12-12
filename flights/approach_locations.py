"""Approach identification uses recorded route codes, not a runway database."""
import re
from django.core.exceptions import ValidationError


def route_airports(route):
    return list(dict.fromkeys(re.findall(r'[A-Z0-9]+', str(route or '').upper())))


def approach_airport_errors(rows, route):
    """Check recorded approach locations against the flight's route codes."""
    allowed = route_airports(route)
    if any(row.get('airport') and row['airport'] not in allowed for row in rows):
        return {'approaches': 'Choose an airport from the route.'}
    return {}


def normalize_runway(value):
    text = str(value or '').strip().upper()
    if not text:
        return ''
    match = re.fullmatch(r'(0?[1-9]|[12][0-9]|3[0-6])([LRC]?)', text)
    if not match:
        raise ValidationError('Use runway 01–36 with optional L, R, or C.')
    return f'{int(match[1]):02}{match[2]}'


def approach_label(item):
    text = item.approach_type or 'Unspecified'
    if getattr(item, 'runway', ''):
        text += ' RWY ' + item.runway
    if getattr(item, 'airport', ''):
        text += ' — ' + item.airport
    return text
