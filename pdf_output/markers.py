"""User-selected export markers. Never infer a checkride from flight remarks."""
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError
from flights.models import Aircraft, Flight, Imported

METRICS = {'total_time': 'Total Time', 'pilot_in_command': 'PIC', 'second_in_command': 'SIC',
           'cross_country': 'Cross-Country', 'night': 'Night', 'instrument': 'Actual Instrument',
           'simulated_instrument': 'Simulated Instrument', 'dual': 'Dual Received',
           'instructor': 'Instructor', 'solo': 'Solo'}
ROLES = {'', 'pilot_in_command', 'second_in_command', 'cross_country', 'dual', 'instructor', 'solo'}
ENGINES = {'', 'turbine', 'piston', 'electric'}
CERTIFICATES = {'private': 'Private', 'instrument': 'Instrument', 'commercial': 'Commercial',
                'multi_engine': 'Multi Engine', 'cfi': 'CFI'}
MAX_MARKERS = 200


def _ids(values):
    if not isinstance(values, list) or len(values) > 50:
        raise ValidationError('Choose at most 50 aircraft or checkride flights.')
    if any(type(value) is not int or value <= 0 for value in values):
        raise ValidationError('Choose a valid aircraft or flight.')
    return values


def validate_config(config, user):
    if not config:
        return {}
    if not isinstance(config, dict) or type(config.get('enabled', False)) is not bool:
        raise ValidationError('Choose valid Logbook Markers options.')
    if not config.get('enabled'):
        return {}
    checks, rules = config.get('checkrides', []), config.get('rules', [])
    if not isinstance(checks, list) or len(checks) > 50 or not isinstance(rules, list) or len(rules) > 20:
        raise ValidationError('Use at most 50 custom flight markers and 20 milestone rules.')
    aircraft_ids = _ids(config.get('first_aircraft', []))
    if set(aircraft_ids) - set(Aircraft.objects.filter(user=user, pk__in=aircraft_ids).values_list('pk', flat=True)):
        raise ValidationError('Choose aircraft from your own logbook.')
    certificates = config.get('certificates', [])
    if not isinstance(certificates, list) or len(certificates) > len(CERTIFICATES):
        raise ValidationError('Choose valid certificate and rating markers.')
    cleaned_certificates, certificate_names = [], set()
    for item in certificates:
        if not isinstance(item, dict) or item.get('certificate') not in CERTIFICATES:
            raise ValidationError('Choose Private, Instrument, Commercial, Multi Engine, or CFI.')
        name = item['certificate']
        if name in certificate_names:
            raise ValidationError('Choose each certificate or rating marker only once.')
        certificate_names.add(name)
        cleaned_certificates.append({'certificate': name, 'flight_id': _ids([item.get('flight_id')])[0]})
    certificate_ids = {item['flight_id'] for item in cleaned_certificates}
    if certificate_ids - set(Flight.objects.filter(user=user, pk__in=certificate_ids).exclude(simulator=True).values_list('pk', flat=True)):
        raise ValidationError('Choose certificate and rating flights from your own flight logbook.')
    cleaned_checks, flight_ids = [], []
    for item in checks:
        if not isinstance(item, dict):
            raise ValidationError('Choose valid flight marker details.')
        flight_id = _ids([item.get('flight_id')])[0]
        category = item.get('category')
        if category not in ('custom', 'initial_passed', 'initial_failed', 'other_failed'):
            raise ValidationError('Choose a valid flight marker type.')
        label = ' '.join(str(item.get('label', '')).split())
        if not label or len(label) > 70:
            raise ValidationError('Give each flight marker a label of 1–70 characters.')
        if flight_id in flight_ids:
            raise ValidationError('Add each custom flight marker only once.')
        flight_ids.append(flight_id)
        cleaned_checks.append({'flight_id': flight_id, 'category': category, 'label': label})
    if set(flight_ids) - set(Flight.objects.filter(user=user, pk__in=flight_ids).exclude(simulator=True).values_list('pk', flat=True)):
        raise ValidationError('Choose marker flights from your own flight logbook.')
    cleaned_rules = []
    for item in rules:
        if not isinstance(item, dict):
            raise ValidationError('Choose valid milestone rules.')
        metric, engine, role = item.get('metric', 'total_time'), item.get('engine', ''), item.get('role', '')
        if metric not in METRICS or engine not in ENGINES or role not in ROLES:
            raise ValidationError('Choose valid milestone criteria.')
        aircraft_id = item.get('aircraft_id') or None
        if aircraft_id and aircraft_id not in aircraft_ids:
            _ids([aircraft_id])
            if not Aircraft.objects.filter(user=user, pk=aircraft_id).exists():
                raise ValidationError('Choose aircraft from your own logbook.')
        # An opening balance has separate role totals, not intersections of roles.
        if role and (metric not in ('total_time', role)):
            raise ValidationError('Use Total Time with a role filter, or select that role as the time measure.')
        try:
            threshold = Decimal(str(item.get('hours')))
            if not threshold.is_finite() or threshold <= 0 or threshold > 9999999 or threshold != threshold.quantize(Decimal('.1')):
                raise InvalidOperation
        except (InvalidOperation, TypeError, ValueError):
            raise ValidationError('Milestone hours must be positive, with at most one decimal place.')
        label = ' '.join(str(item.get('label', '')).split())
        if len(label) > 70:
            raise ValidationError('Keep milestone labels to 70 characters.')
        cleaned_rules.append({'hours': str(threshold), 'metric': metric, 'engine': engine,
                              'role': role, 'aircraft_id': aircraft_id, 'label': label})
    excluded, labels = config.get('excluded', []), config.get('labels', {})
    if (not isinstance(excluded, list) or len(excluded) > MAX_MARKERS or
            any(not isinstance(key, str) or len(key) > 80 for key in excluded) or
            not isinstance(labels, dict) or len(labels) > MAX_MARKERS or
            any(not isinstance(key, str) or len(key) > 80 or not isinstance(value, str) or
                not value.strip() or len(value) > 70 for key, value in labels.items())):
        raise ValidationError('Choose valid marker labels and selections.')
    for name in ('primary', 'failed'):
        if type(config.get(name, True)) is not bool:
            raise ValidationError('Choose valid checkride options.')
    return {'enabled': True, 'primary': config.get('primary', True), 'failed': config.get('failed', True),
            'certificates': cleaned_certificates, 'checkrides': cleaned_checks, 'rules': cleaned_rules, 'first_aircraft': list(dict.fromkeys(aircraft_ids)),
            'excluded': excluded, 'labels': {key: ' '.join(value.split()) for key, value in labels.items()}}


