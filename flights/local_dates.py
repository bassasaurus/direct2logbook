"""Flight dates use the submitting device's time zone, without changing job schedules."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.core.exceptions import ValidationError
from django.utils import timezone

FUTURE_DATE_MESSAGE = 'Flight date cannot be in the future.'
_zone = ContextVar('flight_date_timezone', default='UTC')


def valid_zone(value):
    try:
        if isinstance(value, str) and len(value) <= 100:
            return ZoneInfo(value).key
    except (ZoneInfoNotFoundError, ValueError):
        pass
    return 'UTC'


def current_zone():
    return _zone.get()


@contextmanager
def flight_date_timezone(value):
    token = _zone.set(valid_zone(value))
    try:
        yield
    finally:
        _zone.reset(token)


def validate_flight_date(value):
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            return  # DateField supplies malformed-date errors.
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date) and value > timezone.localdate(timezone=ZoneInfo(current_zone())):
        raise ValidationError(FUTURE_DATE_MESSAGE, code='future_flight_date')


class FlightDateTimezoneMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from urllib.parse import unquote
        zone = request.headers.get('X-User-Timezone') or unquote(request.COOKIES.get('d2l_timezone', 'UTC'))
        with flight_date_timezone(zone):
            return self.get_response(request)
