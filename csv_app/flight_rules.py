"""Use the Flight form's rules for imported flights, without saving anything."""
from flights.models import Flight
from flights.record_validation import validate_flight


def flight_errors(values, aircraft=None, tailnumber=None):
    attrs = {name: value for name, value in values.items()
             if name not in ('aircraft', 'registration', 'approaches', 'approach_details')}
    instance = Flight(aircraft_type=aircraft, registration=tailnumber, **attrs)
    data = {**attrs, 'aircraft_type': aircraft, 'registration': tailnumber}
    for name in ('device_type', 'device_id', 'atd_type'):
        data.setdefault(name, '')
    errors = validate_flight(data, instance)
    from flights.approach_instrument import approach_instrument_errors, instrument_approach_count
    count = instrument_approach_count(values['approach_details']) if 'approach_details' in values else values.get('approaches')
    errors.update(approach_instrument_errors(count, values.get('instrument'), values.get('simulated_instrument')))
    # The file's names are validated before this point. Resolve their identities
    # and category-dependent requirements after completing Aircraft/Tailnumbers.
    if values.get('registration') and tailnumber is None:
        errors.pop('registration', None)
    if aircraft is None:
        errors.pop('launch_method', None)
        if errors.get('instrument_credit_eligible') == 'Airplane device required.':
            errors.pop('instrument_credit_eligible')
    if 'operating_rule' not in values:
        errors.pop('operating_rule', None)  # The account default is applied after file review.
    return errors


def apply_account_rule_default(content, user):
    """Freeze missing rules in the reviewed file, rather than changing them at save."""
    import csv
    import io
    from decimal import Decimal, InvalidOperation
    from flights.operating_rules import default_operating_rule
    from .validation import HEADERS
    rows = list(csv.reader(io.StringIO(content)))
    if not rows or rows[0][:len(HEADERS)] != HEADERS:
        return content
    header = rows[0]
    if 'operating rules' not in header:
        header.append('operating rules')
        for row in rows[1:]:
            if row:
                row.append('')
    index = header.index('operating rules')
    default = default_operating_rule(user)
    for row in rows[1:]:
        if len(row) != len(header) or row[index].strip():
            continue
        try:
            simulator = Decimal(row[17] or '0') > 0
        except InvalidOperation:
            continue  # Normal row validation will explain the invalid value.
        if not simulator:
            row[index] = default
    output = io.StringIO()
    csv.writer(output).writerows(rows)
    return output.getvalue()
