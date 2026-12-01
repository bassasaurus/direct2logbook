"""Separate instrument recency scopes for the aircraft in 14 CFR 61.57(c)."""
INSTRUMENT_CATEGORY_CHOICES = (
    ('A', 'Airplane'), ('R', 'Helicopter'), ('PL', 'Powered-Lift'), ('AS', 'Airship'),
)
INSTRUMENT_CLASSIFICATIONS = {
    'A': ('A', None), 'R': ('R', 'HELO'), 'PL': ('PL', None), 'AS': ('LTA', 'AIRSHIP'),
}


def instrument_category_for_aircraft(aircraft):
    for code, (category, klass) in INSTRUMENT_CLASSIFICATIONS.items():
        if aircraft.aircraft_category == category and (klass is None or aircraft.aircraft_class == klass):
            return code
    return ''
