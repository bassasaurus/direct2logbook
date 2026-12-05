"""Airport visit history derived from resolved routes, never from other accounts."""
from collections import Counter


def airport_key(airport):
    pk = getattr(airport, 'pk', None)
    if pk is not None:
        return ('pk', pk)
    # Unsaved/simple map objects still have a stable geographic identity.
    from .map_routes import _coordinates
    point = _coordinates(airport)
    return ('coordinates', *point) if point is not None else None


def aggregate_visits(dated_routes, targets, year=None, *, include_lifetime=False):
    """Count stays from chronological routes, joining connected flight legs."""
    totals = {}
    journey_start = previous_end = None
    for day, airports in dated_routes:
        if day is None or not airports:
            # An unresolved flight cannot establish continuity for a later leg.
            journey_start = previous_end = None
            continue
        keys = [airport_key(airport) for airport in airports]
        for key in set(key for key in keys if key is not None and (targets is None or key in targets)):
            total = totals.setdefault(key, {'first_visit': day, 'last_visit': day, 'total_visits': 0,
                **({'lifetime_visits': 0} if include_lifetime else {})})
            total['first_visit'] = min(total['first_visit'], day)
            total['last_visit'] = max(total['last_visit'], day)
        connected = previous_end is not None and keys[0] == previous_end
        if not connected:
            journey_start = keys[0]
        occurrences = keys[1:] if connected else list(keys)
        round_trip = len(keys) > 1 and keys[0] is not None and keys[0] == keys[-1]
        returns_to_start = connected and journey_start is not None and keys[-1] == journey_start
        if occurrences and (round_trip or returns_to_start):
            occurrences.pop()
        # Repeated intermediate stops remain separate visits. Only a shared
        # arrival/departure boundary or return to the trip's start is collapsed.
        counts = Counter(key for key in occurrences if key is not None and (targets is None or key in targets))
        for key, count in counts.items():
            if year is None or day.year == year:
                totals[key]['total_visits'] += count
            if include_lifetime:
                totals[key]['lifetime_visits'] += count
        if None in keys or keys[-1] == journey_start:
            journey_start = previous_end = None
        else:
            previous_end = keys[-1]
    return {key: {**values, 'first_visit': values['first_visit'].isoformat(),
                   'last_visit': values['last_visit'].isoformat()} for key, values in totals.items()}


def airport_visit_statistics(user, targets):
    if not targets:
        return {}
    from django.utils import timezone
    from .models import Flight
    # Stream only the two needed columns, avoiding model/related-object loads
    # and keeping memory bounded for large logbooks. One query for all markers.
    history = Flight.objects.filter(user=user, date__lte=timezone.localdate()).exclude(
        simulator=True).order_by('date', 'pk').values_list('date', 'route_data').iterator(chunk_size=200)
    return aggregate_visits(history, targets)
