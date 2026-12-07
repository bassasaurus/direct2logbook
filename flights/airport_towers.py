"""FAA NASR and Transport Canada tower reference data, without operational claims."""
import csv
import io
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile

from django.utils import timezone

FAA_INDEX = 'https://www.faa.gov/air_traffic/flight_info/aeronav/aero_data/NASR_Subscription/'
CANADA_URL = 'https://ftp.cartes.canada.ca/pub/tc_tc/Airports_Aeroport/canadian_airports_w_air_navigation_services/Airports_Aeroports.csv'
TRUSTED_HOSTS = {'www.faa.gov', 'nfdc.faa.gov', 'aeronav.faa.gov', 'ftp.cartes.canada.ca'}
MAX_BYTES = 50 * 1024 * 1024
TOWER_FIELDS = ('has_control_tower', 'control_tower_source', 'control_tower_effective_date',
                'control_tower_source_modified_at', 'control_tower_checked_at')
FAA_TYPES = {'ATCT', 'ATCT-A/C', 'ATCT-RAPCON', 'ATCT-RATCF', 'ATCT-TRACON'}


@dataclass(frozen=True)
class TowerRecord:
    key: str
    icao: str
    faa: str
    latitude: float
    longitude: float
    tower: bool | None
    tolerance_km: float = 2


@dataclass(frozen=True)
class TowerSnapshot:
    source: str
    records: tuple
    effective_date: date | None = None
    modified_at: datetime | None = None
    url: str = ''


def trusted_url(url):
    parsed = urlparse(url)
    if (parsed.scheme != 'https' or parsed.hostname not in TRUSTED_HOSTS
            or parsed.username or parsed.password or parsed.port not in (None, 443)):
        raise ValueError('Refusing tower-data URL outside trusted HTTPS sources')
    return url


class TrustedRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        trusted_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, limit=MAX_BYTES):
    request = Request(trusted_url(url), headers={'User-Agent': 'Direct2Logbook-AirportSync/1.0'})
    with build_opener(TrustedRedirects()).open(request, timeout=45) as response:
        payload = response.read(limit + 1)
        modified = response.headers.get('Last-Modified')
    if len(payload) > limit:
        raise ValueError('Tower-data download exceeds its size limit')
    return payload, parsedate_to_datetime(modified) if modified else None


class Links(HTMLParser):
    def __init__(self, data):
        super().__init__()
        self.hrefs = []
        self.feed(data.decode('utf-8-sig'))

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            href = dict(attrs).get('href')
            if href:
                self.hrefs.append(href)


def download_faa(today=None):
    today = today or timezone.now().date()
    index, _ = download(FAA_INDEX, 2 * 1024 * 1024)
    cycles = []
    for href in Links(index).hrefs:
        resolved = urljoin(FAA_INDEX, href)
        match = re.search(r'/NASR_Subscription/(\d{4}-\d{2}-\d{2})/?$', urlparse(resolved).path, re.I)
        if match:
            effective = date.fromisoformat(match[1])
            if effective <= today:
                cycles.append((effective, trusted_url(resolved)))
    if not cycles:
        raise ValueError('FAA current effective cycle could not be identified')
    effective, page_url = max(cycles)
    if today - effective > timedelta(days=56):
        raise ValueError('FAA airport cycle is stale; no airport data applied')
    page, _ = download(page_url, 2 * 1024 * 1024)
    urls = {trusted_url(urljoin(page_url, href)) for href in Links(page).hrefs
            if urlparse(href).path.upper().endswith('_APT_CSV.ZIP')}
    if len(urls) != 1:
        raise ValueError('FAA airport CSV archive could not be identified uniquely')
    url = urls.pop()
    data, modified = download(url)
    snapshot = parse_faa(data, expected_date=effective, modified_at=modified, url=url)
    if len(snapshot.records) < 10000:
        raise ValueError('FAA airport snapshot is unexpectedly small; no data applied')
    return snapshot, data


