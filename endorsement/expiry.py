"""Expiration is midnight after the authorization date in the signing time zone."""
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo
from django.utils import timezone


def signing_zone(payload):
    return payload.get('signing_audit', {}).get('signing_timezone') or 'UTC'


def expiration_instant(expires_on, zone_name):
    if not expires_on:
        return None
    if isinstance(expires_on, str):
        expires_on = date.fromisoformat(expires_on)
    return datetime.combine(expires_on + timedelta(days=1), time.min, tzinfo=ZoneInfo(zone_name)).astimezone(dt_timezone.utc)


def is_expired(payload):
    value = payload['document'].get('authorization_expires')
    return bool(value and date.fromisoformat(value) < timezone.localdate(timezone=ZoneInfo(signing_zone(payload))))
