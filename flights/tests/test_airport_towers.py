import csv
import io
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from flights.airport_sync import sync_airports
from flights.airport_towers import (CANADA_URL, FAA_INDEX, TowerRecord, TowerSnapshot, download_faa,
                                    parse_canada, parse_faa, refresh_towers, trusted_url)
from flights.models import MapData
from flights.tests.test_airport_sync import airport_row, parsed, csv_bytes, HEADERS, COUNTRIES, REGIONS

FAA_HEADERS = ['EFF_DATE', 'SITE_NO', 'SITE_TYPE_CODE', 'ARPT_ID', 'ICAO_ID', 'LAT_DECIMAL',
               'LONG_DECIMAL', 'TWR_TYPE_CODE', 'COUNTRY_CODE']
CA_HEADERS = ['TC_ID', 'ICAO_OACI', 'AIRPORT_T', 'TYPE_CODE', 'LATTITUDE', 'LONGITUDE']
CYCLE = date(2026, 11, 26)


def faa_row(**changes):
    values = dict(zip(FAA_HEADERS, ['2026/11/26', '23337.22', 'A', 'LBX', 'KLBX', '29.1', '-95.46', 'NON-ATCT', 'US']))
    values.update(changes)
    return values


def canada_row(**changes):
    values = dict(zip(CA_HEADERS, ['191', 'CYYZ', 'Control Tower', '1', '43.683333', '-79.633333']))
    values.update(changes)
    return values


def snapshots():
    return (parse_faa(csv_bytes([faa_row()], FAA_HEADERS)),
            parse_canada(csv_bytes([canada_row()], CA_HEADERS)))


class TowerSourceTests(SimpleTestCase):
    def test_faa_decodes_explicit_tower_types_and_unknown(self):
        for code, expected in [('ATCT', True), ('ATCT-TRACON', True), ('ATCT-RAPCON', True),
                               ('ATCT-A/C', True), ('ATCT-RATCF', True), ('NON-ATCT', False), ('', None)]:
            with self.subTest(code=code):
                snapshot = parse_faa(csv_bytes([faa_row(TWR_TYPE_CODE=code)], FAA_HEADERS))
                self.assertIs(snapshot.records[0].tower, expected)
                self.assertEqual(snapshot.effective_date, CYCLE)

    def test_faa_archive_reads_only_one_bounded_airport_table(self):
        output = io.BytesIO()
        with ZipFile(output, 'w') as archive:
            archive.writestr('APT_BASE.csv', csv_bytes([faa_row()], FAA_HEADERS))
            archive.writestr('APT_RWY.csv', 'not needed')
        self.assertEqual(len(parse_faa(output.getvalue()).records), 1)
        output = io.BytesIO()
        with ZipFile(output, 'w') as archive:
            archive.writestr('one/APT_BASE.csv', csv_bytes([faa_row()], FAA_HEADERS))
            archive.writestr('two/APT_BASE.csv', csv_bytes([faa_row()], FAA_HEADERS))
        with self.assertRaises(ValueError):
            parse_faa(output.getvalue())

    def test_bad_schema_duplicates_types_coordinates_and_dates_fail_closed(self):
        inputs = [b'wrong,columns\n1,2', csv_bytes([faa_row(), faa_row()], FAA_HEADERS),
                  csv_bytes([faa_row(TWR_TYPE_CODE='NEW UNKNOWN TYPE')], FAA_HEADERS),
                  csv_bytes([faa_row(LAT_DECIMAL='nan')], FAA_HEADERS),
                  csv_bytes([faa_row(EFF_DATE='2099/01/01')], FAA_HEADERS),
                  csv_bytes([faa_row(), faa_row(SITE_NO='other', EFF_DATE='2026/10/29')], FAA_HEADERS)]
        for payload in inputs:
            with self.subTest(payload=payload[:50]), self.assertRaises(ValueError):
                parse_faa(payload)
        with self.assertRaises(ValueError):
            parse_faa(csv_bytes([faa_row()], FAA_HEADERS), expected_date=date(2026, 10, 29))

    def test_partial_faa_canadian_coverage_does_not_override_canadian_source(self):
        snapshot = parse_faa(csv_bytes([faa_row(), faa_row(SITE_NO='canada', ICAO_ID='CYYZ', ARPT_ID='YYZ', COUNTRY_CODE='CA')], FAA_HEADERS))
        self.assertEqual(len(snapshot.records), 1)

    def test_canadian_types_and_file_date_are_not_an_effective_cycle(self):
        modified = datetime(2024, 7, 26, tzinfo=dt_timezone.utc)
        for kind, name, tower in [('1', 'Control Tower', True), ('2', 'Flight Service Station', False),
                                  ('3', 'Control Tower / Flight Service Station', True)]:
            snapshot = parse_canada(csv_bytes([canada_row(TYPE_CODE=kind, AIRPORT_T=name)], CA_HEADERS), modified_at=modified)
            self.assertIs(snapshot.records[0].tower, tower)
            self.assertIsNone(snapshot.effective_date)
            self.assertEqual(snapshot.modified_at, modified)

    def test_canadian_windows_encoding_and_invalid_data(self):
        extra_headers = CA_HEADERS + ['AÉROPORT_T']
        text = csv_bytes([canada_row(**{'AÉROPORT_T': 'Tour de contrôle'})], extra_headers).decode('utf-8')
        self.assertTrue(parse_canada(text.encode('cp1252')).records[0].tower)
        for rows in [[canada_row(TYPE_CODE='9')], [canada_row(AIRPORT_T='Flight Service Station')],
                     [canada_row(), canada_row()], [canada_row(LONGITUDE='-999')]]:
            with self.assertRaises(ValueError):
                parse_canada(csv_bytes(rows, CA_HEADERS))

    def test_download_selects_current_cycle_instead_of_preview_and_checks_archive(self):
        index = b'<a href="2026-10-29/">old</a><a href="2026-11-26/">current</a><a href="2026-12-24/">preview</a>'
        page = b'<a href="https://nfdc.faa.gov/webContent/28DaySub/extra/26_Nov_2026_APT_CSV.zip">APT</a>'
        snapshot = TowerSnapshot('FAA NASR', (TowerRecord('1', 'KLBX', 'LBX', 29.1, -95.46, False),) * 10000, CYCLE)
        with patch('flights.airport_towers.download', side_effect=[(index, None), (page, None), (b'archive', None)]) as fetch, \
             patch('flights.airport_towers.parse_faa', return_value=snapshot) as parse:
            self.assertEqual(download_faa(today=date(2026, 12, 7))[0], snapshot)
            self.assertIn('2026-11-26', fetch.call_args_list[1].args[0])
            self.assertEqual(parse.call_args.kwargs['expected_date'], CYCLE)

    def test_download_rejects_stale_cycle_and_untrusted_redirect_targets(self):
        with patch('flights.airport_towers.download', return_value=(b'<a href="2020-01-02/">old</a>', None)):
            with self.assertRaisesMessage(ValueError, 'stale'):
                download_faa(today=date(2026, 12, 7))
        for url in ['http://nfdc.faa.gov/a.zip', 'https://example.com/a.zip', 'https://www.faa.gov.evil.test/x',
                    'https://user:pass@www.faa.gov/x', 'https://www.faa.gov:8443/x']:
            with self.assertRaises(ValueError):
                trusted_url(url)


