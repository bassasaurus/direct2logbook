from flights.queryset_helpers import is_user_deletion
from flights.models import AllTotal, Flight, Imported

from django.db.models.signals import post_save, post_delete
from flights.aircraft_classification import summary_key

from flights.rolling_stats import normalize_total_category, CATEGORY_FILTERS
from django.dispatch import receiver
from flights.summary_batch import defer_flight_summary


@receiver(post_save, sender=Flight)
@receiver(post_delete, sender=Flight)
@receiver(post_save, sender=Imported)
@receiver(post_delete, sender=Imported)
def total_all_update(sender, instance, dispatch_uid="total_all_update", **kwargs):
    if is_user_deletion(kwargs.get('origin')):
        return
    if defer_flight_summary(instance):
        return

    all_sessions = Flight.objects.filter(user=instance.user)
    imported = Imported.objects.filter(user=instance.user)

    imported_queries = {key: imported.filter(scope) for key, scope in CATEGORY_FILTERS.items()}
    key = summary_key(instance.aircraft_type.aircraft_category, instance.aircraft_type.aircraft_class)
    if key:
        AllTotal.objects.get_or_create(user=instance.user, total=key)

    total = AllTotal.objects.filter(user=instance.user)

    for object in total:
        key = normalize_total_category(object.total)
        if key is None:
            continue  # Preserve unsupported legacy rows for operator review.
        imported = imported_queries[key]

        from flights.summary_values import summary_values
        for field, value in summary_values(all_sessions.filter(CATEGORY_FILTERS[key]), imported).items():
            setattr(object, field, value)
        object.landings_total = object.landings_day + object.landings_night

        object.save()
