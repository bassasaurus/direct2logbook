"""Stable names for pilot-confirmed Part 61 progress items."""
from django.utils.text import slugify
from flights.aircraft_classification import CATEGORY_CHOICES, CLASS_CHOICES, CLASSES_BY_CATEGORY
from .certificate_category_catalog import CATEGORY_REQUIREMENTS

PROGRESS_CATEGORIES = CATEGORY_CHOICES
PRIVATE_CONFIRMATION_ITEMS = ('Recent practical-test preparation', 'Night training cross-country', 'Solo long cross-country', 'Night training full-stop takeoffs / landings', 'Solo towered-airport full stops')

MANUAL_ITEMS = {
    'private': ('Total flight time', 'Flight training', 'Solo flight time', 'Cross-country flight training', 'Night flight training', 'Night training cross-country', 'Night training full-stop takeoffs / landings', 'Training by reference to instruments', 'Recent practical-test preparation', 'Solo cross-country', 'Solo long cross-country', 'Solo towered-airport full stops'),
    'instrument': ('PIC cross-country', 'PIC cross-country in airplanes', 'Actual / simulated instrument', 'Instrument instruction', 'Recent airplane instrument instruction', 'IFR training cross-country'),
    'commercial': ('Total pilot flight time', 'Powered-aircraft time', 'Airplane time', 'PIC time', 'Airplane PIC time', 'PIC cross-country', 'Airplane PIC cross-country', 'Flight training', 'View-limiting instrument training', 'Daytime training cross-country', 'Nighttime training cross-country', 'Recent practical-test preparation', 'Solo / supervised PIC-duty time', 'Solo long cross-country', 'Solo night VFR', 'Solo night towered takeoffs / landings'),
    'atp': ('Total pilot flight time', 'Cross-country', 'Night flight time', 'Instrument flight time', 'Airplane PIC', 'Airplane PIC cross-country', 'Airplane PIC night'),
}
TEST_CONFIRMATION_ITEMS = ('Knowledge Test Passed', 'Practical Test Passed')
MANUAL_ITEMS = {certificate: labels + TEST_CONFIRMATION_ITEMS for certificate, labels in MANUAL_ITEMS.items()}

AIRPLANE_REQUIREMENT_KEYS = tuple(certificate + ':' + slugify(label)
                                  for certificate, labels in MANUAL_ITEMS.items() for label in labels)

# Union of reviewed item identifiers; POST validation also checks the selected
# category/class/pathway, so a valid item from a different checklist is rejected.
for specifications in CATEGORY_REQUIREMENTS.values():
    for certificate, rows in specifications.items():
        MANUAL_ITEMS[certificate] = tuple(dict.fromkeys(MANUAL_ITEMS[certificate] + tuple(row['label'] for row in rows)))


def normalize_selection(category, aircraft_class='', pathway=''):
    category = category if category in dict(PROGRESS_CATEGORIES) else 'A'
    allowed = CLASSES_BY_CATEGORY[category] if category in ('R', 'LTA') else ()
    aircraft_class = aircraft_class if aircraft_class in allowed else (allowed[0] if allowed else '')
    paths = ('standard', 'experienced') if category == 'GL' else ('heated', 'gas') if aircraft_class == 'BALLOON' else ()
    pathway = pathway if pathway in paths else (paths[0] if paths else '')
    return category, aircraft_class, pathway


def allowed_requirements(category, aircraft_class='', pathway=''):
    selection = normalize_selection(category, aircraft_class, pathway)
    if selection != (category, aircraft_class, pathway):
        return set()
    if category == 'A':
        return set(AIRPLANE_REQUIREMENT_KEYS)
    return {certificate + ':' + slugify(label)
            for certificate, rows in CATEGORY_REQUIREMENTS[selection].items()
            for label in tuple(row['label'] for row in rows) + TEST_CONFIRMATION_ITEMS}


MANUAL_CHOICES = tuple((certificate + ':' + slugify(label), certificate.title() + ' · ' + label)
                       for certificate, labels in MANUAL_ITEMS.items() for label in labels)
