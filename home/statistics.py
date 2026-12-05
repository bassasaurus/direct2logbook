"""Owner-scoped statistics from dated flights; no second stored source of totals."""
import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from types import SimpleNamespace

from django.db.models import Avg, Count, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from flights.airport_identifiers import ROUTABLE_CODE_KINDS, identifier_pairs
from flights.airport_resolution import matching_airports, resolve_route, route_segments
from flights.airport_visits import aggregate_visits, airport_key
from flights.models import Flight
from flights.mileage import route_distance_nm, format_distance


def one_decimal(value):
    return (value or Decimal('0')).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)


def flight_statistics(user, requested_year=None, today=None):
    today = today or timezone.localdate()
    flights = Flight.objects.filter(user=user, date__lte=today).exclude(simulator=True)
    years = sorted({today.year, *[day.year for day in flights.dates('date', 'year')]}, reverse=True)
    try:
        year = int(requested_year) if requested_year not in (None, '') else today.year
    except (ValueError, TypeError):
        raise ValueError('Choose a Year From the List.') from None
    if year not in years:
        raise ValueError('Choose a Year From the List.')
    selected = flights.filter(date__year=year)
    summary = selected.aggregate(flights=Count('pk'), hours=Sum('duration'), average=Avg('duration'))
    summary['hours'] = one_decimal(summary['hours'])
    summary['average'] = one_decimal(summary['average']) if summary['flights'] else None
    cutoff = today if year == today.year else date(year, 12, 31)
    previous_cutoff = date(year - 1, cutoff.month, min(cutoff.day, calendar.monthrange(year - 1, cutoff.month)[1]))
    previous = flights.filter(date__gte=date(year - 1, 1, 1), date__lte=previous_cutoff).aggregate(
        flights=Count('pk'), hours=Sum('duration'))
    previous['hours'] = one_decimal(previous['hours'])
    comparison_rows = []
    for key, label, unit in (('hours', 'Flight Hours', 'hr'), ('flights', 'Flights', '')):
        current_value, previous_value = summary[key], previous[key]
        difference = current_value - previous_value
        comparison_rows.append({'label': label, 'unit': unit, 'current': current_value, 'previous': previous_value,
            'difference': difference, 'percent': one_decimal(Decimal(difference) * 100 / previous_value) if previous_value else None})
    comparison = {'cutoff': cutoff, 'previous_cutoff': previous_cutoff, 'previous_year': year - 1, 'rows': comparison_rows}
    detail_fields = ('pk', 'logbook_number', 'date', 'route', 'duration')
    longest = selected.order_by('-duration', 'date', 'pk').values(*detail_fields).first() if summary['flights'] else None
    shortest = selected.order_by('duration', 'date', 'pk').values(*detail_fields).first() if summary['flights'] else None
    monthly = {row['month'].month: row for row in selected.order_by().annotate(month=TruncMonth('date')).values('month').annotate(hours=Sum('duration'), flights=Count('pk'))}
    months = [{'label': calendar.month_abbr[month], 'hours': one_decimal(monthly.get(month, {}).get('hours')),
               'flights': monthly.get(month, {}).get('flights', 0)} for month in range(1, 13)]
    aircraft = []
    for row in selected.order_by().values('aircraft_type__aircraft_type').annotate(hours=Sum('duration'), flights=Count('pk')).order_by('-hours', 'aircraft_type__aircraft_type'):
        hours = one_decimal(row['hours'])
        aircraft.append({'label': row['aircraft_type__aircraft_type'], 'hours': hours, 'flights': row['flights'],
                         'percent': one_decimal(hours * 100 / summary['hours']) if summary['hours'] else Decimal('0.0')})

    chart_aircraft = aircraft
    if len(aircraft) > 8:
        other_hours = sum((row['hours'] for row in aircraft[7:]), Decimal('0.0'))
        chart_aircraft = aircraft[:7] + [{'label': 'Other Aircraft', 'hours': other_hours,
            'percent': one_decimal(other_hours * 100 / summary['hours']),
            'flights': sum(row['flights'] for row in aircraft[7:])}]

    career_months = list(flights.order_by().annotate(month=TruncMonth('date')).values('month').annotate(
        hours=Sum('duration'), flights=Count('pk')).order_by('-hours', 'month'))
    career_years = {}
    for row in career_months:
        total = career_years.setdefault(row['month'].year, {'year': row['month'].year, 'hours': Decimal('0.0'), 'flights': 0})
        total['hours'] += row['hours']
        total['flights'] += row['flights']
    busiest_year = min(career_years.values(), key=lambda row: (-row['hours'], row['year'])) if career_years else None
    career = {'highest_month': career_months[0] if career_months else None, 'busiest_year': busiest_year}

    # Resolve route identifiers in bulk rather than depending on asynchronous map
    # caches. Include earlier years to retain visit continuity across New Year's.
    history = flights
    codes = {code for route in history.order_by().values_list('route', flat=True).distinct() for code in route_segments(route)}
    candidates = defaultdict(dict)
    for airport in matching_airports(codes):
        aliases = {airport.icao.strip().upper(), airport.iata.strip().upper()}
        aliases.update(code for code, kind in identifier_pairs(airport.identifiers) if kind in ROUTABLE_CODE_KINDS)
        for code in codes.intersection(aliases):
            candidates[code][airport.pk] = airport
    airports, first_flights, unresolved = {}, {}, 0
    distance_nm, distance_flights, missing_distance, local_distance_flights = Decimal('0.0'), 0, 0, 0
    lifetime_nm = Decimal('0.0')

    def routes():
        nonlocal unresolved, distance_nm, distance_flights, missing_distance, local_distance_flights, lifetime_nm
        for flight_pk, day, route, choices in history.order_by('date', 'pk').values_list('pk', 'date', 'route', 'route_airport_choices').iterator(chunk_size=400):
            matching = {pk: airport for code in route_segments(route) for pk, airport in candidates[code].items()}
            resolved = [entry['airport'] for entry in resolve_route(route, choices=choices, airports=matching.values())]
            if day.year == year and (not resolved or any(airport is None for airport in resolved)):
                unresolved += 1
            miles = route_distance_nm(SimpleNamespace(route=route, route_data=resolved, simulator=False))
            # Stats-only local-flight estimate: 40 statute miles, not 40 NM.
            local = miles is not None and len(resolved) >= 2 and len({airport_key(airport) for airport in resolved}) == 1
            if local:
                miles = Decimal('40') * Decimal('1609.344') / Decimal('1852')
            if miles is not None:
                lifetime_nm += Decimal(str(miles))
            if day.year == year:
                if miles is None:
                    missing_distance += 1
                else:
                    distance_nm += Decimal(str(miles))
                    distance_flights += 1
                    local_distance_flights += int(local)
            for airport in resolved:
                if airport is not None:
                    key = airport_key(airport)
                    airports[key] = airport
                    first_flights.setdefault(key, flight_pk)
            yield day, resolved

    visits = aggregate_visits(routes(), None, year=year, include_lifetime=True)
    career['airport_count'] = len(airports)
    ranking, all_time_ranking = [], []
    for key, visit in visits.items():
        airport = airports[key]
        row = {'code': (airport.iata or airport.icao or str(airport.pk)).upper(),
               'name': airport.name, 'location': ', '.join(value for value in (airport.city, airport.state, airport.country) if value),
               'visits': visit['total_visits'], 'new': int(visit['first_visit'][:4]) == year,
               'id': airport.pk, 'first_flight_pk': first_flights[key]}
        if visit['total_visits'] > 0:
            ranking.append(row)
        if visit['lifetime_visits'] > 0:
            all_time_ranking.append({**{field:value for field,value in row.items() if field != 'new'},
                                     'visits': visit['lifetime_visits']})
    for rows in (ranking, all_time_ranking):
        rows.sort(key=lambda row: (-row['visits'], row['code'], row['id']))
    distance_km = distance_nm * Decimal('1.852')
    # NASA/JPL: equatorial circumference 40,075 km; lunar mean distance
    # 384,400 km; IAU astronomical unit 149,597,870.7 km. Banana = representative 7.5-inch grocery-store fruit (0.1905 m).
    distance = {'nm': distance_nm, 'km': one_decimal(distance_km),
        'lifetime_nm': lifetime_nm,
        'unit': getattr(user.profile, 'distance_unit', 'nm'),
        'values': {unit: format_distance(float(distance_nm), unit) for unit in ('nm', 'mi', 'km')},
        'lifetime_values': {unit: format_distance(float(lifetime_nm), unit).rsplit(' ', 1)[0] for unit in ('nm', 'mi', 'km')},
        'lifetime_formatted': format_distance(float(lifetime_nm), getattr(user.profile, 'distance_unit', 'nm')),
        'formatted': format_distance(float(distance_nm), getattr(user.profile, 'distance_unit', 'nm')),
        'flights': distance_flights, 'unavailable': missing_distance, 'local_flights': local_distance_flights,
        'earth_laps': one_decimal(distance_km / Decimal('40075')),
        'moon_percent': (distance_km / Decimal('384400') * 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
        'sun_percent': (distance_km / Decimal('149597870.7') * 100).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP),
        'banana_length_cm': Decimal('19.05'),
        'average_bananas': int((distance_km * 1000 / Decimal('0.1905') / distance_flights).to_integral_value(rounding=ROUND_HALF_UP)) if distance_flights else 0,
        'bananas': int((distance_km * 1000 / Decimal('0.1905')).to_integral_value(rounding=ROUND_HALF_UP))}

    return {'distance': distance, 'comparison': comparison, 'career': career, 'year': year, 'years': years, 'summary': summary, 'longest': longest, 'shortest': shortest, 'months': months, 'aircraft': aircraft,
            'airport_count': len(ranking), 'new_airports': sum(row['new'] for row in ranking),
            'new_airport_list': sorted((row for row in ranking if row['new']), key=lambda row: (row['code'], row['id'])),
            'top_airports': ranking[:10], 'all_time_top_airports': all_time_ranking[:10], 'unresolved_routes': unresolved,
            'charts': {'months': months, 'aircraft': chart_aircraft}}