def coordinates(latitude, longitude):
    latitude, longitude = float(latitude), float(longitude)
    if not (math.isfinite(latitude) and math.isfinite(longitude) and -90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError('Invalid tower-source coordinates')
    return latitude, longitude


def parse_faa(data, *, expected_date=None, modified_at=None, url=''):
    if len(data) > MAX_BYTES:
        raise ValueError('FAA file exceeds 50 MiB')
    if data.startswith(b'PK'):
        try:
            with ZipFile(io.BytesIO(data)) as archive:
                members = archive.infolist()
                tables = [item for item in members if item.filename.rsplit('/', 1)[-1] == 'APT_BASE.csv']
                if (len(members) > 100 or len(tables) != 1 or tables[0].file_size > MAX_BYTES
                        or any(item.flag_bits & 1 for item in members)):
                    raise ValueError('FAA archive has invalid, encrypted or oversized airport data')
                with archive.open(tables[0]) as source:
                    data = source.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise ValueError('FAA extracted data exceeds 50 MiB')
        except BadZipFile as error:
            raise ValueError('Unreadable FAA airport archive') from error
    try:
        reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline=''))
        required = {'EFF_DATE', 'SITE_NO', 'SITE_TYPE_CODE', 'ARPT_ID', 'ICAO_ID', 'LAT_DECIMAL',
                    'LONG_DECIMAL', 'TWR_TYPE_CODE', 'COUNTRY_CODE'}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError('FAA airport table is missing required columns')
        records, seen, dates = [], set(), set()
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError('Malformed FAA airport row')
            effective = datetime.strptime(row['EFF_DATE'], '%Y/%m/%d').date()
            dates.add(effective)
            key = row['SITE_NO'].strip() + '/' + row['SITE_TYPE_CODE'].strip()
            if key in seen or not row['SITE_NO'].strip():
                raise ValueError('Duplicate or missing FAA site number')
            seen.add(key)
            kind = row['TWR_TYPE_CODE'].strip().upper()
            if kind not in FAA_TYPES | {'NON-ATCT', ''}:
                raise ValueError('Unrecognized FAA tower type: ' + kind)
            latitude, longitude = coordinates(row['LAT_DECIMAL'], row['LONG_DECIMAL'])
            # Canada's own service classifications take precedence over partial FAA coverage.
            if row['COUNTRY_CODE'].strip() == 'CA':
                continue
            icao, faa = row['ICAO_ID'].strip().upper(), row['ARPT_ID'].strip().upper()
            if icao and not re.fullmatch(r'[A-Z]{4}', icao) or not re.fullmatch(r'[A-Z0-9]{1,4}', faa):
                raise ValueError('Invalid FAA airport identifier')
            records.append(TowerRecord(key, icao, faa, latitude, longitude,
                                       True if kind in FAA_TYPES else False if kind == 'NON-ATCT' else None))
        if len(dates) != 1 or not records:
            raise ValueError('FAA airport table is empty or contains mixed cycles')
        effective = dates.pop()
        if effective > timezone.now().date() or expected_date and effective != expected_date:
            raise ValueError('FAA airport effective date does not match the current cycle')
        return TowerSnapshot('FAA NASR', tuple(records), effective, modified_at, url)
    except (UnicodeError, csv.Error, KeyError) as error:
        raise ValueError('Unreadable FAA airport CSV') from error


def parse_canada(data, *, modified_at=None, url=CANADA_URL):
    if len(data) > 2 * 1024 * 1024:
        raise ValueError('Canadian airport data exceeds 2 MiB')
    try:
        text = data.decode('utf-8-sig')
    except UnicodeError:
        text = data.decode('cp1252')
    reader = csv.DictReader(io.StringIO(text, newline=''))
    required = {'TC_ID', 'ICAO_OACI', 'AIRPORT_T', 'TYPE_CODE', 'LATTITUDE', 'LONGITUDE'}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError('Canadian airport table is missing required columns')
    types = {'1': ('Control Tower', True), '2': ('Flight Service Station', False),
             '3': ('Control Tower / Flight Service Station', True)}
    records, seen, codes = [], set(), set()
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError('Malformed Canadian airport row')
        key, icao, kind = row['TC_ID'].strip(), row['ICAO_OACI'].strip().upper(), row['TYPE_CODE'].strip()
        if not key or key in seen or icao in codes or not re.fullmatch(r'C[A-Z]{3}', icao):
            raise ValueError('Duplicate or invalid Canadian airport identifier')
        if kind not in types or row['AIRPORT_T'].strip() != types[kind][0]:
            raise ValueError('Unrecognized Canadian air-navigation service type')
        latitude, longitude = coordinates(row['LATTITUDE'], row['LONGITUDE'])
        seen.add(key)
        codes.add(icao)
        records.append(TowerRecord(key, icao, '', latitude, longitude, types[kind][1], 5))
    if not records:
        raise ValueError('Canadian airport table is empty')
    # Last-Modified is file metadata, not an asserted aeronautical effective date.
    return TowerSnapshot('Transport Canada', tuple(records), modified_at=modified_at, url=url)


