"""Domain validation shared by web forms, API writes, and CSV imports."""
import re
from decimal import Decimal, InvalidOperation
from flights.aircraft_classification import CLASSES_BY_CATEGORY, class_required
from flights.aircraft_characteristics import ENGINE_FIELDS, WAKE_FIELDS, engine_required

FLIGHT_ROLES = ('pilot_in_command', 'second_in_command', 'solo', 'dual', 'instructor')
AIRCRAFT_SELECTIONS = {
    'engine': ENGINE_FIELDS,
    'weight_category': WAKE_FIELDS,
}
from flights.operating_rules import OPERATING_RULE_FIELDS as OPERATING_RULES


def effective_values(data, instance, fields):
    """Merge submitted fields with stored values for updates, including PATCH."""
    return {name: data.get(name, getattr(instance, name, None)) for name in fields}


def fields_changed(values, instance, normalize=lambda value: value):
    if instance is None or instance._state.adding:
        return True
    return any(normalize(value) != normalize(getattr(instance, name))
               for name, value in values.items())


def flight_rule_errors(data, instance=None):
    from flights.operating_rules import OPERATING_RULE_CODES
    values = effective_values(data, instance, ('operating_rule', 'simulator', 'legacy_operating_rules'))
    rule = values['operating_rule'] or ''
    if values['simulator']:
        return {'operating_rule': 'Operating rules apply to aircraft flights.'} if rule else {}
    if rule not in OPERATING_RULE_CODES and not (not rule and instance is not None and not instance._state.adding and values['legacy_operating_rules'] is not None):
        return {'operating_rule': 'Choose one operating rule.'}
    return {}


def flight_time_errors(data, instance=None):
    """Check effective hours, preserving explicit clears and partial updates.

    Adapters own numeric parsing and field errors. These rules compare parsed
    values only; malformed values remain the responsibility of those fields.
    """
    errors = {}
    hours = effective_values(data, instance, ('night', 'duration'))
    if hours['duration'] in (None, ''):
        errors['duration'] = 'Required'
    try:
        night = Decimal(str(hours['night'] or 0))
        duration = Decimal(str(hours['duration']))
        from flights.duration import MAX_FLIGHT_DURATION, DURATION_LIMIT_MESSAGE, MIN_FLIGHT_DURATION, DURATION_MIN_MESSAGE
        if duration.is_finite() and duration < MIN_FLIGHT_DURATION:
            errors['duration'] = DURATION_MIN_MESSAGE
        if duration.is_finite() and duration > MAX_FLIGHT_DURATION:
            errors['duration'] = DURATION_LIMIT_MESSAGE
        if night.is_finite() and duration.is_finite() and duration >= 0 and night > duration:
            errors['night'] = 'Night cannot exceed Duration.'
    except (InvalidOperation, TypeError, ValueError):
        pass  # Numeric/required field validators provide the relevant error.
    instrument_hours = effective_values(data, instance, ('instrument', 'simulated_instrument', 'duration'))
    for field in ('instrument', 'simulated_instrument'):
        try:
            total = Decimal(str(instrument_hours['duration']))
            logged = Decimal(str(instrument_hours[field] or 0))
            if total.is_finite() and logged.is_finite() and total > 0 and logged > total:
                errors[field] = 'Cannot exceed duration.'
        except (InvalidOperation, TypeError, ValueError):
            pass  # Field validators handle missing or malformed numbers.
    combined = effective_values(data, instance, ('instrument', 'simulated_instrument', 'duration', 'simulator'))
    if not combined['simulator'] and not any(field in errors for field in ('instrument', 'simulated_instrument')):
        try:
            total, actual, simulated = (Decimal(str(combined[name] or 0)) for name in ('duration', 'instrument', 'simulated_instrument'))
            if all(value.is_finite() for value in (total, actual, simulated)) and total > 0 and actual >= 0 and simulated >= 0 and actual + simulated > total:
                errors['instrument'] = errors['simulated_instrument'] = 'Combined instrument time cannot exceed Duration.'
        except (InvalidOperation, TypeError, ValueError):
            pass
    return errors


