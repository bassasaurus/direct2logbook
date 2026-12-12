"""Aircraft totals calculation; automatic refreshes are coordinated centrally."""
from flights.queryset_helpers import is_user_deletion
from flights.models import Flight, AircraftTotal, Imported
from flights.summary_batch import defer_flight_summary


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
