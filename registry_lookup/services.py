"""Bounded FAA reference refresh, with a licensed, versioned mirror fallback."""
from contextlib import contextmanager
import csv
from datetime import datetime, time, timedelta, timezone as utc
from email.utils import parsedate_to_datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import time as clock
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

import requests
from curl_cffi import requests as browser_requests
from curl_cffi.requests.exceptions import RequestException as BrowserRequestException
import sentry_sdk
from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from .models import AircraftRegistryEntry

FAA_URL = 'https://registry.faa.gov/database/ReleasableAircraft.zip'
FAA_LANDING_URL = 'https://faa.gov'
MIRROR_URL = 'https://openairdocs.org/data/'
CENTRAL = ZoneInfo('America/Chicago')
LOCK = 18441130
MAX_DOWNLOAD = 180 * 1024 * 1024


class RegistryError(ValueError):
    pass


def report_registry_warning(stage, error):
    """Report a stable warning without session cookies or response bodies."""
    try:
        with sentry_sdk.new_scope() as scope:
            scope.set_tag('registry.stage', stage)
            scope.set_tag('registry.error_type', type(error).__name__)
            sentry_sdk.capture_message(
                {'faa': 'FAA registry download failed; checking OpenAirDocs fallback.',
                 'openairdocs': 'OpenAirDocs registry download failed; checking FAA fallback.'}.get(stage,
                     'Aircraft registry refresh failed; previous snapshot retained.'),
                level='warning')
        # This runs in a short-lived management command, not a web request.
        sentry_sdk.flush(timeout=10)
    except Exception:
        import logging
        logging.getLogger('django.operations.registry').warning('Registry Sentry warning could not be submitted.')


def state_path():
    return Path(getattr(settings, 'AIRCRAFT_REGISTRY_STATE_DIR', Path(settings.BASE_DIR) / '.local-state' / 'aircraft-registry')) / 'last-check.json'


def last_checked(latest):
    if latest is None:
        return None
    try:
        value = json.loads(state_path().read_text())
        if value['snapshot_digest'] == latest.snapshot_digest:
            return max(latest.downloaded_at, datetime.fromisoformat(value['checked_at']))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return latest.downloaded_at


def record_checked(now, catalog_checked=False):
    latest = AircraftRegistryEntry.objects.order_by('-downloaded_at').first()
    if latest is None:
        return
    path = state_path()
    try:
        previous = json.loads(path.read_text())
    except (OSError, ValueError):
        previous = {}
    if not isinstance(previous, dict):
        previous = {}
    from .models import AircraftTypeDesignator
    catalog = AircraftTypeDesignator.objects.first()
    state = {'checked_at': now.isoformat(), 'snapshot_digest': latest.snapshot_digest}
    if catalog:
        state['catalog_digest'] = catalog.snapshot_digest
        checked_at = catalog.downloaded_at.isoformat()
        if previous.get('catalog_digest') == catalog.snapshot_digest:
            checked_at = previous.get('catalog_checked_at', checked_at)
        state['catalog_checked_at'] = now.isoformat() if catalog_checked else checked_at
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix('.tmp')
    with temporary.open('w') as output:
        os.chmod(temporary, 0o600)
        json.dump(state, output)
    os.replace(temporary, path)


def n_number(value):
    value = str(value or '').strip().upper()
    if not value.startswith('N'):
        value = 'N' + value
    return value if re.fullmatch(r'N[1-9](?:\d{0,4}|\d{0,3}[A-HJ-NP-Z]|\d{0,2}[A-HJ-NP-Z]{2})', value) else ''


def scheduled_due(now, latest=None):
    local = now.astimezone(CENTRAL)
    # Cron runs every half hour in UTC. The guard schedules 01:30 Central with
    # retries through 05:30, including DST, without requiring Cronie's CRON_TZ.
    return (time(1, 30) <= local.time().replace(tzinfo=None) <= time(5, 30)
            and (latest is None or latest.astimezone(CENTRAL).date() < local.date()))


@contextmanager
def refresh_lock():
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_lock(%s)', [LOCK])
        acquired = cursor.fetchone()[0]
    try:
        yield acquired
    finally:
        if acquired:
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_unlock(%s)', [LOCK])


def download(url, destination, maximum=MAX_DOWNLOAD):
    with requests.get(url, stream=True, timeout=(15, 60), allow_redirects=False,
                      headers={'User-Agent': 'Direct2Logbook/1.0 (aircraft registry refresh; https://direct2logbook.com)',
                               'Accept': 'application/zip,application/octet-stream,*/*;q=0.8',
                               'Accept-Language': 'en-US,en;q=0.5', 'Referer': 'https://www.faa.gov/',
                               'Accept-Encoding': 'identity'}) as response:
        if response.status_code != 200:
            raise RegistryError(f'Registry download returned HTTP {response.status_code}.')
        return save_response(response, destination, maximum)


