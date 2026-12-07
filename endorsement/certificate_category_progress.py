"""Evaluate the reviewed non-airplane Part 61 specifications against logged facts."""
from datetime import date
from decimal import Decimal
from .certificate_category_catalog import CATEGORY_REQUIREMENTS
from .certificate_requirements import TEST_CONFIRMATION_ITEMS

ZERO = Decimal('0')


def evaluate_category(rows, approaches, today, category, aircraft_class, pathway):
    from .certificate_progress import _route, tower_candidate, TOWER_NOTE, contributing_flights
    actual = [r for r in rows if not r['simulator'] and r['date'] <= today]
    selected = [r for r in actual if r['aircraft_type__aircraft_category'] == category and
                (not aircraft_class or r['aircraft_type__aircraft_class'] == aircraft_class)]
    sources = {'all': actual, 'selected': selected,
               'powered': [r for r in actual if r['aircraft_type__aircraft_category'] in ('A', 'R', 'PL') or
                           (r['aircraft_type__aircraft_category'] == 'LTA' and r['aircraft_type__aircraft_class'] == 'AIRSHIP')],
               'heavier': [r for r in actual if r['aircraft_type__aircraft_category'] in ('A', 'R', 'PL', 'GL')]}
    routes = {r['pk']: _route(r) for r in actual}
    month = today.year * 12 + today.month - 3
    cutoff = date(month // 12, month % 12 + 1, 1)

    def value(row, field):
        if field == 'instrument_total':
            return (row.get('instrument') or ZERO) + (row.get('simulated_instrument') or ZERO)
        return row.get(field) or ZERO

    def cross_country(row, atp=False):
        facts = routes[row['pk']]
        # §61.1(b): rotorcraft retains its >25 NM landing requirement even for ATP.
        rotorcraft = row['aircraft_type__aircraft_category'] == 'R'
        threshold = 25 if rotorcraft else 50
        landing = (row.get('landings_day') or 0) + (row.get('landings_night') or 0) > 0
        return bool(row['cross_country'] and facts and facts['furthest'] > threshold and
                    (landing or (atp and category != 'R')))

    def candidates(spec):
        filters = spec.get('filters', {})
        result = []
        for row in sources[spec.get('source', 'selected')]:
            if any(filters.get(flag) and not row.get(field) for flag, field in
                   [('dual', 'dual'), ('solo', 'solo'), ('pic', 'pilot_in_command')]):
                continue
            if filters.get('recent') and row['date'] < cutoff:
                continue
            if filters.get('xc') and not cross_country(row, filters.get('atp', False)):
                continue
            available = value(row, 'night') if filters.get('night') else (
                row['duration'] - value(row, 'night') if filters.get('day') else row['duration'])
            if (filters.get('night') or filters.get('day')) and available <= 0:
                continue
            if available < filters.get('min_hours', 0):
                continue
            result.append(row)
        return result

    def evaluate_item(spec):
        items = candidates(spec)
        if spec.get('towered'):
            items = [row for row in items if tower_candidate(row)]
        kind = spec['kind']
        result = dict(label=spec['label'], note=spec.get('note', ''), met=False, review=False)
        if spec.get('towered'):
            result['note'] = TOWER_NOTE
        if kind in ('hours', 'flights', 'operations'):
            if kind == 'hours':
                logged = sum((value(r, spec['field']) for r in items), ZERO)
                result.update(logged=f'{logged:,.1f} hr', required=f"{spec['target']:g} hr",
                              remaining=f"{max(spec['target'] - logged, ZERO):,.1f} hr")
            elif kind == 'flights':
                logged = len(items)  # One actual glider record is one flight / launch.
                result.update(logged=str(logged), required=str(spec['target']), remaining=str(max(spec['target']-logged, 0)),
                              **contributing_flights(items))
            else:
                def contribution(r):
                    return ((r.get('night_full_stop_count') or 0) if spec['filters'].get('night') and spec.get('full_stop') else
                            (r.get('landings_night') or 0) if spec['filters'].get('night') else
                            (r.get('landings_day') or 0) + (r.get('night_full_stop_count') or 0))
                logged = sum(contribution(r) for r in items)
                result.update(logged=str(logged), required=str(spec['target']), remaining=str(max(spec['target']-logged, 0)),
                              **contributing_flights(r for r in items if contribution(r) > 0))
            result['met'] = logged >= spec['target']
        elif kind == 'hours_or_flights':
            logged = sum((r['duration'] for r in items), ZERO)
            result.update(logged=f'{logged:,.1f} hr · {len(items)} flights', required=f"{spec['hours']} hr or {spec['flights']} flights",
                          met=logged >= spec['hours'] or len(items) >= spec['flights'],
                          **contributing_flights(items))
        elif kind == 'route':
            filters = spec['filters']
            found = []
            for row in items:
                facts = routes[row['pk']]
                if not facts:
                    continue
                if any(facts[key] < filters[key] or (filters.get('strict_' + key) and facts[key] == filters[key])
                       for key in ('total', 'furthest', 'leg') if key in filters):
                    continue
                if 'stops' in filters:
                    landings = ((row.get('landings_day') or 0) + (row.get('night_full_stop_count') or 0)
                                if filters.get('full_stop') else
                                (row.get('landings_day') or 0) + (row.get('landings_night') or 0))
                    if facts['points'] < filters['stops'] or landings < filters['stops']:
                        continue
                if len({a['approach_type'] for a in approaches.get(row['pk'], []) if a['approach_type']}) < filters.get('approaches', 0):
                    continue
                found.append(row)
            found.sort(key=lambda r: (routes[r['pk']]['total'], r['date'], r['pk']), reverse=True)
            best = found[0] if found else None
            facts = routes[best['pk']] if best else None
            result.update(required=spec['required'], flight=best, other_flights=found[1:], met=bool(best),
                          logged=(f"{facts['total']:.1f} NM total · {facts['furthest']:.1f} NM from departure · longest leg {facts['leg']:.1f} NM"
                                  if facts else 'No matching route recorded'))
        else:
            result.update(required=spec['required'], logged='Not Recorded — Confirm Manually')
        if spec.get('confirm'):
            result.update(confirmation_required=True, review=result['met'], met=False)
        # Source requirements are available with every displayed item.
        return result

    progress = {certificate: [evaluate_item(spec) for spec in specifications]
                for certificate, specifications in CATEGORY_REQUIREMENTS[(category, aircraft_class, pathway)].items()}
    for requirements in progress.values():
        requirements.extend({'label': label, 'required': '', 'logged': 'User Confirmation',
                             'met': False, 'review': False, 'is_test_confirmation': True}
                            for label in TEST_CONFIRMATION_ITEMS)
    return progress


def category_context(progress, completion, category, aircraft_class, pathway):
    from flights.aircraft_classification import CATEGORY_CHOICES, CLASS_CHOICES, CLASSES_BY_CATEGORY
    from .certificate_category_catalog import SOURCE_PARAGRAPHS
    names = dict(CLASS_CHOICES)
    classes = CLASSES_BY_CATEGORY[category] if category in ('R', 'LTA') else ()
    paths = (('standard', 'Standard Glider Experience'), ('experienced', 'Prior Heavier-Than-Air Experience')) if category == 'GL' else (
        (('heated', 'Balloon With Airborne Heater'), ('gas', 'Gas Balloon')) if aircraft_class == 'BALLOON' else ())
    titles = {'private': 'Private Pilot', 'instrument': 'Instrument Rating', 'commercial': 'Commercial Pilot', 'atp': 'Airline Transport Pilot (ATP)'}
    sections = []
    for certificate, rows in progress.items():
        if category == 'A':
            break
        private, commercial = SOURCE_PARAGRAPHS[(category, aircraft_class)]
        reference = {'private': private, 'commercial': commercial, 'instrument': '61.65(e)' if category == 'R' else '61.65(f)',
                     'atp': '61.161' if category == 'R' else '61.163'}[certificate]
        eligibility = {'private': '61.103', 'commercial': '61.123', 'instrument': '61.65', 'atp': '61.153'}[certificate]
        sections.append(dict(key=certificate, title=titles[certificate], rows=rows, complete=completion[certificate],
                             reference=reference, source_url='https://www.ecfr.gov/current/title-14/chapter-I/subchapter-D/part-61/section-' + reference.split('(')[0],
                             eligibility_url='https://www.ecfr.gov/current/title-14/chapter-I/subchapter-D/part-61/section-' + eligibility,
                             age=16 if certificate == 'private' and (category == 'GL' or aircraft_class == 'BALLOON') else
                                 17 if certificate == 'private' else 18 if certificate == 'commercial' else 23 if certificate == 'atp' else None))
    return {'progress_category_name': dict(CATEGORY_CHOICES)[category],
            'progress_class_choices': [(key, names[key]) for key in classes],
            'progress_path_choices': paths, 'certificate_sections': sections,
            'unsupported_certificates': [titles[key] for key in titles if key not in progress]}
