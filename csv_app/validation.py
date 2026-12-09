from logbook.date_formats import DATE_INPUT_FORMATS
import csv
import io
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .formatters import format_route
from .export_columns import EXPORT_ONLY_HEADERS

def configured_import_limits():
    from django.conf import settings
    from django.core.exceptions import ImproperlyConfigured
    rows = getattr(settings, 'CSV_IMPORT_MAX_ROWS', 10_000)
    size = getattr(settings, 'CSV_IMPORT_MAX_BYTES', 20 * 1024 * 1024)
    if not isinstance(rows, int) or not 1 <= rows <= 10_000:
        raise ImproperlyConfigured('CSV_IMPORT_MAX_ROWS must be between 1 and 10000.')
    if not isinstance(size, int) or not 1024 * 1024 <= size <= 20 * 1024 * 1024:
        raise ImproperlyConfigured('CSV_IMPORT_MAX_BYTES must be between 1 MiB and 20 MiB.')
    return rows, size


MAX_ROWS, MAX_BYTES = configured_import_limits()
HEADERS = ['date', 'aircraft', 'registration', 'route', 'duration',
           'pilot in command', 'second in command', 'cross country', 'night',
           'instrument', 'approaches', 'day landing', 'night landing',
           'simulated instrument', 'instructor', 'dual', 'solo', 'simulator', 'remarks']
DEVICE_HEADERS = ['device type', 'device id', 'atd type', 'instrument credit eligible']
OPTIONAL_HEADERS = DEVICE_HEADERS + ['launch method', 'holding', 'approach types', 'night full stops', 'operating rules']
ALIASES = {'type': 'aircraft', 'aircraft type': 'aircraft', 'reg': 'registration',
           'pic': 'pilot in command', 'sic': 'second in command', 'xc': 'cross country',
           'x country': 'cross country', 'ifr': 'instrument', 'appr': 'approaches',
           'approach': 'approaches', 'day ldg': 'day landing', 'night ldg': 'night landing',
           'sim inst': 'simulated instrument', 'cfi': 'instructor', 'sim': 'simulator'}


class CSVValidationError(ValueError):
    pass


class CSVPreviewExpired(CSVValidationError):
    pass


def role_hour_errors(raw, duration, strict=False):
    """Whole-entry selections cannot store partial role/device durations.

    Legacy canonical CSVs use 0/1 selection flags. Mapped exports explicitly
    contain hours, so even a positive 1 must match the full duration there.
    """
    errors = {}
    for index in (5, 6, 7, 14, 15, 16, 17):
        logged = number(raw[index])
        if logged > 0 and logged != duration and (strict or logged != 1):
            errors[HEADERS[index]] = (f'Logged {logged} of {duration} hours. Partial hours need review. '
                'Enter the full duration to accept it, clear this field, or exclude the row.')
    return errors


def holding_value(value):
    value = value.strip().lower()
    if value in ('', 'no', 'false', 'n'):
        return False
    if value in ('yes', 'true', 'y'):
        return True
    try:
        return number(value, integer=True) > 0
    except CSVValidationError:
        raise CSVValidationError('Holding: Use Yes, No, or a nonnegative count.') from None


def number(value, integer=False):
    try:
        value = Decimal(value.strip() or '0')
    except InvalidOperation:
        raise CSVValidationError('Numbers must contain a valid numeric value.')
    if not value.is_finite() or value < 0:
        raise CSVValidationError('Numbers must be finite and nonnegative.')
    if integer:
        if value != value.to_integral_value() or value > 2147483647:
            raise CSVValidationError('Counts must be nonnegative whole numbers within the supported range.')
        return int(value)
    if value > Decimal('99.9'):
        raise CSVValidationError('Per-flight hours must not exceed 99.9.')
    return value.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)