def save_response(response, destination, maximum=MAX_DOWNLOAD):
    digest, size = hashlib.sha256(), 0
    with Path(destination).open('wb') as output:
        for chunk in response.iter_content(128 * 1024):
            size += len(chunk)
            if size > maximum:
                raise RegistryError('Registry download exceeded the size limit.')
            output.write(chunk)
            digest.update(chunk)
    modified = response.headers.get('Last-Modified')
    try:
        modified = parsedate_to_datetime(modified) if modified else None
    except (ValueError, TypeError, OverflowError) as error:
        raise RegistryError('Registry supplied an invalid snapshot timestamp.') from error
    return digest.hexdigest(), modified


def download_faa(destination, url=FAA_URL, maximum=MAX_DOWNLOAD):
    """Use an isolated Chrome-compatible session; never persist its cookies."""
    with browser_requests.Session(impersonate='chrome') as session:
        landing = session.get(FAA_LANDING_URL, timeout=30)
        try:
            landing.raise_for_status()
        finally:
            landing.close()
        clock.sleep(2)
        response = session.get(url, headers={'Referer': FAA_LANDING_URL},
                               stream=True, timeout=120, allow_redirects=False)
        try:
            if response.status_code != 200:
                raise RegistryError(f'FAA download returned HTTP {response.status_code}.')
            return save_response(response, destination, maximum)
        finally:
            response.close()


def parse_date(value):
    value = str(value or '').strip()
    if not value or value == '00000000':
        return None
    for fmt in ('%Y%m%d', '%Y-%m-%d', '%Y/%m/%d'):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise RegistryError('Registry contains an invalid date.')


def clean_entry(row, models, status):
    registration = n_number(row.get('N-NUMBER'))
    if not registration:
        raise RegistryError('Registry contains an invalid N-number.')
    code = str(row.get('MFR MDL CODE') or '').strip()
    manufacturer, model = models.get(code, ('', ''))
    kit = str(row.get('KIT MFR') or '').strip(), str(row.get('KIT MODEL') or '').strip()
    if not model and kit[1]:
        manufacturer, model = kit
    values = dict(registration=registration, manufacturer=manufacturer, model=model,
        model_code=code, serial_number=str(row.get('SERIAL NUMBER') or '').strip(), status=status,
        status_code=str(row.get('STATUS CODE') or '').strip(),
        certificate_issued_on=parse_date(row.get('CERT ISSUE DATE')),
        deregistered_on=parse_date(row.get('CANCEL DATE')) if status == 'deregistered' else None)
    for name in ('manufacturer', 'model', 'model_code', 'serial_number', 'status_code'):
        if len(values[name]) > AircraftRegistryEntry._meta.get_field(name).max_length:
            raise RegistryError(f'Registry {name} exceeds the supported length.')
    return values


def zip_rows(archive, name, required):
    if name not in archive.namelist():
        raise RegistryError(f'FAA archive is missing {name}.')
    with archive.open(name) as raw, io.TextIOWrapper(raw, encoding='utf-8-sig', newline='') as text:
        reader = csv.DictReader(text)
        headers = [str(name or '').strip().upper() for name in reader.fieldnames or []]
        headers = [name if name == 'N-NUMBER' else name.replace('-', ' ') for name in headers]
        if not required <= set(headers):
            raise RegistryError(f'FAA {name} has unexpected columns.')
        reader.fieldnames = headers
        for row in reader:
            if None in row and any(str(value).strip() for value in row[None]):
                raise RegistryError(f'FAA {name} has inconsistent columns.')
            if any(str(value or '').strip() for value in row.values()):
                yield row


def faa_rows(path):
    with ZipFile(path) as archive:
        if (len(archive.infolist()) > 100 or sum(item.file_size for item in archive.infolist()) > 2 * 1024**3
                or any(item.flag_bits & 1 for item in archive.infolist())):
            raise RegistryError('FAA archive is oversized or encrypted.')
        models = {}
        for row in zip_rows(archive, 'ACFTREF.txt', {'CODE', 'MFR', 'MODEL'}):
            code = row['CODE'].strip()
            value = row['MFR'].strip(), row['MODEL'].strip()
            if code in models and models[code] != value:
                raise RegistryError('FAA archive contains conflicting model reference codes.')
            models[code] = value
            if len(models) > 300_000:
                raise RegistryError('FAA model reference exceeded its size limit.')
        for name, status in [('MASTER.txt', 'current'), ('DEREG.txt', 'deregistered')]:
            for row in zip_rows(archive, name, {'N-NUMBER', 'MFR MDL CODE', 'SERIAL NUMBER'}):
                yield clean_entry(row, models, status)