class TowerRefreshTests(TestCase):
    def airport(self, **changes):
        values = dict(icao='KLBX', iata='LBX', name='Texas Gulf Coast', country='United States',
                      latitude=29.1, longitude=-95.46, airport_type='medium_airport', identifiers={'faa': ['LBX']})
        values.update(changes)
        return MapData.objects.create(**values)

    def test_defaults_are_unknown_and_admin_displays_nullable_status(self):
        airport = self.airport()
        self.assertIsNone(airport.has_control_tower)
        from django.contrib import admin
        registered = admin.site._registry[MapData]
        self.assertIn('has_control_tower', registered.list_display)
        self.assertIn('has_control_tower', registered.readonly_fields)

    def test_combined_preview_and_apply_preserve_ids_and_report_sources(self):
        airport = self.airport()
        canadian = self.airport(icao='CYYZ', iata='YYZ', country='Canada', latitude=43.68, longitude=-79.63, identifiers={})
        unknown = self.airport(icao='RPLL', iata='MNL', country='Philippines')
        records, skipped = parsed(airport_row())
        preview = sync_airports(records, skipped, tower_snapshots=snapshots())
        self.assertEqual((preview['control_towers']['yes'], preview['control_towers']['no'], preview['control_towers']['unknown']), (1, 1, 1))
        airport.refresh_from_db()
        self.assertIsNone(airport.has_control_tower)
        report = sync_airports(records, skipped, tower_snapshots=snapshots(), apply=True)
        airport.refresh_from_db(); canadian.refresh_from_db(); unknown.refresh_from_db()
        self.assertIs(airport.has_control_tower, False)
        self.assertEqual(airport.control_tower_source, 'FAA NASR')
        self.assertEqual(airport.control_tower_effective_date, CYCLE)
        self.assertIs(canadian.has_control_tower, True)
        self.assertEqual(canadian.control_tower_source, 'Transport Canada')
        self.assertIsNone(canadian.control_tower_effective_date)
        self.assertIsNone(unknown.has_control_tower)
        self.assertEqual(MapData.objects.count(), 3)
        self.assertEqual(len(report['control_towers']['sources']), 2)
        again = sync_airports(records, skipped, tower_snapshots=snapshots(), apply=True)
        self.assertEqual(again['control_towers']['changed'], 0)

    def test_canadian_fss_is_not_a_control_tower_and_mixed_service_has_tower(self):
        airport = self.airport(icao='CYYZ', country='Canada', latitude=43.68, longitude=-79.63, identifiers={})
        for kind, text, tower in [('2', 'Flight Service Station', False), ('3', 'Control Tower / Flight Service Station', True)]:
            snapshot = parse_canada(csv_bytes([canada_row(TYPE_CODE=kind, AIRPORT_T=text)], CA_HEADERS))
            refresh_towers([airport], [snapshot], apply=True)
            airport.refresh_from_db()
            self.assertIs(airport.has_control_tower, tower)

    def test_closed_far_away_iata_only_and_historical_aliases_remain_unknown(self):
        airports = [self.airport(airport_type='closed'), self.airport(icao='KOTH', longitude=30),
                    self.airport(icao='', identifiers={}), self.airport(icao='KNEW', iata='', identifiers={'legacy': ['LBX'], 'icao': ['KLBX']})]
        report = refresh_towers(airports, snapshots(), apply=True)
        self.assertEqual(report['unknown'], 4)
        self.assertFalse(MapData.objects.exclude(has_control_tower=None).exists())

    def test_unique_faa_alias_can_match_without_icao_but_ambiguities_do_not(self):
        airport = self.airport(icao='')
        refresh_towers([airport], snapshots(), apply=True)
        airport.refresh_from_db()
        self.assertIs(airport.has_control_tower, False)
        duplicate = self.airport(icao='')
        report = refresh_towers([airport, duplicate], snapshots(), apply=True)
        self.assertEqual(report['ambiguous'], 2)
        self.assertFalse(MapData.objects.exclude(has_control_tower=None).exists())

    def test_missing_source_match_clears_previous_status_to_unknown(self):
        airport = self.airport(icao='KXXX', identifiers={}, has_control_tower=True, control_tower_source='FAA NASR')
        refresh_towers([airport], snapshots(), apply=True)
        airport.refresh_from_db()
        self.assertIsNone(airport.has_control_tower)
        self.assertEqual(airport.control_tower_source, '')

    def test_new_airports_get_status_in_same_transaction(self):
        report = sync_airports(*parsed(airport_row()), tower_snapshots=snapshots(), apply=True)
        self.assertEqual(report['created'], 1)
        self.assertIs(MapData.objects.get().has_control_tower, False)

    def test_tower_failure_rolls_back_all_airport_reference_changes(self):
        airport = self.airport()
        with patch('flights.airport_towers.refresh_towers', side_effect=ValueError('tower failure')):
            with self.assertRaises(ValueError):
                sync_airports(*parsed(airport_row()), tower_snapshots=snapshots(), apply=True)
        airport.refresh_from_db()
        self.assertEqual(airport.name, 'Texas Gulf Coast')
        self.assertIsNone(airport.ourairports_id)

    def test_older_faa_cycle_cannot_overwrite_newer_status_or_reference_data(self):
        airport = self.airport(control_tower_source='FAA NASR', control_tower_effective_date=date(2026, 12, 24), has_control_tower=True)
        with self.assertRaisesMessage(ValueError, 'older cycle'):
            sync_airports(*parsed(airport_row()), tower_snapshots=snapshots(), apply=True)
        airport.refresh_from_db()
        self.assertTrue(airport.has_control_tower)
        self.assertEqual(airport.name, 'Texas Gulf Coast')

    def test_online_command_fetches_both_sources_before_any_write(self):
        airport = self.airport()
        payloads = {'airports': csv_bytes([airport_row()], HEADERS), 'countries': COUNTRIES, 'regions': REGIONS}
        with patch('flights.management.commands.sync_airports.download', side_effect=payloads.get), \
             patch('flights.management.commands.sync_airports.download_faa', return_value=(snapshots()[0], b'faa')), \
             patch('flights.management.commands.sync_airports.download_canada', side_effect=ValueError('Canada unavailable')):
            with self.assertRaisesMessage(CommandError, 'Canada unavailable'):
                call_command('sync_airports', apply=True, stdout=io.StringIO())
        airport.refresh_from_db()
        self.assertIsNone(airport.ourairports_id)

    def test_offline_combined_command_reports_hashes_and_status(self):
        import json
        with TemporaryDirectory() as directory:
            root = Path(directory)
            values = {'airports': csv_bytes([airport_row()], HEADERS), 'countries': COUNTRIES, 'regions': REGIONS,
                      'faa_airports': csv_bytes([faa_row()], FAA_HEADERS), 'canadian_airports': csv_bytes([canada_row()], CA_HEADERS)}
            args = {}
            for name, data in values.items():
                path = root / (name + '.csv'); path.write_bytes(data); args[name + '_file'] = path
            args['report'] = root / 'report.json'
            call_command('sync_airports', apply=True, stdout=io.StringIO(), **args)
            report = json.loads(args['report'].read_text())
            self.assertEqual(report['control_towers']['no'], 1)
            self.assertIn('faa_towers', report['source_sha256'])
            self.assertIn('canadian_towers', report['source_sha256'])

    def test_unclassified_historical_canadian_airport_stays_unknown(self):
        airport = self.airport(icao='CYKZ', country='Canada', airport_type='',
            latitude=43.86, longitude=-79.36, has_control_tower=True, identifiers={})
        source = parse_canada(csv_bytes([canada_row(ICAO_OACI='CYKZ', LATTITUDE='43.86', LONGITUDE='-79.36')], CA_HEADERS))
        refresh_towers([airport], [source], apply=True)
        airport.refresh_from_db()
        self.assertIsNone(airport.has_control_tower)
        self.assertEqual(airport.control_tower_source, '')
