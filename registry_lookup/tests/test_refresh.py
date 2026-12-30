import csv
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from django.contrib import admin
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from registry_lookup.management.commands.install_registry_cron import update_crontab
from registry_lookup.models import AircraftRegistryEntry
from registry_lookup.services import (RegistryError, faa_rows, mirror_rows, n_number,
    record_checked, last_checked, refresh_registry, replace_registry, scheduled_due,
    download_faa, report_registry_warning)

NOW = datetime(2026, 11, 29, 7, 30, tzinfo=timezone.utc)


def entry(registration='N12345', status='current', model='172S'):
    return dict(registration=registration, manufacturer='CESSNA', model=model, model_code='1234567',
        serial_number='123', status=status, status_code='V', certificate_issued_on=None, deregistered_on=None)


def archive_bytes(bad=False):
    output = io.BytesIO()
    with ZipFile(output, 'w') as archive:
        for name, rows in {
            'ACFTREF.txt': [['CODE', 'MFR', 'MODEL'], ['1234567', 'CESSNA', '172S']],
            'MASTER.txt': [['N-NUMBER', 'SERIAL NUMBER', 'MFR MDL CODE', 'CERT ISSUE DATE', 'NAME'],
                           ['12345', '123', '1234567', '20261120', 'not retained']],
            'DEREG.txt': [['N-NUMBER', 'SERIAL-NUMBER', 'MFR-MDL-CODE', 'CANCEL-DATE', 'NAME'],
                          ['67890', '456', '1234567', '20200101', 'also not retained']],
        }.items():
            text = io.StringIO()
            csv.writer(text).writerows(rows if not bad or name != 'DEREG.txt' else [['Wrong']])
            archive.writestr(name, text.getvalue())
    return output.getvalue()