def mirror_rows(directory, now):
    import pyarrow.parquet as pq
    manifest_path = directory / 'manifest.json'
    download(MIRROR_URL + 'latest/manifest.json', manifest_path, 2 * 1024**2)
    manifest = json.loads(manifest_path.read_text())
    release = manifest['release']
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', release):
        raise RegistryError('Mirror release identifier is invalid.')
    sources = [item for item in manifest['sources'] if item['source'] == 'faa_registry']
    if not sources:
        raise RegistryError('Mirror does not identify its FAA snapshot.')
    modified = min(datetime.fromisoformat(item['published_at'].replace('Z', '+00:00')) for item in sources)
    # Compare the source date, not merely the date we downloaded the file.
    if modified.tzinfo is None or modified > now + timedelta(hours=1) or modified < now - timedelta(days=14):
        raise RegistryError('Mirror FAA snapshot is stale or has an invalid date.')
    names = ('faa_aircraft_model', 'faa_aircraft_registration', 'faa_aircraft_deregistration')
    for name in names:
        item = manifest['tables'][name]
        if item['license'] != 'CC0-1.0' or item['file'] != name + '.parquet' or not re.fullmatch(r'[a-f0-9]{64}', item['sha256']):
            raise RegistryError('Mirror table license, filename or checksum changed.')
    snapshot_digest = hashlib.sha256(''.join(manifest['tables'][name]['sha256'] for name in names).encode()).hexdigest()
    previous = AircraftRegistryEntry.objects.order_by('-downloaded_at').first()
    if previous and (modified < previous.source_updated_at or
                     previous.snapshot_digest == snapshot_digest and previous.source_updated_at == modified):
        return None, modified, snapshot_digest
    paths, hashes = {}, []
    columns = {
        'faa_aircraft_model': ['code', 'manufacturer', 'model'],
        'faa_aircraft_registration': ['n_number', 'serial_number', 'aircraft_model_code', 'status_code',
            'certificate_issue_date', 'kit_manufacturer', 'kit_model'],
        'faa_aircraft_deregistration': ['n_number', 'serial_number', 'aircraft_model_code', 'status_code',
            'certificate_issue_date', 'cancel_date', 'kit_manufacturer', 'kit_model'],
    }
    for name in columns:
        item = manifest['tables'][name]
        if item['license'] != 'CC0-1.0' or item['file'] != name + '.parquet':
            raise RegistryError('Mirror table license or filename changed; review before using it.')
        path = directory / item['file']
        digest, _ = download(MIRROR_URL + 'releases/' + release + '/' + item['file'], path, 80 * 1024**2)
        if digest != item['sha256'] or path.stat().st_size != item['bytes']:
            raise RegistryError('Mirror file does not match its release manifest.')
        parquet = pq.ParquetFile(path)
        if parquet.metadata.num_rows != item['rows'] or not set(columns[name]) <= set(parquet.schema_arrow.names):
            raise RegistryError('Mirror table schema or row count changed.')
        paths[name] = path
        hashes.append(digest)
    def rows(name):
        with pq.ParquetFile(paths[name]) as table:
            for batch in table.iter_batches(batch_size=1000, columns=columns[name], use_threads=False):
                yield from batch.to_pylist()
    models = {row['code']: (row['manufacturer'] or '', row['model'] or '') for row in rows('faa_aircraft_model')}
    def entries():
        for name, status in [('faa_aircraft_registration', 'current'), ('faa_aircraft_deregistration', 'deregistered')]:
            for row in rows(name):
                yield clean_entry({'N-NUMBER': row['n_number'], 'SERIAL NUMBER': row['serial_number'],
                    'MFR MDL CODE': row['aircraft_model_code'], 'STATUS CODE': row['status_code'],
                    'CERT ISSUE DATE': row['certificate_issue_date'], 'CANCEL DATE': row.get('cancel_date'),
                    'KIT MFR': row['kit_manufacturer'], 'KIT MODEL': row['kit_model']}, models, status)
    return entries(), modified, snapshot_digest


