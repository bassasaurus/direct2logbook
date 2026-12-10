"""An instrument approach requires some recorded instrument experience."""
from decimal import Decimal, InvalidOperation

MESSAGE = 'Actual or Simulated Instrument time required for approaches.'


def approach_instrument_errors(count, actual, simulated):
    try:
        if Decimal(str(count or 0)) > 0 and not any(
            Decimal(str(value or 0)) > 0 for value in (actual, simulated)
        ):
            return dict.fromkeys(('instrument', 'simulated_instrument'), MESSAGE)
    except (InvalidOperation, ValueError):
        pass  # The individual field validators explain malformed numbers.
    return {}


def instrument_approach_count(rows):
    """Visual approaches are recorded but do not require instrument time."""
    from flights.approach_choices import VISUAL_APPROACH
    return sum(row.get('number') or 0 for row in rows
               if row.get('approach_type') != VISUAL_APPROACH)
