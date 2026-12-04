from flights.queryset_helpers import is_user_deletion
from flights.models import Flight, Aircraft, AircraftTotal, Imported
from django.db.models.signals import pre_save, pre_delete, post_save, post_delete
from django.dispatch import receiver
from flights.summary_batch import defer_flight_summary


@receiver(pre_delete, sender=Aircraft)
def remove_aircraft_summary(sender, instance, **kwargs):
    if is_user_deletion(kwargs.get('origin')):
        return
    AircraftTotal.objects.filter(user_id=instance.user_id, aircraft_type=instance.aircraft_type).delete()


@receiver(post_save, sender=Imported)
@receiver(post_save, sender=Flight)
@receiver(post_delete, sender=Imported)
@receiver(post_delete, sender=Flight)
def stat_update(sender, instance, dispatch_uid="stat_update", **kwargs):
    if is_user_deletion(kwargs.get('origin')):
        return
    if defer_flight_summary(instance):
        return

    all_sessions = Flight.objects.filter(user=instance.user).filter(aircraft_type=instance.aircraft_type)
    imported = Imported.objects.filter(user=instance.user).filter(aircraft_type=instance.aircraft_type)
    # Recalculate only after deletion, while preserving historical summaries if
    # dated flights disappear but Imported balances still exist.
    if not all_sessions.exists() and not imported.exists():
        AircraftTotal.objects.filter(user=instance.user, aircraft_type=str(instance.aircraft_type)).delete()
        return
    stat, _ = AircraftTotal.objects.get_or_create(user=instance.user, aircraft_type=str(instance.aircraft_type))

    from flights.summary_values import summary_values
    for field, value in summary_values(all_sessions, imported).items():
        setattr(stat, field, value)
    stat.landings_stat = stat.landings_day + stat.landings_night

    stat.save()


@receiver(pre_save, sender=Flight)
@receiver(pre_save, sender=Imported)
def remember_summary_aircraft(sender, instance, **kwargs):
    instance._previous_summary_aircraft_id = None
    if instance.pk:
        instance._previous_summary_aircraft_id = sender.objects.filter(
            pk=instance.pk, user_id=instance.user_id).values_list('aircraft_type_id', flat=True).first()


@receiver(post_save, sender=Flight)
@receiver(post_save, sender=Imported)
def refresh_previous_aircraft_summary(sender, instance, **kwargs):
    from types import SimpleNamespace
    previous_id = getattr(instance, '_previous_summary_aircraft_id', None)
    if previous_id and previous_id != instance.aircraft_type_id:
        previous = Aircraft.objects.filter(pk=previous_id, user_id=instance.user_id).first()
        if previous:
            stat_update(sender, SimpleNamespace(user=instance.user, aircraft_type=previous))


@receiver(pre_save, sender=Aircraft)
def remember_aircraft_summary_name(sender, instance, **kwargs):
    instance._previous_summary_type = None
    instance._previous_classification = None
    if instance.pk:
        previous = Aircraft.objects.filter(pk=instance.pk, user_id=instance.user_id).values_list(
            'aircraft_type', 'aircraft_category', 'aircraft_class').first()
        if previous:
            instance._previous_summary_type = previous[0]
            instance._previous_classification = previous[1:]


@receiver(post_save, sender=Aircraft)
def refresh_renamed_aircraft_summary(sender, instance, **kwargs):
    previous = getattr(instance, '_previous_summary_type', None)
    if previous and previous != instance.aircraft_type:
        from django.db import transaction
        from types import SimpleNamespace
        with transaction.atomic():
            AircraftTotal.objects.filter(user_id=instance.user_id, aircraft_type=previous).delete()
            stat_update(sender, SimpleNamespace(user=instance.user, aircraft_type=instance))


@receiver(post_save, sender=Aircraft, dispatch_uid='aircraft_classification_totals')
def refresh_reclassified_aircraft_totals(sender, instance, update_fields=None, **kwargs):
    previous = getattr(instance, '_previous_classification', None)
    if not previous or (update_fields is not None and not {'aircraft_category', 'aircraft_class'} & set(update_fields)):
        return
    if previous == (instance.aircraft_category, instance.aircraft_class):
        return
    from types import SimpleNamespace
    from flights.signal_total import total_all_update
    from django.db import transaction
    with transaction.atomic():
        total_all_update(sender, SimpleNamespace(user=instance.user, aircraft_type=instance))
