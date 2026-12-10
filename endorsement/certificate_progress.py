"""Read-only Part 61 airplane experience checks from detailed flight records.

A check means the recorded numerical requirement is met, not that an instructor
has verified training content or certificate eligibility. Missing evidence is
never manufactured from remarks or opening balances.
"""
from datetime import date
from decimal import Decimal
from math import asin, cos, radians, sin, sqrt

from django.utils import timezone
from .certificate_requirements import PROGRESS_CATEGORIES, MANUAL_ITEMS, PRIVATE_CONFIRMATION_ITEMS, TEST_CONFIRMATION_ITEMS, normalize_selection
from django.utils.text import slugify
from flights.airport_resolution import route_segments
from flights.map_routes import _coordinates
from flights.models import Flight, MapData
from home.instrument_credit import instrument_airplane_device_credit

ZERO = Decimal('0')


def _distance(start, end):
    lat1, lon1 = map(radians, start)
    lat2, lon2 = map(radians, end)
    a = sin((lat2-lat1)/2)**2 + cos(lat1)*cos(lat2)*sin((lon2-lon1)/2)**2
    return 2 * (6371008.8 / 1852) * asin(sqrt(min(1, max(0, a))))


def _route(row):
    codes = route_segments(row.get('route') or '')
    airports = row.get('route_data') or []
    if not codes or len(codes) != len(airports):
        return None
    points = [_coordinates(airport) for airport in airports]
    if any(point is None for point in points):
        return None
    legs = [_distance(a, b) for a, b in zip(points, points[1:])]
    return {'total': sum(legs), 'furthest': max((_distance(points[0], point) for point in points), default=0),
            'leg': max(legs, default=0), 'points': len(set(map(tuple, points)))}



# Current reference data identifies candidates, not historical tower operating hours.
TOWER_NOTE = ('Counts include only routes whose recorded airports all match known towered airports. '
              'Mixed, non-towered, and unknown routes are excluded from the estimate because landings '
              'are not assigned to individual airports. Confirm landing locations, paired takeoffs, '
              'traffic-pattern operations, and that the tower was operating on the flight date. '
              'Day full stops are estimated; night full stops use the recorded count.')


def tower_candidate(row):
    codes = route_segments(row.get('route') or '')
    airports = row.get('_tower_airports') or []
    return bool(codes and len(codes) == len(airports) and
                all(airport is not None and airport.has_control_tower is True for airport in airports))


def attach_tower_airports(rows):
    """Use live MapData by saved identity; never trust pickled tower snapshots or guess a match."""
    ids = {getattr(airport, 'pk', None) for row in rows for airport in (row.get('route_data') or [])}
    ids.discard(None)
    airports = MapData.objects.only('pk', 'has_control_tower').in_bulk(ids) if ids else {}
    for row in rows:
        row['_tower_airports'] = [airports.get(getattr(airport, 'pk', None))
                                  for airport in (row.get('route_data') or [])]



def contributing_flights(items):
    """Reuse the route-evidence links for positive count contributions, newest first."""
    ordered = sorted({row['pk']: row for row in items}.values(),
                     key=lambda row: (row['date'], row['pk']), reverse=True)
    return {'flight': ordered[0] if ordered else None, 'other_flights': ordered[1:]}


