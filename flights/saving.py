"""Transactional flight writes shared by web forms, API requests and imports.

Callers parse and validate their input. This layer owns write ordering, account
boundaries, signed-lesson locks and saving the related records as one unit.
Model saves/signals remain active, including import summary batching.
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Aircraft, Approach, Flight, Holding, TailNumber


class SignedLessonLocked(ValidationError):
    def __init__(self):
        from .lesson_lock import LOCK_MESSAGE
        super().__init__(LOCK_MESSAGE)


def _lock_owner(user):
    # Signing and sync use the same user -> flight lock order.
    get_user_model().objects.select_for_update().get(pk=user.pk)


def _owned_values(user, values):
    values = dict(values)
    writable = {field.name for field in Flight._meta.fields} - {'id', 'user', 'logbook_number'}
    if set(values) - writable:
        raise ValidationError('Flight ownership and index cannot be changed.')
    for field, model in (('aircraft_type', Aircraft), ('registration', TailNumber)):
        if field not in values or values[field] is None:
            continue
        related = values[field]
        if not model.objects.filter(pk=related.pk, user=user).exists():
            raise ValidationError({field: 'This record does not belong to this account.'})
    return values


def _save_related(flight, model, changes, deleted_ids=(), *, replace=False):
    if not changes and not deleted_ids and not replace:
        return
    rows = model.objects.select_for_update().filter(flight_object=flight)
    existing = {row.pk: row for row in rows}
    changes = [dict(change) for change in changes]
    ids = {change['id'] for change in changes if change.get('id') is not None} | set(deleted_ids)
    if ids - existing.keys():
        field = 'approaches' if model is Approach else 'holding'
        raise ValidationError({field: 'Related record does not belong to this flight.'})
    if replace:
        rows.delete()
    elif deleted_ids:
        rows.filter(pk__in=deleted_ids).delete()
    writable = {field.name for field in model._meta.fields} - {'id', 'flight_object'}
    for values in changes:
        pk = values.pop('id', None)
        row = existing[pk] if pk is not None and not replace else model(flight_object=flight)
        for name, value in values.items():
            if name not in writable:
                raise ValidationError('Invalid related record field.')
            setattr(row, name, value)
        row.save()


def _persist(*, flight, values, approaches=(), deleted_approach_ids=(), replace_approaches=False,
             holding=None, deleted_holding_ids=(), validate_model=False):
    for name, value in values.items():
        setattr(flight, name, value)
    if validate_model:
        flight.full_clean(exclude=['route_data', 'app_markers', 'app_polylines'])
    creating = flight._state.adding
    flight.save()
    _save_related(flight, Approach, approaches, deleted_approach_ids, replace=replace_approaches)
    if holding is not None:
        _save_related(flight, Holding, holding, deleted_holding_ids)
    elif creating or 'hold' in values:
        from .holding import mirror_holding
        mirror_holding(flight)
    return flight


@transaction.atomic
def create_flight(*, user, values, approaches=(), holding=None, validate_model=False):
    _lock_owner(user)
    values = _owned_values(user, values)
    return _persist(flight=Flight(user=user), values=values, approaches=approaches,
                    holding=holding, validate_model=validate_model)


@transaction.atomic
def update_flight(*, user, flight_id, values, approaches=(), deleted_approach_ids=(),
                  replace_approaches=False, holding=None, deleted_holding_ids=()):
    _lock_owner(user)
    flight = Flight.objects.select_for_update().get(pk=flight_id, user=user)
    if flight.has_signed_lesson:
        raise SignedLessonLocked()
    values = _owned_values(user, values)
    return _persist(flight=flight, values=values, approaches=approaches,
                    deleted_approach_ids=deleted_approach_ids, replace_approaches=replace_approaches,
                    holding=holding, deleted_holding_ids=deleted_holding_ids)


@transaction.atomic
def delete_flight(*, user, flight_id):
    _lock_owner(user)
    flight = Flight.objects.select_for_update().get(pk=flight_id, user=user)
    # Deletion remains allowed; the existing pre_delete receiver preserves and
    # invalidates the signed snapshot before related objects are removed.
    return flight.delete()