def flight_approach_errors(data, instance=None, *, approaches=None, count=None,
                           check_airports=True):
    """Validate the approaches that will remain after this write.

    Callers resolve PATCH merges, replacements, and deleted form rows first.
    CSVs without identified approaches may supply only their recorded count.
    This function does not query related rows or change the submitted data.
    """
    from flights.approach_instrument import approach_instrument_errors, instrument_approach_count
    from flights.approach_locations import approach_airport_errors
    if approaches is not None:
        approaches = tuple(approaches)
        if check_airports:
            route = data.get('route', getattr(instance, 'route', ''))
            errors = approach_airport_errors(approaches, route)
            if errors:
                return errors
        count = instrument_approach_count(approaches)
    hours = effective_values(data, instance, ('instrument', 'simulated_instrument'))
    return approach_instrument_errors(count, hours['instrument'], hours['simulated_instrument'])


def validate_flight(data, instance):
    errors = flight_rule_errors(data, instance)
    from .local_dates import validate_flight_date
    from django.core.exceptions import ValidationError
    try:
        validate_flight_date(data.get('date', getattr(instance, 'date', None)))
    except ValidationError as error:
        errors['date'] = error.messages[0]
    landing = effective_values(data, instance, ('night_full_stop_count', 'landings_night', 'night'))
    count = landing['night_full_stop_count']
    if data.get('night_landings_full_stop') and 'night_full_stop_count' not in data:
        errors['night_full_stop_count'] = 'Enter the number of night full stops.'
    if count is not None:
        if count < 0 or int(count) != count:
            errors['night_full_stop_count'] = 'Use a whole number of zero or more.'
        elif count > (landing['landings_night'] or 0):
            errors['night_full_stop_count'] = 'Full stops cannot exceed Night landings.'
        if count > 0 and not (landing['night'] or 0) > 0:
            errors['night'] = 'Night time required for Full Stops.'
    errors.update(flight_time_errors(data, instance))
    from flights.launch_methods import validate_launch_method
    errors.update(validate_launch_method(data, instance))
    links = effective_values(data, instance, ('aircraft_type', 'registration'))
    aircraft, tail = links['aircraft_type'], links['registration']
    if aircraft is not None and tail is not None and tail.aircraft_id != aircraft.pk:
        errors['registration'] = f'{tail.registration} is assigned to {tail.aircraft.aircraft_type}. Choose a tailnumber for {aircraft.aircraft_type}.'
    device = effective_values(data, instance, ('simulator', 'device_type', 'device_id', 'atd_type',
        'instrument_credit_eligible', 'dual', 'simulated_instrument', 'duration', 'training_program'))
    if device['training_program'] not in (None, '', '121', '141', '142'):
        errors['training_program'] = 'Choose Part 121, 141 or 142.'
    if not device['simulator'] and device['training_program']:
        errors['training_program'] = 'Select Sim first.'
    if not device['simulator']:
        if tail is None:
            errors['registration'] = 'Choose a tailnumber.'
        if not data.get('route', getattr(instance, 'route', '')):
            errors['route'] = 'Enter a route.'
        if device['device_type'] or device['device_id']:
            errors['device_type'] = 'Select Sim first.'
        if device['instrument_credit_eligible']:
            errors['instrument_credit_eligible'] = 'Select Sim first.'
    if device['atd_type'] and device['device_type'] != 'ATD':
        errors['atd_type'] = 'Requires ATD.'
    metadata = {name: device[name] or '' for name in ('device_type', 'device_id', 'atd_type')}
    previous = {name: getattr(instance, name, '') or '' for name in metadata}
    require_device = instance is None or instance._state.adding
    require_device = require_device or any(name in data for name in metadata) or metadata != previous
    require_device = require_device or (instance and not instance._state.adding and not instance.simulator)
    from flights.simulator_validation import validate_simulator_entry
    simulator_errors = validate_simulator_entry(device, require_device=require_device,
        aircraft_category=getattr(aircraft, 'aircraft_category', None))
    errors.update(simulator_errors)
    roles = effective_values(data, instance, FLIGHT_ROLES)
    if not simulator_errors and fields_changed(roles, instance, bool) and not any(roles.values()):
        errors['pilot_in_command'] = 'Select PIC, SIC, Solo, Dual Received, or CFI.'

    solo_landings = effective_values(data, instance, ('solo', 'landings_day', 'landings_night'))
    if (fields_changed(solo_landings, instance, lambda value: value or 0)
            and solo_landings['solo']
            and not any((solo_landings[field] or 0) > 0 for field in ('landings_day', 'landings_night'))):
        errors['landings_day'] = 'Enter Day or Night landings for Solo.'

    sim_and_xc = effective_values(data, instance, ('simulator', 'cross_country'))
    if fields_changed(sim_and_xc, instance, bool) and all(sim_and_xc.values()):
        errors['cross_country'] = 'Select either Sim or Cross-country.'
    return errors