def download_canada():
    data, modified = download(CANADA_URL, 2 * 1024 * 1024)
    snapshot = parse_canada(data, modified_at=modified)
    if len(snapshot.records) < 50:
        raise ValueError('Canadian airport snapshot is unexpectedly small; no data applied')
    return snapshot, data


def refresh_towers(airports, snapshots, *, apply=False):
    from flights.airport_sync import distance_km
    from flights.models import MapData
    now = timezone.now()
    index = defaultdict(set)
    records = {}
    for snapshot in snapshots:
        for record in snapshot.records:
            key = (snapshot.source, record.key)
            records[key] = (snapshot, record)
            if record.icao:
                index[('icao', record.icao)].add(key)
            if record.faa:
                index[('faa', record.faa)].add(key)
    latest_faa = next((s.effective_date for s in snapshots if s.source == 'FAA NASR'), None)
    if latest_faa and any(a.control_tower_source == 'FAA NASR' and a.control_tower_effective_date
                          and a.control_tower_effective_date > latest_faa for a in airports):
        raise ValueError('Refusing to replace newer FAA tower data with an older cycle')
    matches, claims, ambiguous = {}, defaultdict(list), set()
    for airport in airports:
        candidates = set(index.get(('icao', airport.icao.strip().upper()), ()))
        # Never interpret IATA or untyped historical codes as FAA identifiers.
        if airport.country.strip().casefold() in {'united states', 'puerto rico', 'u.s. virgin islands', 'virgin islands',
                'guam', 'american samoa', 'northern mariana islands', 'united states minor outlying islands'}:
            for value in airport.identifiers.get('faa', []):
                candidates.update(index.get(('faa', value.strip().upper()), ()))
        close = set()
        if airport.airport_type in {'small_airport', 'medium_airport', 'large_airport', 'heliport', 'seaplane_base', 'balloonport'}:
            for key in candidates:
                snapshot, record = records[key]
                if ((airport.country.casefold() == 'canada') != (snapshot.source == 'Transport Canada')):
                    continue
                if distance_km(airport, {'latitude': record.latitude, 'longitude': record.longitude}) <= record.tolerance_km:
                    close.add(key)
        if len(close) > 1:
            ambiguous.add(id(airport))
        if len(close) == 1:
            key = close.pop()
            matches[id(airport)] = key
            claims[key].append(airport)
    warnings = [f'{snapshot.source}: source file last modified {snapshot.modified_at.date()}; no current aeronautical effective date is provided.'
                for snapshot in snapshots if snapshot.source == 'Transport Canada' and snapshot.modified_at
                and now - snapshot.modified_at > timedelta(days=365)]
    report = {'warnings': warnings, 'yes': 0, 'no': 0, 'unknown': 0, 'ambiguous': 0, 'changed': 0, 'changes': [],
              'sources': [{'name': s.source, 'url': s.url,
                           'effective_date': s.effective_date.isoformat() if s.effective_date else None,
                           'source_modified_at': s.modified_at.isoformat() if s.modified_at else None,
                           'records': len(s.records)} for s in snapshots]}
    for airport in airports:
        key = matches.get(id(airport))
        match = records[key] if key and len(claims[key]) == 1 else None
        if id(airport) in ambiguous or key and not match:
            report['ambiguous'] += 1
        snapshot, record = match if match else (None, None)
        tower = record.tower if record else None
        values = dict(has_control_tower=tower, control_tower_source=snapshot.source if snapshot else '',
                      control_tower_effective_date=snapshot.effective_date if snapshot else None,
                      control_tower_source_modified_at=snapshot.modified_at if snapshot else None,
                      control_tower_checked_at=now)
        semantic = {field: {'old': str(getattr(airport, field)), 'new': str(value)}
                    for field, value in values.items() if field != 'control_tower_checked_at' and getattr(airport, field) != value}
        if semantic:
            report['changed'] += 1
            report['changes'].append({'pk': airport.pk, 'icao': airport.icao, 'fields': semantic})
        report['yes' if tower is True else 'no' if tower is False else 'unknown'] += 1
        for field, value in values.items():
            setattr(airport, field, value)
    if apply:
        for start in range(0, len(airports), 250):
            MapData.objects.bulk_update(airports[start:start + 250], TOWER_FIELDS, batch_size=250)
    return report
