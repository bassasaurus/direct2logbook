"""Append-only invalidation of signed records and durable signatory warnings."""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Endorsement, EndorsementInvalidation, EndorsementInvalidationDelivery


@transaction.atomic
def invalidate_signed_record(user, endorsement, reason):
    reason = reason.strip()
    if not reason or len(reason) > 2000:
        raise ValidationError('Enter an invalidation reason (up to 2000 characters).')
    # Same account lock as signing: corrections and retries cannot race.
    get_user_model().objects.select_for_update().get(pk=user.pk)
    original = Endorsement.objects.select_for_update().get(pk=endorsement.pk, user=user)
    event, created = EndorsementInvalidation.objects.get_or_create(
        endorsement=original, defaults={'actor_id': user.pk, 'reason': reason})
    if created:
        if original.kind not in ('LES', 'GND'):
            for recipient in ('pilot', 'instructor'):
                EndorsementInvalidationDelivery.objects.create(invalidation=event, recipient=recipient)
        from .signing_service import reset_corrected_reminder
        reset_corrected_reminder(user, original)
    return event