def parse_csv(content):
    if not isinstance(content, str) or len(content.encode('utf-8')) > MAX_BYTES:
        raise CSVValidationError(f'The CSV must be no larger than {MAX_BYTES // (1024 * 1024)} MB.')
    if '\x00' in content:
        raise CSVValidationError('The CSV contains invalid null characters.')
    try:
        reader = csv.reader(io.StringIO(content.lstrip('\ufeff')), strict=True)
        header = next(reader, None)
        if not header:
            raise CSVValidationError('The CSV is empty or has no header.')
        normalized = []
        for cell in header:
            name = re.sub(r'[_-]+', ' ', cell.strip().lower())
            name = ' '.join(name.split())
            normalized.append(ALIASES.get(name, name))
        legacy = normalized == HEADERS[:10] + HEADERS[11:]
        extended = (normalized[:len(HEADERS)] == HEADERS and
                    len(set(normalized)) == len(normalized) and
                    all(name in OPTIONAL_HEADERS + EXPORT_ONLY_HEADERS for name in normalized[len(HEADERS):]))
        if not extended and not legacy:
            raise CSVValidationError('Use the 19-column format with optional device, launch, holding or approach-type columns, or the older 18-column download.')
        rows, preview = [], []
        for line, raw in enumerate(reader, start=2):
            if not any(cell.strip() for cell in raw):
                continue
            try:
                if len(raw) != len(header):
                    raise CSVValidationError(f'Expected {len(header)} columns, found {len(raw)}.')
                if len(rows) >= MAX_ROWS:
                    raise CSVValidationError(f'Import at most {MAX_ROWS:,} flights at a time.')
                remarks_index = 17 if legacy else 18
                raw = [cell if index == remarks_index else cell.strip() for index, cell in enumerate(raw)]
                if legacy:
                    raw.insert(10, '0')
                date = None
                for fmt in DATE_INPUT_FORMATS:
                    try:
                        date = datetime.strptime(raw[0], fmt).date()
                        break
                    except ValueError:
                        pass
                if date is None:
                    raise CSVValidationError('Use Nov 30, 2026, YYYY-MM-DD, MM/DD/YYYY, or MM-DD-YYYY for dates.')
                from flights.local_dates import validate_flight_date
                from django.core.exceptions import ValidationError
                try:
                    validate_flight_date(date)
                except ValidationError as error:
                    raise CSVValidationError('Date: ' + error.messages[0]) from error
                if not raw[4]:
                    raise CSVValidationError('Duration is required.')
                simulator = number(raw[17]) > 0
                for index, label, limit in [(1, 'Aircraft type', 15), (2, 'Registration', 10), (3, 'Route', 50)]:
                    required = index == 1 or not simulator
                    if (required and not raw[index]) or len(raw[index]) > limit:
                        raise CSVValidationError(f'{label} is required and must be at most {limit} characters.')
                from flights.remarks import validate_remarks
                from django.core.exceptions import ValidationError
                try:
                    validate_remarks(raw[18])
                except ValidationError as exc:
                    raise CSVValidationError('Remarks: ' + ' '.join(exc.messages)) from exc
                if len(raw[18]) > 500:
                    raise CSVValidationError('Remarks must be at most 500 characters.')
                values = {
                    'date': date, 'aircraft': raw[1], 'registration': raw[2],
                    'route': format_route(raw[3]), 'duration': number(raw[4]),
                    'night': number(raw[8]), 'instrument': number(raw[9]),
                    'approaches': number(raw[10], integer=True),
                    'landings_day': number(raw[11], integer=True),
                    'landings_night': number(raw[12], integer=True),
                    'simulated_instrument': number(raw[13]), 'remarks': raw[18],
                }
                extra = dict(zip(normalized[len(HEADERS):], raw[len(HEADERS):])) if extended else {}
                stop = extra.get('night full stops', '').strip()
                values['night_full_stop_count'] = number(stop, integer=True) if stop else None
                selection_errors = role_hour_errors(raw, values['duration'])
                if selection_errors:
                    field, message = next(iter(selection_errors.items()))
                    raise CSVValidationError(f'{field.capitalize()}: {message}')
                for index, field in [(5, 'pilot_in_command'), (6, 'second_in_command'),
                                     (7, 'cross_country'), (14, 'instructor'),
                                     (15, 'dual'), (16, 'solo'), (17, 'simulator')]:
                    values[field] = number(raw[index]) > 0
                values['hold'] = holding_value(extra.get('holding', ''))
                from .approaches import approach_details, format_approaches
                details = approach_details(extra.get('approach types', ''),
                    values['approaches'] if raw[10] else None)
                from flights.approach_locations import route_airports
                allowed_airports = route_airports(values['route'])
                if any(item.get('airport') and item['airport'] not in allowed_airports for item in details):
                    raise CSVValidationError('Approach airport: Choose an airport from the route.')
                values['approach_details'] = details
                values['approaches'] = sum(item['number'] for item in details)
                extra['approach types'] = format_approaches(details)
                extra['holding'] = 'Yes' if values['hold'] else 'No'
                method = extra.get('launch method', '').upper()
                if method:
                    from flights.launch_methods import LAUNCH_CHOICES
                    labels = {label.upper(): code for code, label in LAUNCH_CHOICES}
                    method = labels.get(method, method)
                    if method not in dict(LAUNCH_CHOICES):
                        raise CSVValidationError('Choose Aerotow, Ground Launch, or Self-launch.')
                    if simulator:
                        raise CSVValidationError('Launch method requires an actual glider flight.')
                    values['launch_method'] = method
                rule = extra.get('operating rules', '').strip()
                if rule:
                    from flights.operating_rules import OPERATING_RULE_CODES
                    rule = re.sub(r'^part\s*', '', rule, flags=re.I).strip()
                    if rule not in OPERATING_RULE_CODES:
                        raise CSVValidationError('Operating rules: choose Part 91, 121, 125, 135 or 137.')
                    if simulator:
                        raise CSVValidationError('Operating rules apply to aircraft flights.')
                    values['operating_rule'] = rule
                    extra['operating rules'] = rule
                metadata = {name.replace(' ', '_'): extra.get(name, '') for name in DEVICE_HEADERS[:3]}
                metadata['device_type'] = metadata['device_type'].upper()
                metadata['atd_type'] = metadata['atd_type'].upper()
                from .devices import device_classification
                metadata['device_type'], metadata['atd_type'] = device_classification(metadata['device_type'],metadata['atd_type'])
                flag = extra.get('instrument credit eligible', '').lower()
                if flag not in ('', '0', '1', 'false', 'true', 'no', 'yes'):
                    raise CSVValidationError('Instrument credit eligible must be 1 or 0.')
                metadata['instrument_credit_eligible'] = flag in ('1', 'true', 'yes')
                if any(metadata.values()):
                    if not simulator:
                        raise CSVValidationError('Select Sim for training device details.')
                    if len(metadata['device_id']) > 100:
                        raise CSVValidationError('Device ID must be at most 100 characters.')
                    if metadata['atd_type'] and metadata['device_type'] != 'ATD':
                        raise CSVValidationError('BATD/AATD requires ATD.')
                    values.update(metadata)
                    extra.update({name:metadata[name.replace(' ','_')] for name in DEVICE_HEADERS[:3]})
                    from flights.simulator_validation import validate_simulator_entry
                    # Aircraft ownership/category is checked again against the DB at import.
                    errors = validate_simulator_entry(values, aircraft_category='A')
                    if values['cross_country']:
                        errors['cross_country'] = 'Select either Sim or Cross-country.'
                    if errors:
                        if 'simulated_instrument' in errors:
                            raise CSVValidationError('Simulated Instrument: ' + errors['simulated_instrument'])
                        raise CSVValidationError('; '.join(errors.values()))
                from .flight_rules import flight_errors
                form_errors = flight_errors(values)
                if form_errors:
                    if 'night_full_stop_count' in form_errors:
                        raise CSVValidationError('Night full stops: ' + form_errors['night_full_stop_count'])
                    for field, label in (('instrument', 'Actual Instrument'), ('simulated_instrument', 'Simulated Instrument')):
                        if field in form_errors:
                            raise CSVValidationError(label + ': ' + form_errors[field])
                    if 'night' in form_errors:
                        raise CSVValidationError('Night: ' + form_errors['night'])
                    raise CSVValidationError('; '.join(form_errors.values()))
                rows.append(values)
                raw[3] = values['route']
                for index, field in [(4, 'duration'), (8, 'night'), (9, 'instrument'),
                                     (13, 'simulated_instrument'), (10, 'approaches'),
                                     (11, 'landings_day'), (12, 'landings_night')]:
                    raw[index] = str(values[field])
                for index, field in [(5, 'pilot_in_command'), (6, 'second_in_command'),
                                     (7, 'cross_country'), (14, 'instructor'),
                                     (15, 'dual'), (16, 'solo'), (17, 'simulator')]:
                    raw[index] = str(values['duration'] if values[field] else 0)
                preview.append(raw[:len(HEADERS)] + [extra.get(name, '') for name in OPTIONAL_HEADERS])
            except CSVValidationError as exc:
                raise CSVValidationError(f'Row {line}: {exc}') from exc
        if not rows:
            raise CSVValidationError('The CSV contains no flights.')
        return rows, preview
    except csv.Error as exc:
        raise CSVValidationError('The CSV has invalid quoting or an oversized field.') from exc