def replace_registry(entries, source, modified, digest, now):
    from .type_designators import load_index
    catalog = load_index()
    if modified.tzinfo is None or modified > now + timedelta(hours=1) or modified < now - timedelta(days=14):
        raise RegistryError('Registry snapshot date is missing, stale or in the future.')
    previous = AircraftRegistryEntry.objects.order_by('-source_updated_at').first()
    if previous and modified < previous.source_updated_at:
        raise RegistryError('Refusing to replace the registry with an older snapshot.')
    counts = {'current': 0, 'deregistered': 0}
    old_counts = {status: AircraftRegistryEntry.objects.filter(status=status).count() for status in counts}
    # PostgreSQL readers see the previous committed snapshot until this complete
    # delete/insert transaction commits; errors retain that snapshot unchanged.
    with transaction.atomic():
        AircraftRegistryEntry.objects.all().delete()
        batch = []
        for values in entries:
            counts[values['status']] += 1
            if sum(counts.values()) > 2_000_000:
                raise RegistryError('Registry exceeds the supported record count.')
            values = {**values, 'icao_designator': catalog.resolve(values['manufacturer'], values['model'])}
            batch.append(AircraftRegistryEntry(**values, source=source, source_updated_at=modified,
                downloaded_at=now, snapshot_digest=digest))
            if len(batch) == 1000:
                AircraftRegistryEntry.objects.bulk_create(batch, batch_size=1000)
                batch = []
        if batch:
            AircraftRegistryEntry.objects.bulk_create(batch, batch_size=1000)
        minimums = getattr(settings, 'FAA_REGISTRY_MINIMUM_RECORDS', {'current': 100_000, 'deregistered': 100_000})
        for status in counts:
            if counts[status] < max(minimums[status], old_counts[status] * .8):
                raise RegistryError('Registry is incomplete or unexpectedly smaller; previous snapshot retained.')
        if not AircraftRegistryEntry.objects.exclude(model='').exists():
            raise RegistryError('Registry contains no usable aircraft models.')
    return counts


def refresh_registry(path=None, now=None, type_file=None):
    from .catalog import catalog_due, prepare_catalog, replace_catalog
    now = now or timezone.now()
    with TemporaryDirectory(prefix='d2l-type-catalog-') as temporary:
        checked = type_file is not None or catalog_due(now)
        snapshot = prepare_catalog(Path(temporary), path=type_file) if checked else None
        # Commit the complete catalog and its enriched registrations together.
        # A failure in either source leaves the combined previous data intact.
        with transaction.atomic():
            replace_catalog(snapshot, now)
            result = refresh_registration_data(path, now)
            if result.get('unchanged'):
                from .type_designators import load_index
                index, changed = load_index(), []
                # Reconcile even unchanged source files: deployed naming-rule
                # improvements can produce new matches. Write only differences.
                for entry in AircraftRegistryEntry.objects.only('pk', 'manufacturer', 'model', 'icao_designator').iterator(chunk_size=1000):
                    code = index.resolve(entry.manufacturer, entry.model)
                    if code != entry.icao_designator:
                        entry.icao_designator = code
                        changed.append(entry)
                        if len(changed) == 1000:
                            AircraftRegistryEntry.objects.bulk_update(changed, ['icao_designator'], batch_size=1000)
                            changed = []
                if changed:
                    AircraftRegistryEntry.objects.bulk_update(changed, ['icao_designator'], batch_size=1000)
            return {**result, 'catalog_checked': checked}


def refresh_registration_data(path=None, now=None):
    now = now or timezone.now()
    with TemporaryDirectory(prefix='d2l-registry-') as temporary:
        directory = Path(temporary)
        if path:
            path = Path(path)
            if path.stat().st_size > MAX_DOWNLOAD:
                raise RegistryError('FAA archive exceeds the download limit.')
            with ZipFile(path) as archive:
                modified = datetime(*archive.getinfo('MASTER.txt').date_time, tzinfo=CENTRAL).astimezone(utc.utc)
            with path.open('rb') as raw:
                digest = hashlib.file_digest(raw, 'sha256').hexdigest()
            if AircraftRegistryEntry.objects.filter(snapshot_digest=digest).exists():
                return {'unchanged': True, 'current': 0, 'deregistered': 0}
            return replace_registry(faa_rows(path), 'faa', modified, digest, now)
        primary = getattr(settings, 'REGISTRY_LOOKUP_PRIMARY', 'openairdocs')
        if primary not in {'faa', 'openairdocs'}:
            raise RegistryError('Registry primary source must be faa or openairdocs.')
        sources = (primary, 'openairdocs' if primary == 'faa' else 'faa')
        for index, source in enumerate(sources):
            try:
                if source == 'openairdocs':
                    entries, modified, digest = mirror_rows(directory, now)
                    if entries is None:
                        return {'unchanged': True, 'current': 0, 'deregistered': 0}
                    return replace_registry(entries, 'openairdocs', modified, digest, now)
                archive_path = directory / 'faa.zip'
                digest, modified = download_faa(archive_path)
                if not modified:
                    raise RegistryError('FAA download did not supply a snapshot timestamp.')
                if AircraftRegistryEntry.objects.filter(snapshot_digest=digest, source_updated_at=modified).exists():
                    return {'unchanged': True, 'current': 0, 'deregistered': 0}
                return replace_registry(faa_rows(archive_path), 'faa', modified, digest, now)
            except (requests.RequestException, BrowserRequestException, ValueError, KeyError, TypeError, OSError, BadZipFile) as error:
                if index == len(sources) - 1:
                    raise
                import logging
                logging.getLogger('django.operations.registry').warning('%s registry unavailable (%s); checking fallback.', source, error)
                report_registry_warning(source, error)