class SchedulingTests(SimpleTestCase):
    def test_faa_download_uses_an_isolated_chrome_session_and_streams_the_archive(self):
        session = MagicMock()
        response = session.get.return_value
        response.status_code = 200
        response.headers = {'Last-Modified': 'Sun, 29 Nov 2026 05:57:15 GMT'}
        response.iter_content.return_value = [b'archive', b'-bytes']
        with TemporaryDirectory() as directory, \
                patch('registry_lookup.services.browser_requests.Session') as factory, \
                patch('registry_lookup.services.clock.sleep') as sleep:
            factory.return_value.__enter__.return_value = session
            path = Path(directory) / 'faa.zip'
            digest, modified = download_faa(path)
            factory.assert_called_once_with(impersonate='chrome')
            self.assertEqual(session.get.call_args_list[0].args, ('https://faa.gov',))
            self.assertEqual(session.get.call_args_list[1].kwargs['headers'], {'Referer': 'https://faa.gov'})
            self.assertTrue(session.get.call_args_list[1].kwargs['stream'])
            sleep.assert_called_once_with(2)
            self.assertEqual(path.read_bytes(), b'archive-bytes')
            self.assertEqual(digest, hashlib.sha256(b'archive-bytes').hexdigest())
            self.assertEqual(modified.year, 2026)

    def test_sentry_warning_is_sanitized_and_monitoring_failure_is_nonfatal(self):
        with patch('registry_lookup.services.sentry_sdk.capture_message') as capture, \
                patch('registry_lookup.services.sentry_sdk.flush') as flush:
            report_registry_warning(RegistryError('private cookie value'))
            capture.assert_called_once_with('Both aircraft registry sources failed. Previous snapshot retained.', level='warning')
            flush.assert_called_once_with(timeout=10)
        with patch('registry_lookup.services.sentry_sdk.capture_message', side_effect=RuntimeError('monitor unavailable')):
            report_registry_warning(RegistryError('HTTP 403'))

    def test_central_schedule_in_winter_summer_and_repeated_dst_hour(self):
        self.assertTrue(scheduled_due(NOW))
        self.assertFalse(scheduled_due(NOW - timedelta(minutes=1)))
        self.assertFalse(scheduled_due(NOW + timedelta(hours=4, minutes=1)))
        self.assertTrue(scheduled_due(datetime(2026, 7, 1, 6, 30, tzinfo=timezone.utc)))
        first = datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc)
        second = first + timedelta(hours=1)
        self.assertTrue(scheduled_due(first))
        self.assertFalse(scheduled_due(second, first))

    def test_cron_update_is_idempotent_and_preserves_unrelated_jobs(self):
        previous = 'MAILTO=test@example.invalid\n0 8 * * * backup\n'
        updated = update_crontab(previous, '*/30 * * * * registry --scheduled')
        self.assertIn(previous, updated)
        self.assertEqual(update_crontab(updated, '*/30 * * * * registry --scheduled'), updated)
        with self.assertRaises(CommandError):
            update_crontab('# BEGIN D2L AIRCRAFT REGISTRY\n', 'new')

    def test_only_real_us_n_numbers_are_eligible(self):
        for value in ('N1', 'N12345', 'N12AB', '1234Z'):
            self.assertTrue(n_number(value), value)
        for value in ('N0123', 'NI23', 'N123456', 'N1A2', 'SUBOUT', 'G-ABCD'):
            self.assertEqual(n_number(value), '', value)

    def test_faa_files_join_models_and_normalize_dereg_headers_without_owner_data(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'faa.zip'
            path.write_bytes(archive_bytes())
            rows = list(faa_rows(path))
            self.assertEqual([row['registration'] for row in rows], ['N12345', 'N67890'])
            self.assertEqual(rows[0]['model'], '172S')
            self.assertEqual(str(rows[1]['deregistered_on']), '2020-01-01')
            self.assertNotIn('NAME', rows[0])
            path.write_bytes(archive_bytes(bad=True))
            with self.assertRaises(RegistryError):
                list(faa_rows(path))


@override_settings(FAA_REGISTRY_MINIMUM_RECORDS={'current': 1, 'deregistered': 1})
class RegistryRefreshTests(TestCase):
    def setUp(self):
        self.previous = AircraftRegistryEntry.objects.create(**entry('N11111'), source='faa',
            source_updated_at=NOW - timedelta(days=1), downloaded_at=NOW - timedelta(days=1), snapshot_digest='a' * 64)

    def test_complete_snapshot_is_replaced_and_registered_in_admin(self):
        counts = replace_registry([entry(), entry('N67890', 'deregistered')], 'faa', NOW, 'b' * 64, NOW)
        self.assertEqual(counts, {'current': 1, 'deregistered': 1})
        self.assertFalse(AircraftRegistryEntry.objects.filter(pk=self.previous.pk).exists())
        self.assertEqual(AircraftRegistryEntry.objects.count(), 2)
        self.assertTrue(admin.site.is_registered(AircraftRegistryEntry))
        registered = admin.site._registry[AircraftRegistryEntry]
        self.assertFalse(registered.has_add_permission(None))
        self.assertFalse(registered.has_delete_permission(None))

    def test_error_after_inserts_and_incomplete_snapshots_roll_back(self):
        def broken():
            for _ in range(1001):
                yield entry()
            raise RegistryError('Unreadable final row')
        for rows in (broken(), [entry()]):
            with self.subTest(rows=type(rows)), self.assertRaises(RegistryError):
                replace_registry(rows, 'faa', NOW, 'b' * 64, NOW)
            self.assertEqual(list(AircraftRegistryEntry.objects.values_list('pk', flat=True)), [self.previous.pk])

    def test_stale_future_and_older_snapshots_cannot_replace_data(self):
        for modified in (NOW - timedelta(days=15), NOW + timedelta(days=1), NOW - timedelta(days=2)):
            with self.subTest(modified=modified), self.assertRaises(RegistryError):
                replace_registry([entry(), entry('N67890', 'deregistered')], 'faa', modified, 'b' * 64, NOW)
        self.assertTrue(AircraftRegistryEntry.objects.filter(pk=self.previous.pk).exists())

    @override_settings(REGISTRY_LOOKUP_PRIMARY='faa')
    def test_faa_failure_uses_mirror_without_sentry_alert(self):
        with patch('registry_lookup.services.download_faa', side_effect=RegistryError('HTTP 403')) as download, \
                patch('registry_lookup.catalog.prepare_catalog', return_value=None), \
                patch('registry_lookup.services.sentry_sdk.capture_message') as capture, \
                patch('registry_lookup.services.mirror_rows', return_value=([entry(), entry('N67890', 'deregistered')], NOW, 'b' * 64)):
            counts = refresh_registry(now=NOW)
        capture.assert_not_called()
        self.assertEqual(counts['current'], 1)
        self.assertTrue(all(value == 'openairdocs' for value in AircraftRegistryEntry.objects.values_list('source', flat=True)))
        self.assertEqual(download.call_count, 1)

    def test_total_failure_reports_warning_and_preserves_existing_snapshot(self):
        for primary in ('openairdocs', 'faa'):
            with self.subTest(primary=primary), override_settings(REGISTRY_LOOKUP_PRIMARY=primary), \
                    patch('registry_lookup.catalog.prepare_catalog', return_value=None), \
                    patch('registry_lookup.services.mirror_rows', side_effect=RegistryError('mirror unavailable')) as mirror, \
                    patch('registry_lookup.services.download_faa', side_effect=RegistryError('FAA unavailable')) as faa, \
                    patch('registry_lookup.services.sentry_sdk.capture_message') as capture, \
                    patch('registry_lookup.services.sentry_sdk.flush'), \
                    self.assertLogs('django.operations.registry', level='WARNING') as logs:
                with self.assertRaises(CommandError):
                    call_command('refresh_aircraft_registry', stdout=io.StringIO())
                mirror.assert_called_once()
                faa.assert_called_once()
                capture.assert_called_once_with('Both aircraft registry sources failed. Previous snapshot retained.', level='warning')
                self.assertFalse(any(record.levelname == 'ERROR' for record in logs.records))
                self.assertEqual(list(AircraftRegistryEntry.objects.values_list('pk', flat=True)), [self.previous.pk])

    @override_settings(REGISTRY_LOOKUP_PRIMARY='openairdocs')
    def test_stale_mirror_and_unchanged_faa_only_log_locally(self):
        def fetch(url, path, maximum):
            published = NOW - timedelta(days=14, seconds=1)
            path.write_text(json.dumps({'release': '2026-11-15', 'sources': [
                {'source': 'faa_registry', 'published_at': published.isoformat()}]}))

        with patch('registry_lookup.catalog.prepare_catalog', return_value=None), \
                patch('registry_lookup.services.download', side_effect=fetch), \
                patch('registry_lookup.services.download_faa', return_value=('a' * 64, self.previous.source_updated_at)), \
                patch('registry_lookup.services.sentry_sdk.capture_message') as capture, \
                self.assertLogs('django.operations.registry', level='WARNING') as logs:
            result = refresh_registry(now=NOW)
        self.assertTrue(result['unchanged'])
        self.assertIn('Mirror FAA snapshot is stale', logs.output[0])
        capture.assert_not_called()

    @override_settings(REGISTRY_LOOKUP_PRIMARY='openairdocs')
    def test_mirror_is_primary_and_faa_is_only_called_if_it_fails(self):
        with patch('registry_lookup.catalog.prepare_catalog', return_value=None), \
                patch('registry_lookup.services.mirror_rows', side_effect=RegistryError('mirror unavailable')), \
                patch('registry_lookup.services.download_faa', return_value=('b' * 64, NOW)) as faa, \
                patch('registry_lookup.services.faa_rows', return_value=[entry(), entry('N67890', 'deregistered')]), \
                patch('registry_lookup.services.sentry_sdk.capture_message') as capture:
            result = refresh_registry(now=NOW)
        self.assertEqual(result['current'], 1)
        faa.assert_called_once()
        capture.assert_not_called()
        self.assertEqual(set(AircraftRegistryEntry.objects.values_list('source',flat=True)), {'faa'})

    def test_older_but_valid_mirror_never_overwrites_newer_cache_or_downloads_tables(self):
        manifest = {'release': '2026-11-27',
            'sources': [{'source': 'faa_registry', 'published_at': (NOW - timedelta(days=2)).isoformat()}],
            'tables': {name: {'license': 'CC0-1.0', 'file': name + '.parquet', 'sha256': 'b' * 64}
                for name in ('faa_aircraft_model', 'faa_aircraft_registration', 'faa_aircraft_deregistration')}}
        def fetch(url, path, maximum):
            path.write_text(json.dumps(manifest))
        with TemporaryDirectory() as directory, patch('registry_lookup.services.download', side_effect=fetch) as download:
            rows, _, _ = mirror_rows(Path(directory), NOW)
        self.assertIsNone(rows)
        download.assert_called_once()
        self.assertTrue(AircraftRegistryEntry.objects.filter(pk=self.previous.pk).exists())

    def test_last_check_file_is_linked_to_the_actual_snapshot(self):
        with TemporaryDirectory() as directory, override_settings(AIRCRAFT_REGISTRY_STATE_DIR=directory):
            record_checked(NOW)
            self.assertEqual(last_checked(self.previous), NOW)
            self.previous.snapshot_digest = 'b' * 64
            self.assertEqual(last_checked(self.previous), self.previous.downloaded_at)

    def test_scheduled_command_does_not_repeat_a_successful_check(self):
        with TemporaryDirectory() as directory, override_settings(AIRCRAFT_REGISTRY_STATE_DIR=directory), \
                patch('registry_lookup.management.commands.refresh_aircraft_registry.timezone.now', return_value=NOW), \
                patch('registry_lookup.management.commands.refresh_aircraft_registry.refresh_registry', return_value={'unchanged': True}) as refresh:
            call_command('refresh_aircraft_registry', scheduled=True, stdout=io.StringIO())
            call_command('refresh_aircraft_registry', scheduled=True, stdout=io.StringIO())
            self.assertEqual(refresh.call_count, 1)

    def test_mirror_manifest_checksum_license_and_counts_are_enforced(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        with TemporaryDirectory() as directory:
            root = Path(directory)
            data = {
                'faa_aircraft_model': [{'code': '1234567', 'manufacturer': 'CESSNA', 'model': '172S'}],
                'faa_aircraft_registration': [{'n_number': 'N12345', 'serial_number': '123', 'aircraft_model_code': '1234567',
                    'status_code': 'V', 'certificate_issue_date': None, 'kit_manufacturer': None, 'kit_model': None}],
                'faa_aircraft_deregistration': [{'n_number': 'N67890', 'serial_number': '456', 'aircraft_model_code': '1234567',
                    'status_code': 'V', 'certificate_issue_date': None, 'cancel_date': None, 'kit_manufacturer': None, 'kit_model': None}],
            }
            manifest = {'release': '2026-11-29', 'sources': [{'source': 'faa_registry', 'published_at': NOW.isoformat()}], 'tables': {}}
            for name, rows in data.items():
                path = root / (name + '.parquet')
                pq.write_table(pa.Table.from_pylist(rows), path)
                manifest['tables'][name] = {'file': path.name, 'bytes': path.stat().st_size,
                    'rows': len(rows), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'license': 'CC0-1.0'}
            def copy_download(url, destination, *args):
                if url.endswith('manifest.json'):
                    destination.write_text(json.dumps(manifest))
                else:
                    shutil.copyfile(root / url.rsplit('/', 1)[-1], destination)
                return hashlib.sha256(destination.read_bytes()).hexdigest(), NOW
            for corruption in (None, 'license', 'sha256', 'rows'):
                original = manifest['tables']['faa_aircraft_model'].copy()
                if corruption:
                    manifest['tables']['faa_aircraft_model'][corruption] = {'license': 'proprietary', 'sha256': '0' * 64, 'rows': 999}[corruption]
                with TemporaryDirectory() as work, patch('registry_lookup.services.download', side_effect=copy_download):
                    if corruption:
                        with self.assertRaises(RegistryError):
                            mirror_rows(Path(work), NOW)
                    else:
                        rows, modified, digest = mirror_rows(Path(work), NOW)
                        self.assertEqual(len(list(rows)), 2)
                        self.assertEqual(modified, NOW)
                        self.assertEqual(len(digest), 64)
                manifest['tables']['faa_aircraft_model'] = original
