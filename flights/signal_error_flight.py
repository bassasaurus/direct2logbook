from flights.models import Flight
from flights.airport_resolution import flight_resolution, warning_values


def update_route_warnings(sender, instance, **kwargs):
    values = warning_values(flight_resolution(instance))
    Flight.objects.filter(user_id=instance.user_id, pk=instance.pk).update(**values)
    for field, value in values.items():
        setattr(instance, field, value)