@dataclass(frozen=True)
class MarkerPlan:
    entries: tuple = ()
    warnings: tuple = ()


def resolve_markers(user, config, *, validated=False):
    config = config if validated else validate_config(config, user)
    if not config:
        return MarkerPlan()
    flights = list(Flight.objects.filter(user=user).exclude(simulator=True).select_related('aircraft_type').order_by('date', 'pk'))
    balances = list(Imported.objects.filter(user=user).select_related('aircraft_type'))
    by_id = {flight.pk: flight for flight in flights}
    entries, warnings = [], []

    def add(key, flight, label, rule_index=None):
        entries.append({'key': key, 'flight_id': flight.pk, 'number': flight.logbook_number,
                        'date': flight.date.isoformat(), 'route': flight.route,
                        'label': config.get('labels', {}).get(key, label), 'included': key not in config.get('excluded', [])})
        if rule_index is not None:
            entries[-1]['rule_index'] = rule_index

    for certificate in config.get('certificates', []):
        name = certificate['certificate']
        flight = by_id.get(certificate['flight_id'])
        if flight:
            add(f'certificate:{name}', flight, CERTIFICATES[name])
    for check in config['checkrides']:
        category = check['category']
        if not (category == 'custom' or (config['primary'] and category.startswith('initial_')) or
                (config['failed'] and category.endswith('_failed'))):
            continue
        flight = by_id.get(check['flight_id'])
        if flight:
            suffix = ' — Failed' if category.endswith('_failed') else ''
            add(f"checkride:{flight.pk}", flight, check['label'] + suffix)
    for aircraft_id in config['first_aircraft']:
        flight = next((row for row in flights if row.aircraft_type_id == aircraft_id), None)
        if flight:
            add(f'first:{aircraft_id}', flight, f'First Logged Flight: {flight.aircraft_type}')
            if any(row.aircraft_type_id == aircraft_id and row.total_time for row in balances):
                warnings.append(f'{flight.aircraft_type}: previous totals exist; this marks the first dated flight, not a verified first-ever flight.')
        else:
            warnings.append('A selected aircraft has no dated flight to mark.')
    for rule_index, rule in enumerate(config['rules']):
        metric, engine, role, aircraft_id = rule['metric'], rule['engine'], rule['role'], rule['aircraft_id']
        def matches(row):
            return (not aircraft_id or row.aircraft_type_id == aircraft_id) and (not engine or getattr(row.aircraft_type, engine))
        balance_field = role or metric
        running = sum((Decimal(str(getattr(row, balance_field) or 0)) for row in balances if matches(row)), Decimal('0'))
        threshold = Decimal(rule['hours'])
        parts = [f'{threshold:,.1f} hr', engine.title() if engine else '', METRICS[role or metric]]
        if aircraft_id:
            parts.append(str(next((row.aircraft_type for row in [*flights, *balances] if row.aircraft_type_id == aircraft_id), 'Aircraft')))
        label = rule['label'] or ' '.join(part for part in parts if part)
        if running >= threshold:
            warnings.append(f'{label}: reached in Previous Aircraft Totals; no dated flight can be assigned.')
            continue
        found = None
        for flight in flights:
            if not matches(flight) or (role and not getattr(flight, role)):
                continue
            value = flight.duration if metric == 'total_time' else getattr(flight, metric)
            if isinstance(value, bool):
                value = flight.duration if value else 0
            running += Decimal(str(value or 0))
            if running >= threshold:
                found = flight
                break
        if found:
            identity = {key: value for key, value in rule.items() if key != 'label'}
            key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:16]
            if not any(item['key'] == f'milestone:{key}' for item in entries):
                add(f'milestone:{key}', found, label, rule_index=rule_index)
        else:
            warnings.append(f'{label}: not yet reached.')
    entries.sort(key=lambda item: (item['date'], item['flight_id'], item['key']))
    if len(entries) > MAX_MARKERS:
        raise ValidationError(f'Choose at most {MAX_MARKERS} markers per export.')
    return MarkerPlan(tuple(entries), tuple(dict.fromkeys(warnings)))