def validate_aircraft_classification(data, instance):
    errors = {}
    classification = effective_values(data, instance, ('aircraft_category', 'aircraft_class'))
    if not fields_changed(classification, instance):
        return errors
    category = classification['aircraft_category']
    aircraft_class = classification['aircraft_class'] or ''
    if category not in CLASSES_BY_CATEGORY:
        errors['aircraft_category'] = 'Choose an aircraft category.'
    elif class_required(category):
        if not aircraft_class:
            errors['aircraft_class'] = 'Choose an aircraft class.'
        elif aircraft_class not in CLASSES_BY_CATEGORY[category]:
            errors['aircraft_class'] = 'Aircraft category and class must agree.'
    elif aircraft_class:
        errors['aircraft_class'] = 'Class does not apply to this category.'
    return errors


def validate_aircraft(data, instance, user=None):
    errors = {}
    designator = effective_values(data, instance, ('aircraft_type',))
    if fields_changed(designator, instance) and not re.fullmatch(r'[A-Za-z0-9-]{1,15}', designator['aircraft_type'] or ''):
        errors['aircraft_type'] = 'Use 1–15 letters, numbers or hyphens.'

    errors.update(validate_aircraft_classification(data, instance))

    classification = effective_values(data, instance, ('aircraft_category', 'aircraft_class'))
    for group, fields in AIRCRAFT_SELECTIONS.items():
        choices = effective_values(data, instance, fields)
        if group == 'engine' and not engine_required(classification['aircraft_category'], classification['aircraft_class']):
            continue
        changed = fields_changed(choices, instance, bool)
        if group == 'engine':
            changed = changed or fields_changed(classification, instance)
        if changed and sum(map(bool, choices.values())) != 1:
            errors[group] = 'Choose one engine.' if group == 'engine' else 'Choose a wake category.'
    if case_duplicate('Aircraft', 'aircraft_type', designator['aircraft_type'], instance, user):
        errors['aircraft_type'] = 'This aircraft type already exists in your logbook.'
    return errors


def validate_tailnumber(data, instance, user=None):
    errors = {}
    registration = effective_values(data, instance, ('registration',))
    if fields_changed(registration, instance) and not 3 <= len(registration['registration'] or '') <= 8:
        errors['registration'] = 'Use 3–8 characters.'
    if case_duplicate('TailNumber', 'registration', registration['registration'], instance, user):
        errors['registration'] = 'This tailnumber already exists in your logbook.'
    aircraft = effective_values(data, instance, ('aircraft',))['aircraft']
    if instance is not None and instance.pk and aircraft is not None and aircraft.pk != instance.aircraft_id:
        from flights.models import Flight
        if Flight.objects.filter(registration_id=instance.pk).exclude(aircraft_type_id=aircraft.pk).exists():
            errors['aircraft'] = f'{instance.registration} has flights logged as {instance.aircraft.aircraft_type}. Keep {instance.aircraft.aircraft_type}, or correct those flights first.'
    return errors


def case_duplicate(model_name, field, value, instance, user):
    from django.apps import apps
    owner_id = getattr(user, 'pk', None) or getattr(instance, 'user_id', None)
    if not owner_id or not value:
        return False
    rows = apps.get_model('flights', model_name).objects.filter(user_id=owner_id, **{field + '__iexact': value})
    if instance and instance.pk:
        rows = rows.exclude(pk=instance.pk)
    return rows.exists()
