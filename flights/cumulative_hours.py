"""Category/class totals through each dated flight, independent of page filters."""
from django.db.models import Case, DecimalField, OuterRef, Q, Subquery, Sum, Value, When

from .models import Flight


def with_cumulative_category_hours(queryset):
    history = (Flight.objects.filter(
        user_id=OuterRef('user_id'),
        aircraft_type__aircraft_category=OuterRef('aircraft_type__aircraft_category'),
        aircraft_type__aircraft_class=OuterRef('aircraft_type__aircraft_class'),
    ).exclude(simulator=True).filter(
        Q(date__lt=OuterRef('date')) | Q(date=OuterRef('date'), pk__lte=OuterRef('pk'))
    ).order_by().values('user_id').annotate(hours=Sum('duration')).values('hours'))
    return queryset.annotate(cumulative_category_hours=Case(
        When(simulator=True, then=Value(None)),
        default=Subquery(history[:1]), output_field=DecimalField(max_digits=12, decimal_places=1)))
