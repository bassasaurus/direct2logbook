"""Stable account-local references; database primary keys remain internal."""
from django.contrib.auth import get_user_model
from django.db import transaction


def reserve_numbers(user_id, count=1, *, lessons=False, using='default'):
    from .models import LogbookSequence
    field = 'last_lesson_number' if lessons else 'last_flight_number'
    # Match the account lock used by signing and mobile sync, before the counter.
    with transaction.atomic(using=using):
        get_user_model().objects.using(using).select_for_update().get(pk=user_id)
        sequence, _ = LogbookSequence.objects.using(using).get_or_create(user_id=user_id)
        first = getattr(sequence, field) + 1
        setattr(sequence, field, first + count - 1)
        sequence.save(using=using, update_fields=[field])
        return range(first, first + count)