def evaluate(rows, approaches, device_credit, today):
    """Pure calculation; aircraft and device time always remain distinct."""
    actual = [r for r in rows if not r['simulator'] and r['date'] <= today]
    airplanes = [r for r in actual if r['aircraft_type__aircraft_category'] == 'A']
    family_planes = airplanes
    dual = [r for r in family_planes if r['dual']]
    solo = [r for r in family_planes if r['solo']]
    routes = {r['pk']: _route(r) for r in actual}
    def hours(items, field='duration'):
        return sum((r.get(field) or ZERO for r in items), ZERO)
    def count(items, field):
        return sum(r.get(field) or 0 for r in items)
    def instrument(items):
        return hours(items, 'instrument') + hours(items, 'simulated_instrument')
    def xc(row):
        route = routes[row['pk']]
        return bool(row['cross_country'] and route and route['furthest'] > 50 and
                    (row.get('landings_day') or 0) + (row.get('landings_night') or 0) > 0)
    def fmt(value):
        return f'{value:,.1f}'
    def metric(label, value, required, note=''):
        return {'label': label, 'required': f'{required:g} hr', 'logged': fmt(value) + ' hr',
                'remaining': fmt(max(required - value, ZERO)) + ' hr',
                'met': value >= required, 'review': False, 'note': note}
    def full_stops(items):
        return count(items, 'landings_day') + count(items, 'night_full_stop_count')
    def number(label, items, required, note='', contribution=lambda row: 1, review=False):
        contributions = [(row, contribution(row)) for row in items]
        value = sum(amount for _, amount in contributions)
        return {'label': label, 'required': str(required), 'logged': str(value),
                'remaining': str(max(required - value, 0)),
                'met': value >= required and not review, 'review': value >= required and review, 'note': note,
                **contributing_flights(row for row, amount in contributions if amount > 0)}
    def route_check(label, candidates, predicate, required, review=False, note=''):
        found = [r for r in candidates if routes[r['pk']] and predicate(r, routes[r['pk']])]
        best = max(found, key=lambda r: routes[r['pk']]['total'], default=None)
        route = routes[best['pk']] if best else None
        needs_review = bool(best) and (review(best) if callable(review) else review)
        return {'label': label, 'required': required, 'met': bool(best) and not needs_review, 'review': needs_review,
                'logged': (f"{route['total']:.1f} NM total · {route['furthest']:.1f} NM from departure · longest leg {route['leg']:.1f} NM") if best else 'No qualifying route recorded',
                'note': note, 'flight': best,
                'other_flights': sorted((r for r in found if r['pk'] != best['pk']),
                                        key=lambda r: (r['date'], r['pk']), reverse=True) if best else []}
    # The test month is the current month; calendar-month windows are inclusive.
    month = today.year * 12 + today.month - 1 - 2
    cutoff = date(month // 12, month % 12 + 1, 1)
    recent = [r for r in dual if cutoff <= r['date']]
    prep = metric('Recent practical-test preparation', hours(recent), Decimal(3), 'Training must specifically document practical-test preparation; assumes a test this month.')
    prep['review'], prep['met'] = prep['met'], False
    private_solo = solo
    private = [
        metric('Total flight time', hours(actual), Decimal(40)),
        metric('Flight training', hours(dual), Decimal(20), 'Airplane-category hours; class-specific training requires separate verification.'),
        metric('Solo flight time', hours(private_solo), Decimal(10)),
        metric('Cross-country flight training', hours([r for r in dual if xc(r)]), Decimal(3)),
        metric('Night flight training', hours(dual, 'night'), Decimal(3)),
        route_check('Night training cross-country', [r for r in dual if xc(r) and (r.get('night') or 0) > 0],
            lambda r, d: d['total'] > 100, '>100 NM total', review=lambda r: r['night'] < r['duration'],
            note='Confirm the entire qualifying cross-country was night training.'),
        number('Night training full-stop takeoffs / landings', dual, 10,
            'Confirm 10 night takeoffs and full-stop landings, each landing involving a flight in the traffic pattern.',
            contribution=lambda r: r.get('night_full_stop_count') or 0),
        metric('Training by reference to instruments', hours(dual, 'simulated_instrument'), Decimal(3)),
        dict(prep), metric('Solo cross-country', hours([r for r in private_solo if xc(r)]), Decimal(5)),
        route_check('Solo long cross-country', [r for r in private_solo if xc(r)],
            lambda r, d: d['total'] >= 150 and d['points'] >= 3 and d['leg'] > 50 and
                full_stops([r]) >= 3,
            '150 NM · 3 full-stop points · one leg >50 NM',
            note='Day full stops and route landing points are estimated. Confirm full-stop landings at three points and the qualifying distances.'),
        number('Solo towered-airport full stops', [r for r in private_solo if tower_candidate(r)], 3,
            TOWER_NOTE, contribution=lambda r: full_stops([r])),
    ]
    # Numerical evidence remains visible, but these five checks depend on
    # training purpose or operations that are not fully recorded in the logbook.
    for row in private:
        if row['label'] in PRIVATE_CONFIRMATION_ITEMS:
            row['confirmation_required'] = True
            row['review'] = row['met'] or row['review']
            row['met'] = False
    instrument_rows = [
        metric('PIC cross-country', hours([r for r in actual if r['pilot_in_command'] and xc(r)]), Decimal(50)),
        metric('PIC cross-country in airplanes', hours([r for r in airplanes if r['pilot_in_command'] and xc(r)]), Decimal(10)),
        metric('Actual / simulated instrument', instrument(airplanes) + device_credit, Decimal(40),
            f'Includes {fmt(device_credit)} hr of eligible, capped device credit; excludes unclassified or unapproved device time.'),
        metric('Instrument instruction', instrument([r for r in airplanes if r['dual']]) + device_credit, Decimal(15),
            'Verify the instructor holds instrument-airplane privileges.'),
        metric('Recent airplane instrument instruction', instrument([r for r in airplanes if r['dual'] and r['date'] >= cutoff]), Decimal(3),
            'Assumes a practical test this month; device time excluded.'),
        route_check('IFR training cross-country', [r for r in airplanes if r['dual']],
            lambda r, d: d['total'] >= 250 and len({a['approach_type'] for a in approaches.get(r['pk'], []) if a['approach_type']}) >= 3,
            '250 NM · approach at each airport · 3 approach kinds', review=True,
            note='Great-circle distance is a lower-bound estimate. Confirm the filed IFR flight plan, routed distance, and approaches at each airport.'),
    ]
    pic = [r for r in actual if r['pilot_in_command']]
    airplane_pic = [r for r in airplanes if r['pilot_in_command']]
    powered = [r for r in actual if r['aircraft_type__aircraft_category'] in ('A','R','PL') or r['aircraft_type__aircraft_class'] == 'AIRSHIP']
    commercial = [
        metric('Total pilot flight time', hours(actual), Decimal(250)),
        metric('Powered-aircraft time', hours(powered), Decimal(100)),
        metric('Airplane time', hours(airplanes), Decimal(50)),
        metric('PIC time', hours(pic), Decimal(100)),
        metric('Airplane PIC time', hours(airplane_pic), Decimal(50)),
        metric('PIC cross-country', hours([r for r in pic if xc(r)]), Decimal(50)),
        metric('Airplane PIC cross-country', hours([r for r in airplane_pic if xc(r)]), Decimal(10)),
        metric('Flight training', hours(dual), Decimal(20)),
        metric('View-limiting instrument training', hours([r for r in actual if r['dual']], 'simulated_instrument'), Decimal(10), 'Approved FFS/FTD credit requires separate review.'),
                route_check('Daytime training cross-country', dual,
            lambda r, d: r['duration'] - (r.get('night') or ZERO) >= 2 and d['furthest'] > 100,
            '2 hr day · >100 NM from departure'),
        route_check('Nighttime training cross-country', dual,
            lambda r, d: (r.get('night') or ZERO) >= 2 and d['furthest'] > 100,
            '2 hr night · >100 NM from departure'),
        dict(prep),
        metric('Solo / supervised PIC-duty time', hours(solo), Decimal(10), 'The separate 10-hour supervised-PIC-duty option cannot be inferred from ordinary Dual/PIC selections.'),
        route_check('Solo long cross-country', solo,
            lambda r, d: d['total'] >= 300 and d['points'] >= 3 and d['furthest'] >= 250 and
                count([r], 'landings_day') + count([r], 'landings_night') >= 3,
            '300 NM · 3 landing points · a point ≥250 NM from departure',
            note='Standard route; Hawaii exception and supervised PIC-duty flights require review.'),
        metric('Solo night VFR', hours(solo, 'night'), Decimal(5), 'Confirm VFR conditions; the logbook does not record a VFR/IFR flight-plan field.'),
        number('Solo night towered takeoffs / landings', [r for r in solo if tower_candidate(r) and (r.get('night') or ZERO) > 0], 10,
            TOWER_NOTE + ' Confirm night VFR conditions.', contribution=lambda r: r.get('landings_night') or 0),
    ]
    # Conditions not represented by a field must not receive an automatic check.
    for row in commercial:
        if row['label'] in ('Solo night VFR', 'Solo night towered takeoffs / landings'):
            row['confirmation_required'] = True
            row['review'], row['met'] = row['met'], False
    atp = [
        metric('Total pilot flight time', hours(actual), Decimal(1500)),
        metric('Cross-country', hours([r for r in actual if r['cross_country'] and routes[r['pk']] and routes[r['pk']]['furthest'] > 50]), Decimal(500), 'ATP distance qualification does not require a landing away from departure.'),
        metric('Night flight time', hours(actual, 'night'), Decimal(100), 'Night-landing substitution is not automatically applied.'),
        metric('Instrument flight time', instrument(airplanes), Decimal(75), 'Approved-course device credits require review.'),
        metric('Airplane PIC', hours(airplane_pic), Decimal(250), 'Qualifying SIC performing PIC duties requires separately verified records.'),
        metric('Airplane PIC cross-country', hours([r for r in airplane_pic if r['cross_country'] and routes[r['pk']] and routes[r['pk']]['furthest'] > 50]), Decimal(100)),
        metric('Airplane PIC night', hours(airplane_pic, 'night'), Decimal(25)),
    ]
    progress = {'private': private, 'instrument': instrument_rows, 'commercial': commercial, 'atp': atp}
    for requirements in progress.values():
        requirements.extend({'label': label, 'required': '', 'logged': 'User Confirmation',
                             'met': False, 'review': False, 'is_test_confirmation': True}
                            for label in TEST_CONFIRMATION_ITEMS)
    return progress


def certificate_progress(user, category='A', today=None, aircraft_class='', pathway=''):
    category, aircraft_class, pathway = normalize_selection(category, aircraft_class, pathway)
    today = today or timezone.localdate()
    fields = ('pk','logbook_number','date','route','route_data','duration','simulator','dual','solo',
              'pilot_in_command','cross_country','night','instrument','simulated_instrument',
              'landings_day','landings_night','night_full_stop_count',
              'aircraft_type__aircraft_category','aircraft_type__aircraft_class',
              'aircraft_type__compleks','aircraft_type__turbine')
    rows = list(Flight.objects.filter(user=user, date__lte=today).values(*fields))
    attach_tower_airports(rows)
    approaches = {}
    from flights.models import Approach
    for item in Approach.objects.filter(flight_object__user=user, flight_object__date__lte=today).exclude(approach_type='VISUAL').values('flight_object_id','approach_type','number'):
        approaches.setdefault(item['flight_object_id'], []).append(item)
    if category == 'A':
        credit = instrument_airplane_device_credit(user)['device_credit']
        progress = evaluate(rows, approaches, credit, today)
    else:
        from .certificate_category_progress import evaluate_category
        progress = evaluate_category(rows, approaches, today, category, aircraft_class, pathway)
    from .models import CertificateRequirementCompletion
    completed = dict(CertificateRequirementCompletion.objects.filter(user=user, aircraft_category=category, aircraft_class=aircraft_class, pathway=pathway).values_list('requirement','completed_on'))
    month = today.year * 12 + today.month - 1 - 2
    recent_cutoff = date(month // 12, month % 12 + 1, 1)
    for certificate, requirements in progress.items():
        for row in requirements:
            row['key'] = certificate + ':' + slugify(row['label'])
            row['can_mark'] = row['label'] in MANUAL_ITEMS[certificate]
            recorded = completed.get(row['key'])
            row['manual'] = bool(recorded and recorded <= today and
                (not row['label'].startswith('Recent practical-test preparation') and not row['label'].startswith('Recent instrument instruction') or recorded >= recent_cutoff))
            row['completed_on'] = recorded
            if row['manual']:
                row['met'], row['review'] = True, False
    return progress


def certificate_completion(progress):
    """Section completion includes every experience item and both test confirmations."""
    return {certificate: bool(rows) and all(row['met'] for row in rows)
            for certificate, rows in progress.items()}
