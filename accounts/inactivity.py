"""Fail-closed policy for empty, unpaid account cleanup."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from flights.local_dates import valid_zone
from dateutil.relativedelta import relativedelta
from django.utils.crypto import salted_hmac
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import models


# Identity/session metadata may exist without any saved logbook data. All
# unreviewed relations protect the account, including future apps/models.
METADATA = frozenset({
    'accounts.accountactivity', 'accounts.supportaccesssession',
    'account.emailaddress', 'socialaccount.socialaccount',
    'authtoken.token', 'api.devicesession',
})


def recipient_digest(email):
    return salted_hmac('accounts.inactivity.recipient', email.strip().lower(), algorithm='sha256').hexdigest()


def eligible(user, activity, now):
    cutoff = now - relativedelta(years=1)
    if user.is_staff or user.is_superuser or not user.is_active:
        return False
    if max(activity.last_seen_at, user.date_joined, user.last_login or user.date_joined) > cutoff:
        return False
    try:
        validate_email(user.email)
    except ValidationError:
        return False
    if user.user_permissions.exists() or user.groups.exclude(name='clients').exists():
        return False
    from api.models import DeviceSession
    from rest_framework.authtoken.models import Token
    if DeviceSession.objects.filter(user=user, last_seen_at__gt=cutoff).exists() or Token.objects.filter(user=user, created__gt=cutoff).exists():
        return False
    return not has_saved_records(user) and not has_current_access_or_pending_billing(user, now)


def has_saved_records(user):
    for relation in user._meta.related_objects:
        model = relation.related_model
        label = model._meta.label_lower
        if label in METADATA:
            continue
        rows = model._base_manager.filter(**{relation.field.name: user})
        if label == 'profile.profile':
            # Medical/prefill settings and historical Stripe IDs alone do not
            # constitute saved flight records. Preserve reusable signatures.
            if rows.exclude(encrypted_signature='').exists():
                return True
        elif label == 'payments.billingprovisioning':
            # The live/in-flight state is checked separately. Historical billing
            # resources use the existing retryable cleanup after account removal.
            continue
        elif label in ('flights.aircraft', 'flights.tailnumber'):
            # Aircraft/registration definitions alone are not recorded flights.
            continue
        elif label in ('flights.alltotal', 'flights.aircrafttotal', 'flights.power', 'flights.regs',
                       'flights.weight', 'flights.aircraftattributetotal'):
            for row in rows:
                for field in model._meta.concrete_fields:
                    if field.primary_key or field.name in ('user', 'rolling_as_of'):
                        continue
                    value = getattr(row, field.name)
                    if isinstance(field, (models.IntegerField, models.DecimalField, models.FloatField)) and value not in (None, 0):
                        return True
                    if field.name == 'last_flown' and value is not None:
                        return True
        elif label == 'flights.logbooksequence':
            if rows.exclude(last_flight_number=0, last_lesson_number=0).exists():
                return True
        elif rows.exists():
            return True
    return False


def has_current_access_or_pending_billing(user, now):
    from .inactivity_billing import billing_protects_account
    return billing_protects_account(user, now)


def deletion_deadline(notice_time, timezone_name, *, days=30):
    """First local calendar midnight after at least the requested full elapsed days."""
    zone = ZoneInfo(valid_zone(timezone_name))
    minimum = notice_time + timedelta(days=days)
    local = minimum.astimezone(zone)
    midnight = datetime.combine(local.date(), time.min, tzinfo=zone)
    if midnight < minimum:
        midnight = datetime.combine(local.date() + timedelta(days=1), time.min, tzinfo=zone)
    return midnight
