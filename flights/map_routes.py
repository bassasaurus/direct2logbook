import math
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP


def _coordinates(airport):
    try:
        point = [float(airport.latitude), float(airport.longitude)]
    except (AttributeError, TypeError, ValueError):
        return None
    if (all(math.isfinite(value) for value in point)
            and -90 <= point[0] <= 90 and -180 <= point[1] <= 180):
        return point
    return None


def map_queryset(queryset, *, with_registration=False):
    """Read only map fields; monthly/day lists also render the registration."""
    fields = ['id', 'user_id', 'registration_id', 'date', 'route', 'route_data', 'simulator',
              'duration', 'aircraft_type__aircraft_type']
    queryset = queryset.select_related('aircraft_type')
    if with_registration:
        fields.append('registration__registration')
        queryset = queryset.select_related('registration')
    return queryset.only(*fields)


def flight_map_data(flights, user=None, *, full_history=False):
    """Render owner-scoped, per-flight routes without shared per-user caches."""
    from flights.mileage import route_distance_nm
    from flights.airport_visits import aggregate_visits, airport_key, airport_visit_statistics

    if full_history:
        # Only the complete owner-scoped archive can supply lifetime history.
        # Year/month/aircraft maps must still read the entire owner's history.
        flights = list(flights)

    routes, features, seen = {}, [], set()
    total_nm, counted, unavailable = 0.0, 0, 0
    distances = {}
    feature_keys = []
    records = []
    for flight in flights:
        if getattr(flight, 'simulator', False):
            continue
        if getattr(flight, 'date', None) and getattr(flight, 'duration', None) is not None:
            records.append(flight)
        distance = route_distance_nm(flight)
        distances[str(flight.pk)] = distance
        if distance is None:
            unavailable += 1
        else:
            total_nm += distance
            counted += 1
        points = []
        for airport in flight.route_data or []:
            point = _coordinates(airport)
            if point is None:
                continue
            if not points or points[-1] != point:
                points.append(point)
            key = (getattr(airport, 'pk', None), tuple(point))
            if key not in seen:
                seen.add(key)
                feature_keys.append(airport_key(airport))
                features.append({
                    'type': 'Feature',
                    'properties': {field: getattr(airport, field, '') for field in
                                   ('icao', 'iata', 'name', 'city', 'state', 'country', 'elevation')},
                    'geometry': {'type': 'Point', 'coordinates': [point[1], point[0]]},
                })
        routes[str(flight.pk)] = points
    visits = {}
    if user is not None:
        if full_history:
            from django.utils import timezone
            today = timezone.localdate()
            if any(flight.user_id != user.pk for flight in flights):
                raise ValueError('Map history must belong to the requested account.')
            history = ((flight.date, flight.route_data) for flight in sorted(
                (flight for flight in flights if not flight.simulator and flight.date and flight.date <= today),
                key=lambda row: (row.date, row.pk)))
            visits = aggregate_visits(history, set(feature_keys))
        else:
            visits = airport_visit_statistics(user, set(feature_keys))
        for key, feature in zip(feature_keys, features):
            feature['properties'].update(visits.get(key, {'first_visit': None, 'last_visit': None, 'total_visits': 0}))
    return {'export_stats': _export_stats(records, distances, feature_keys, visits) if records else None,
            'routes': routes, 'airports': {'type': 'FeatureCollection', 'features': features},
            'mileage': {'total_nm': round(total_nm, 1) if counted or not unavailable else None,
                        'unavailable': unavailable, 'distances': distances}}


def _export_stats(records, distances, feature_keys, lifetime):
    """Rank visits in the selection and compare first visits against the full logbook."""
    from flights.airport_resolution import route_segments
    from flights.airport_visits import aggregate_visits, airport_key

    from flights.mileage import longer_single_leg

    records.sort(key=lambda row: (row.date, row.pk))
    visits = aggregate_visits(((row.date, row.route_data) for row in records), set(feature_keys))
    new_airports = sum(
        item['first_visit'] == lifetime[key]['first_visit']
        for key, item in visits.items() if key in lifetime and item['total_visits']
    )
    codes, countries, fleet = {}, set(), Counter()
    longest = None
    best_nm = 0
    for row in records:
        fleet[row.aircraft_type.aircraft_type] += row.duration
        route = route_segments(row.route or '')
        nm = distances[str(row.pk)]
        if longer_single_leg(route, nm, best_nm):
            longest, best_nm = row, nm
        for code, airport in zip(route, row.route_data or []):
            key = airport_key(airport)
            if key in visits:
                codes[key] = code
                if getattr(airport, 'country', None):
                    countries.add(airport.country)
    top = sorted(((codes[key], item['total_visits']) for key, item in visits.items()
                  if key in codes and item['total_visits']), key=lambda item: (-item[1], item[0]))
    hours = sum(fleet.values())
    mix = sorted(fleet.items(), key=lambda item: (-item[1], item[0]))
    if len(mix) > 3:
        mix = mix[:2] + [('Other', sum(value for _, value in mix[2:]))]
    return {
        'flights': len(records), 'hours': float(hours), 'airports': len(set(feature_keys)),
        'new_airports': new_airports, 'countries': len(countries), 'top': top[:3],
        'average': float((Decimal(hours) / len(records)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)),
        'fleet': [(name, float(value)) for name, value in mix],
        'longest': None if longest is None else {
            'route': route_segments(longest.route or ''), 'date': longest.date.isoformat(),
            'hours': float(longest.duration), 'nm': best_nm,
        },
    }
