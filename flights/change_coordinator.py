"""One receiver pipeline for source changes, derived maps and affected summaries.

Calculations finish within the source write's transaction. Imports accumulate
the same plan and execute it once before their outer transaction commits.
"""
from django.db.models.signals import pre_save, post_save, pre_delete, post_delete
from django.contrib.auth import get_user_model
from django.dispatch import receiver

from .aircraft_classification import summary_key
from .aircraft_characteristics import ENGINE_FIELDS as ENGINE_FLAGS, WAKE_FIELDS
from .models import Aircraft, AircraftTotal, Flight, Imported, TailNumber
from .operating_rules import OPERATING_RULE_FIELDS
from .queryset_helpers import is_user_deletion
from .summary_batch import SUMMARY_SECTIONS, defer_flight_summary, rebuild_flight_summaries
from .summary_values import ROLES, HOURS, COUNTS, SUMMARY_FIELDS


FLIGHT_TOTAL_FIELDS = {'aircraft_type_id', 'date', 'duration', 'simulator'} | set(ROLES + HOURS + COUNTS)
BALANCE_TOTAL_FIELDS = {'aircraft_type_id', 'last_flown'} | set(SUMMARY_FIELDS)
CLASS_FIELDS = {'aircraft_category', 'aircraft_class'}
ENGINE_FIELDS = set(ENGINE_FLAGS)
WEIGHT_FIELDS = set(WAKE_FIELDS)
ATTRIBUTE_FIELDS = {'simple', 'compleks', 'high_performance', 'tailwheel', 'requires_type'}
FLIGHT_RULE_FIELDS = {'operating_rule', 'legacy_operating_rules'}
BALANCE_RULE_FIELDS = set(OPERATING_RULE_FIELDS)
RULE_FIELDS = FLIGHT_RULE_FIELDS | BALANCE_RULE_FIELDS
ROUTE_FIELDS = {'route', 'route_airport_choices', 'simulator'}
MAP_FIELDS = {'app_markers', 'app_polylines', 'map_error', 'duplicate_error'}


def _tracked_fields(model):
    if model is Aircraft:
        return {'aircraft_type'} | CLASS_FIELDS | ENGINE_FIELDS | WEIGHT_FIELDS | ATTRIBUTE_FIELDS
    if model is Flight:
        return FLIGHT_TOTAL_FIELDS | FLIGHT_RULE_FIELDS | ROUTE_FIELDS | MAP_FIELDS
    return BALANCE_TOTAL_FIELDS | BALANCE_RULE_FIELDS


@receiver(pre_save, sender=Flight, dispatch_uid='flight_change_before')
@receiver(pre_save, sender=Imported, dispatch_uid='balance_change_before')
@receiver(pre_save, sender=Aircraft, dispatch_uid='aircraft_change_before')
def remember_source(sender, instance, raw=False, using='default', **kwargs):
    if raw:
        return
    # Direct model/Admin saves use the same serialization as API writes and
    # signing. Models keep this receiver inside their atomic save boundary.
    get_user_model().objects.using(using).select_for_update().get(pk=instance.user_id)
    instance._summary_before = (sender.objects.using(using).filter(pk=instance.pk)
        .values(*sorted(_tracked_fields(sender))).first() if instance.pk else None)
    instance._previous_summary_aircraft_id = (instance._summary_before or {}).get('aircraft_type_id')


def _changed(sender, instance, update_fields):
    previous = getattr(instance, '_summary_before', None)
    fields = _tracked_fields(sender)
    if update_fields is not None:
        persisted = {sender._meta.get_field(name).attname for name in update_fields}
        fields &= persisted
    if previous is None:
        return fields
    return {name for name in fields if sender._meta.get_field(name).get_prep_value(getattr(instance, name))
            != sender._meta.get_field(name).get_prep_value(previous[name])}


def _category(aircraft):
    return summary_key(aircraft.aircraft_category, aircraft.aircraft_class)


def _record_plan(instance, changed):
    total_fields = FLIGHT_TOTAL_FIELDS if isinstance(instance, Flight) else BALANCE_TOTAL_FIELDS
    sections = {'aircraft', 'categories'} if changed & total_fields else set()
    hours = {'duration', 'simulator'} if isinstance(instance, Flight) else {'total_time'}
    if changed & (hours | {'aircraft_type_id'}):
        sections.update({'weight', 'attributes'})
    roles = {'pilot_in_command', 'second_in_command'}
    role_hours = {'duration', 'simulator'} if isinstance(instance, Flight) else set()
    if changed & (role_hours | roles | {'aircraft_type_id'}):
        sections.add('power')
    if changed & (role_hours | roles | RULE_FIELDS):
        sections.add('rules')
    return sections


