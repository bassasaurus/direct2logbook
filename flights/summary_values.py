"""Combine summary reads while preserving the existing dated/imported rules."""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Max, Q, Sum
from django.utils import timezone

from flights.rolling_stats import WINDOW_DAYS


ROLES = ('pilot_in_command', 'second_in_command', 'cross_country', 'instructor', 'dual', 'solo')
HOURS = ('instrument', 'simulated_instrument', 'night')
COUNTS = ('landings_day', 'landings_night')
SUMMARY_FIELDS = ('total_time',) + ROLES + HOURS + ('simulator',) + COUNTS


def summary_values(sessions, imported, as_of=None):
    as_of = as_of or timezone.localdate()
    # Historical rows can have NULL for the old simulator checkbox; like
    # exclude(simulator=True), they still represent aircraft time.
    actual = Q(simulator=False) | Q(simulator__isnull=True)
    windows = {field: as_of-timedelta(days=days) for field, days in WINDOW_DAYS.items()}
    windows['ytd'] = date(as_of.year, 1, 1)
    values = sessions.aggregate(
        total_time=Sum('duration', filter=actual),
        **{role: Sum('duration', filter=actual & Q(**{role: True})) for role in ROLES},
        **{field: Sum(field, filter=actual) for field in HOURS+COUNTS},
        simulator_hours=Sum('duration', filter=Q(simulator=True)),
        **{field: Sum('duration', filter=actual & Q(date__gte=start, date__lte=as_of))
           for field, start in windows.items()},
        last_flown=Max('date', filter=actual & Q(date__lte=as_of)),
    )
    values['simulator'] = values.pop('simulator_hours')
    historical = imported.aggregate(
        **{field: Sum(field) for field in SUMMARY_FIELDS},
        last_flown=Max('last_flown', filter=Q(last_flown__lte=as_of)),
    )
    result = {field: round(values[field] or Decimal('0.0'), 1)
              + round(historical[field] or Decimal('0.0'), 1) for field in SUMMARY_FIELDS}
    result.update({field: values[field] or Decimal('0.0') for field in windows})
    dates = [row['last_flown'] for row in (values, historical) if row['last_flown'] is not None]
    result['last_flown'] = max(dates) if dates else None
    result['rolling_as_of'] = as_of
    return result


def attribute_values(flights, imported, attributes):
    """Counts retain zero-hour historical rows, matching the old existence tests."""
    output = []
    aggregates = {}
    for index, (key, condition) in enumerate(attributes.items()):
        aggregates[f'count_{index}'] = Count('pk', filter=condition)
        aggregates[f'hours_{index}'] = Sum('duration', filter=condition)
    dated = flights.aggregate(**aggregates)
    for index, condition in enumerate(attributes.values()):
        aggregates[f'hours_{index}'] = Sum('total_time', filter=condition)
    historical = imported.aggregate(**aggregates)
    for index, key in enumerate(attributes):
        output.append((key, dated[f'count_{index}']+historical[f'count_{index}'],
                       round(dated[f'hours_{index}'] or Decimal('0.0'), 1)
                       + round(historical[f'hours_{index}'] or Decimal('0.0'), 1)))
    return output
