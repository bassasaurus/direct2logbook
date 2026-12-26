"""Prepare detached export data before ReportLab starts laying out pages.

This is the database/storage boundary shared by both layouts. Preparation never
rewrites signed records; it decrypts and verifies their existing snapshots.
"""
import base64
from dataclasses import dataclass, fields
import datetime
import logging
from types import SimpleNamespace
from urllib.parse import unquote, urlparse

from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.core.files.storage import default_storage

from flights.models import Flight, Imported, AllTotal, AircraftTotal, Power, Regs, Weight, AircraftAttributeTotal
from profile.models import Profile
from endorsement.models import Endorsement
from endorsement.participants import received
from .sections import DEFAULT_SECTIONS, validate_sections

logger = logging.getLogger(__name__)


class PreparedRows(tuple):
    """Read-only rows with the iteration contract used by existing layouts."""
    def all(self):
        return self


@dataclass(frozen=True)
class AircraftData:
    label: str
    aircraft_category: str = ''
    aircraft_class: str = ''

    def __str__(self):
        return self.label


@dataclass(frozen=True)
class ApproachData:
    approach_type: str
    number: object
    airport: str = ''
    runway: str = ''


@dataclass(frozen=True)
class HoldingData:
    hold: bool


@dataclass(frozen=True)
class FlightData:
    pk: object = None
    logbook_number: object = None
    date: object = None
    aircraft_type: object = None
    registration: object = None
    route: str = ''
    duration: object = 0
    night: object = 0
    instrument: object = 0
    simulated_instrument: object = 0
    landings_day: object = 0
    landings_night: object = 0
    pilot_in_command: bool = False
    second_in_command: bool = False
    cross_country: bool = False
    instructor: bool = False
    dual: bool = False
    solo: bool = False
    simulator: bool = False
    hold: bool = False
    remarks: str = ''
    intercepting_tracking: bool = False
    night_full_stop_count: object = None
    device_type: str = ''
    device_id: str = ''
    atd_type: str = ''
    training_program: str = ''
    cumulative_category_hours: object = None
    approach_set: PreparedRows = PreparedRows()
    holding_set: PreparedRows = PreparedRows()


@dataclass(frozen=True)
class TrainingData:
    pk: int
    kind: str
    fingerprint: str
    signed_data: dict
    print_status: str


@dataclass(frozen=True)
class ExportData:
    user: object
    as_of: datetime.date
    sections: frozenset
    include_training: bool
    sample: bool
    layout: str
    totals: tuple = ()
    aircraft_totals: tuple = ()
    power: tuple = ()
    rules: tuple = ()
    weights: tuple = ()
    attributes: tuple = ()
    flights: tuple = ()
    simulators: tuple = ()
    lessons: object = None
    opening_balances: tuple = ()
    ground: tuple = ()
    endorsements: tuple = ()
    signature_bytes: object = None
    markers: tuple = ()
    marker_warnings: tuple = ()


def aircraft_data(aircraft):
    return AircraftData(str(aircraft), getattr(aircraft, 'aircraft_category', ''),
                        getattr(aircraft, 'aircraft_class', ''))


def flight_data(record):
    values = {field.name: getattr(record, field.name, field.default) for field in fields(FlightData)}
    values['aircraft_type'] = aircraft_data(record.aircraft_type)
    values['registration'] = str(record.registration) if record.registration is not None else None
    values['approach_set'] = PreparedRows(ApproachData(item.approach_type, item.number,
        getattr(item, 'airport', ''), getattr(item, 'runway', '')) for item in record.approach_set.all())
    values['holding_set'] = PreparedRows(HoldingData(bool(item.hold)) for item in record.holding_set.all())
    return FlightData(**values)


def scalar_data(record):
    """Copy loaded scalar fields; no ORM instances reach the renderer."""
    return SimpleNamespace(**{name: value for name, value in vars(record).items() if not name.startswith('_')})


def training_data(record):
    from endorsement.solo_rescission import status
    payload = record.signed_data
    return TrainingData(record.pk, record.kind, record.fingerprint, payload, status(record, payload))


def signature_storage_key(profile):
    name = getattr(getattr(profile, 'signature', None), 'name', None)
    if name:
        return name
    rendered = getattr(profile, 'rendered_signature', None)
    if isinstance(rendered, str) and rendered.startswith(('http://', 'https://')):
        key = unquote(urlparse(rendered).path.lstrip('/'))
        if key:
            return key
    return None


def signature_data(user):
    try:
        profile = Profile.objects.filter(user=user).first()
        if profile is None:
            return None
        rendered = profile.rendered_signature
        if rendered and isinstance(rendered, str) and rendered.startswith('data:image'):
            return base64.b64decode(rendered.split(',', 1)[1])
        key = signature_storage_key(profile)
        if key:
            with default_storage.open(key, 'rb') as source:
                return source.read()
    except SoftTimeLimitExceeded:
        raise
    except Exception as error:
        # Preserve the existing non-fatal handling for unavailable pilot images.
        logger.warning('PDF sig: failed to load signature: %s', error)
    return None


