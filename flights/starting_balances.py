"""Validation for aggregate history; these are not individual flight records."""
from decimal import Decimal
from django.core.exceptions import ValidationError
from .local_dates import validate_flight_date

AIRCRAFT_HOURS = ('pilot_in_command', 'second_in_command', 'cross_country', 'solo', 'instrument', 'night')
TRAINING_HOURS = ('instructor', 'dual', 'simulated_instrument')
HOUR_FIELDS = ('total_time', 'simulator') + AIRCRAFT_HOURS + TRAINING_HOURS


def validate_balance(balance):
    errors = {}
    if balance.total_time is None:
        errors['total_time'] = 'Enter Total Time.'
    if balance._state.adding and not balance.balance_through:
        errors['balance_through'] = 'Enter Totals Through.'
    from .operating_rules import OPERATING_RULE_FIELDS
    if sum(bool(getattr(balance, name)) for name in OPERATING_RULE_FIELDS) != 1:
        errors['__all__'] = 'Select one Operating Rule.'
    if balance.aircraft_type_id and balance.user_id:
        from .models import Aircraft
        if not Aircraft.objects.filter(pk=balance.aircraft_type_id, user_id=balance.user_id).exists():
            errors['aircraft_type'] = 'Choose an aircraft from your account.'
    value = lambda name: getattr(balance, name, None) or Decimal('0.0')
    for name in HOUR_FIELDS:
        if value(name) < 0:
            errors[name] = 'Hours cannot be negative.'
    for name in AIRCRAFT_HOURS:
        if value(name) > value('total_time'):
            errors[name] = 'Cannot exceed Total Time.'
    if value('pilot_in_command') + value('second_in_command') > value('total_time'):
        errors['second_in_command'] = 'PIC and SIC combined cannot exceed Total Time.'
    for name in TRAINING_HOURS:
        if value(name) > value('total_time') + value('simulator'):
            errors[name] = 'Cannot exceed flight and simulator time combined.'
    if value('instrument') + value('simulated_instrument') > value('total_time') + value('simulator'):
        errors['simulated_instrument'] = 'Combined instrument time cannot exceed flight and simulator time.'
    if value('solo') > value('pilot_in_command'):
        errors['solo'] = 'Solo time must also be included in PIC.'
    for name in ('balance_through', 'last_flown'):
        day = getattr(balance, name, None)
        if day:
            try:
                validate_flight_date(day)
            except ValidationError:
                errors[name] = 'Date cannot be in the future.'
    if balance.balance_through and balance.last_flown and balance.last_flown > balance.balance_through:
        errors['last_flown'] = 'Cannot be after Totals Through.'
    if errors:
        raise ValidationError(errors)