def _refresh_record(instance, changed):
    sections = _record_plan(instance, changed)
    if not sections:
        if isinstance(instance, Flight):
            # A no-op/remarks save can cross midnight. Keep the existing daily
            # freshness guarantee without rebuilding lifetime/attribute totals.
            from .rolling_stats import ensure_current_rolling_stats
            ensure_current_rolling_stats(instance.user)
        return
    ids = {instance.aircraft_type_id}
    previous = getattr(instance, '_previous_summary_aircraft_id', None)
    if previous:
        ids.add(previous)
    categories = {'All'} | {_category(row) for row in Aircraft.objects.filter(pk__in=ids, user_id=instance.user_id)}
    categories.discard(None)
    if not defer_flight_summary(instance, sections=sections, categories=categories):
        rebuild_flight_summaries(instance.user, ids, sections=sections, categories=categories)


def refresh_route(instance):
    from .airport_resolution import flight_resolution, map_values, warning_values
    resolution = flight_resolution(instance)
    values = {**map_values(resolution), **warning_values(resolution)}
    Flight.objects.filter(pk=instance.pk, user_id=instance.user_id).update(**values)
    for name, value in values.items():
        setattr(instance, name, value)


@receiver(post_save, sender=Flight, dispatch_uid='flight_change_after')
@receiver(post_save, sender=Imported, dispatch_uid='balance_change_after')
def source_saved(sender, instance, raw=False, update_fields=None, **kwargs):
    if raw:
        return
    changed = _changed(sender, instance, update_fields)
    if sender is Flight and (changed & (ROUTE_FIELDS | MAP_FIELDS) or 'route_data' in (update_fields or ())):
        refresh_route(instance)
    _refresh_record(instance, changed)


@receiver(post_save, sender=Aircraft, dispatch_uid='aircraft_change_after')
def aircraft_saved(sender, instance, created=False, raw=False, update_fields=None, **kwargs):
    if raw:
        return
    changed = _changed(sender, instance, update_fields)
    previous = getattr(instance, '_summary_before', None) or {}
    sections, categories = set(), set()
    if created:
        sections.update({'weight', 'rules', 'power', 'attributes'})
    if 'aircraft_type' in changed and previous:
        AircraftTotal.objects.filter(user=instance.user, aircraft_type=previous['aircraft_type']).delete()
        sections.add('aircraft')
    if changed & CLASS_FIELDS and previous:
        sections.update({'categories', 'power'})
        categories.update({_category(instance), summary_key(previous['aircraft_category'], previous['aircraft_class'])})
    if changed & ENGINE_FIELDS:
        sections.add('power')
    if changed & WEIGHT_FIELDS:
        sections.add('weight')
    if changed & ATTRIBUTE_FIELDS:
        sections.add('attributes')
    if sections:
        rebuild_flight_summaries(instance.user, {instance.pk}, sections=sections, categories=categories - {None})


def _origin_model(origin):
    return getattr(origin, 'model', None) or type(origin)


@receiver(pre_delete, sender=Flight, dispatch_uid='flight_change_deleting')
@receiver(pre_delete, sender=Imported, dispatch_uid='balance_change_deleting')
@receiver(pre_delete, sender=Aircraft, dispatch_uid='aircraft_change_deleting')
@receiver(pre_delete, sender=TailNumber, dispatch_uid='tailnumber_change_deleting')
def source_deleting(sender, instance, origin=None, using='default', **kwargs):
    if is_user_deletion(origin):
        return
    get_user_model().objects.using(using).select_for_update().get(pk=instance.user_id)
    if sender is Aircraft:
        AircraftTotal.objects.filter(user=instance.user, aircraft_type=instance.aircraft_type).delete()


@receiver(post_delete, sender=Flight, dispatch_uid='flight_change_deleted')
@receiver(post_delete, sender=Imported, dispatch_uid='balance_change_deleted')
@receiver(post_delete, sender=Aircraft, dispatch_uid='aircraft_change_deleted')
@receiver(post_delete, sender=TailNumber, dispatch_uid='tailnumber_change_deleted')
def source_deleted(sender, instance, origin=None, **kwargs):
    if is_user_deletion(origin):
        return
    # A parent cascade gets one final rebuild, after its children are removed.
    if sender in (Flight, Imported) and _origin_model(origin) in (Aircraft, TailNumber):
        return
    if sender is TailNumber and _origin_model(origin) is Aircraft:
        return
    if sender in (Flight, Imported):
        instance._previous_summary_aircraft_id = None
        _refresh_record(instance, _tracked_fields(sender))
        return
    aircraft = instance if sender is Aircraft else instance.aircraft
    categories = {'All', _category(aircraft)} - {None}
    rebuild_flight_summaries(instance.user, {aircraft.pk}, sections=SUMMARY_SECTIONS, categories=categories)