def select_flights(user, *, sample, include_training, sections, layout):
    if sample:
        records = Flight.objects.filter(user=user).order_by('date', 'pk')[:50]
    elif settings.DEBUG:
        records = Flight.objects.filter(user=user).order_by('-date', '-pk')[:100]
    else:
        records = Flight.objects.filter(user=user).order_by('date', 'pk')
    if include_training and not sections.intersection(('flights', 'simulators')):
        records = records.none()
    if include_training and layout == 'standard':
        from flights.cumulative_hours import with_cumulative_category_hours
        records = with_cumulative_category_hours(records)
    records = list(records.select_related('aircraft_type', 'registration').prefetch_related('approach_set', 'holding_set'))
    if include_training:
        records.sort(key=lambda flight: (flight.date, flight.pk))
    return records


def signed_lessons(user, flights):
    records = received(user, Endorsement.objects.all()).filter(
        kind='LES', flight_id__in=[flight.pk for flight in flights],
        invalidation__isnull=True, replacement__isnull=True,
    ).select_related('flight', 'invalidation', 'replacement').order_by('completed_date', 'pk')
    return {record.flight_id: record for record in records}


def standalone_endorsements(user):
    return received(user, Endorsement.objects.all()).exclude(kind__in=['LES', 'GND']).select_related(
        'invalidation', 'replacement').order_by('completed_date', 'pk')


def ground_training_records(user):
    """Print current signed training received; omit superseded versions from totals."""
    return received(user, Endorsement.objects.filter(kind='GND',
        invalidation__isnull=True, replacement__isnull=True)).select_related(
            'invalidation', 'replacement').order_by('completed_date', 'pk')


def prepare_export(user, *, sample=False, include_training=False, sections=None, layout='standard', markers=None):
    chosen = frozenset(validate_sections(sections)) if sections is not None else frozenset(DEFAULT_SECTIONS)
    if layout not in ('standard', 'traditional'):
        raise ValueError('Choose a valid logbook format.')
    include_training = include_training or sections is not None or layout == 'traditional' or bool(markers)
    selected = select_flights(user, sample=sample, include_training=include_training, sections=chosen, layout=layout)
    lessons, simulators, ground, endorsements, balances = {}, (), (), (), ()
    if include_training:
        from .training_rows import partition_sessions
        if 'lessons' in chosen:
            lessons = {pk: training_data(record) for pk, record in signed_lessons(user, selected).items()}
        selected, simulators = partition_sessions(selected)
        if 'flights' not in chosen:
            selected = []
        if 'ground' in chosen:
            ground = tuple(training_data(record) for record in ground_training_records(user))
        if 'endorsements' in chosen:
            endorsements = tuple(training_data(record) for record in standalone_endorsements(user))
    if layout == 'traditional':
        balances = []
        for record in Imported.objects.filter(user=user).select_related('aircraft_type'):
            snapshot = scalar_data(record)
            snapshot.aircraft_type = aircraft_data(record.aircraft_type)
            balances.append(snapshot)
    visible_markers, marker_warnings = (), []
    if markers:
        from .markers import resolve_markers
        plan = resolve_markers(user, markers)
        included_ids = {row.pk for row in selected}
        visible_markers = tuple(item for item in plan.entries if item['included'] and item['flight_id'] in included_ids)
        marker_warnings = list(plan.warnings)
        if any(item['included'] and item['flight_id'] not in included_ids for item in plan.entries):
            marker_warnings.append('Some markers are outside the flights included in this export and have been omitted.')
    return ExportData(
        user=SimpleNamespace(pk=user.pk, first_name=user.first_name, last_name=user.last_name),
        as_of=datetime.date.today(), sections=chosen, include_training=include_training, sample=sample, layout=layout,
        totals=tuple(scalar_data(row) for row in AllTotal.objects.filter(user=user)),
        aircraft_totals=tuple(scalar_data(row) for row in AircraftTotal.objects.filter(user=user)),
        power=tuple(scalar_data(row) for row in Power.objects.filter(user=user)),
        rules=tuple(scalar_data(row) for row in Regs.objects.filter(user=user)),
        weights=tuple(scalar_data(row) for row in Weight.objects.filter(user=user)),
        attributes=tuple(scalar_data(row) for row in AircraftAttributeTotal.objects.filter(user=user)),
        flights=tuple(flight_data(row) for row in selected), simulators=tuple(flight_data(row) for row in simulators),
        lessons=lessons, opening_balances=tuple(balances), ground=ground, endorsements=endorsements,
        signature_bytes=signature_data(user), markers=visible_markers, marker_warnings=tuple(marker_warnings))
