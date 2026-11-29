from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib import admin
from django.test import TestCase, override_settings
from reportlab.pdfgen import canvas

from registry_lookup.catalog import CatalogSnapshot, OrderLinks, catalog_due, parse_catalog, prepare_catalog, replace_catalog
from registry_lookup.models import AircraftRegistryEntry, AircraftTypeDesignator
from registry_lookup.services import RegistryError, refresh_registry, record_checked
from registry_lookup.tests.test_refresh import NOW, entry
from registry_lookup.type_designators import load_index


def sample_pdf(path, *, shifted=False, omit_last_rule=False):
    document = canvas.Canvas(str(path), pagesize=(612, 792))
    for page_rows in [ [('A320', ['AIRBUS, A320']), ('C172', ['CESSNA, 172'])],
                       [('', ['REIMS, F172']), ('TEST', ['EXAMPLE, Test Aircraft'])] ]:
        document.setFont('Helvetica', 8)
        document.drawString(72, 750, '06/12/2025')
        document.drawString(450, 750, 'JO 7360.1K')
        document.drawString(450, 738, 'Appendix A')
        document.drawString(323.14 + (30 if shifted else 0), 700, 'MANUFACTURER, Model')
        top = 680
        document.line(72, top, 540.1, top)
        for row_number, (code, references) in enumerate(page_rows):
            document.drawString(80, top - 25, code)
            for offset, reference in enumerate(references):
                document.drawString(327, top - 20 - offset * 10, reference)
            top -= 60
            if not omit_last_rule or row_number != len(page_rows) - 1:
                document.line(72, top, 540.1, top)
        document.showPage()
    document.save()


@override_settings(FAA_DESIGNATOR_MINIMUM_RECORDS=3, FAA_DESIGNATOR_MINIMUM_REFERENCES=4)
class CatalogTests(TestCase):
    def snapshot(self):
        return CatalogSnapshot([{'designator': 'C172', 'references': [{'manufacturer': 'CESSNA', 'model': '172'}]}],
            'b' * 64, 'https://www.faa.gov/documentLibrary/media/Order/types.pdf', 'JO 7360.1K', date(2025, 6, 12))

    def test_pdf_rows_page_continuations_and_all_designators_are_preserved(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'types.pdf'
            sample_pdf(path)
            snapshot = parse_catalog(path, 'a' * 64, 'https://www.faa.gov/types.pdf')
        self.assertEqual([row['designator'] for row in snapshot.rows], ['A320', 'C172', 'TEST'])
        self.assertEqual(len(snapshot.rows[1]['references']), 2)
        self.assertEqual(snapshot.rows[1]['references'][1]['manufacturer'], 'REIMS')
        self.assertEqual(snapshot.order, 'JO 7360.1K')

    def test_final_row_is_kept_when_the_pdf_omits_its_bottom_rule(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'types.pdf'
            sample_pdf(path, omit_last_rule=True)
            snapshot = parse_catalog(path, 'a' * 64, 'https://www.faa.gov/types.pdf')
        self.assertIn('TEST', [row['designator'] for row in snapshot.rows])

    def test_changed_layout_incomplete_and_older_catalogs_are_rejected(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'types.pdf'
            sample_pdf(path, shifted=True)
            with self.assertRaisesRegex(RegistryError, 'columns changed'):
                parse_catalog(path, 'a' * 64, 'https://www.faa.gov/types.pdf')
            sample_pdf(path)
            with override_settings(FAA_DESIGNATOR_MINIMUM_RECORDS=100), self.assertRaisesRegex(RegistryError, 'incomplete'):
                parse_catalog(path, 'a' * 64, 'https://www.faa.gov/types.pdf')
            previous = self.snapshot()
            previous.effective_on = date(2026, 1, 1)
            replace_catalog(previous, NOW)
            with self.assertRaisesRegex(RegistryError, 'older edition'):
                parse_catalog(path, 'a' * 64, 'https://www.faa.gov/types.pdf')

    def test_current_order_link_allows_only_official_faa_pdf(self):
        links = OrderLinks()
        links.feed('<a href="https://evil.invalid/7360.pdf">bad</a>'
                   '<a href="/documentLibrary/media/Order/FAA_Order_JO_7360.1L.pdf">new</a>'
                   '<a href="https://www.faa.gov.evil.invalid/documentLibrary/media/Order/7360.pdf">bad</a>')
        self.assertEqual(links.links, {'https://www.faa.gov/documentLibrary/media/Order/FAA_Order_JO_7360.1L.pdf'})

    def test_unchanged_pdf_is_not_reparsed(self):
        replace_catalog(self.snapshot(), NOW)
        def download(path, url, maximum):
            if str(path).endswith('.html'):
                path.write_text('<a href="/documentLibrary/media/Order/FAA_Order_JO_7360.1K.pdf">current</a>')
            return 'b' * 64, NOW
        with TemporaryDirectory() as directory, patch('registry_lookup.services.download_faa', side_effect=download) as fetch, \
                patch('registry_lookup.catalog.parse_catalog') as parse:
            self.assertIsNone(prepare_catalog(Path(directory)))
            self.assertEqual(fetch.call_count, 2)
            parse.assert_not_called()

    def test_catalog_failure_retains_registry_and_registry_failure_rolls_back_catalog(self):
        existing = AircraftRegistryEntry.objects.create(**entry(), source='faa',
            source_updated_at=NOW, downloaded_at=NOW, snapshot_digest='a' * 64)
        with patch('registry_lookup.catalog.prepare_catalog', side_effect=RegistryError('broken PDF')):
            with self.assertRaises(RegistryError):
                refresh_registry(now=NOW)
        self.assertTrue(AircraftRegistryEntry.objects.filter(pk=existing.pk).exists())
        with patch('registry_lookup.catalog.prepare_catalog', return_value=self.snapshot()), \
                patch('registry_lookup.services.refresh_registration_data', side_effect=RegistryError('broken ZIP')):
            with self.assertRaises(RegistryError):
                refresh_registry(now=NOW)
        self.assertFalse(AircraftTypeDesignator.objects.exists())
        self.assertTrue(AircraftRegistryEntry.objects.filter(pk=existing.pk).exists())

    def test_new_catalog_reclassifies_unchanged_registrations_and_is_registered(self):
        AircraftRegistryEntry.objects.create(**entry(), source='faa',
            source_updated_at=NOW, downloaded_at=NOW, snapshot_digest='a' * 64)
        with patch('registry_lookup.catalog.prepare_catalog', return_value=self.snapshot()), \
                patch('registry_lookup.services.refresh_registration_data', return_value={'unchanged': True}):
            refresh_registry(now=NOW)
        self.assertEqual(AircraftRegistryEntry.objects.get().icao_designator, 'C172')
        self.assertEqual(load_index().resolve('CESSNA', '172S'), 'C172')
        self.assertTrue(admin.site.is_registered(AircraftTypeDesignator))
        self.assertFalse(admin.site._registry[AircraftTypeDesignator].has_delete_permission(None))

    def test_unchanged_sources_still_apply_current_matching_rules(self):
        replace_catalog(self.snapshot(), NOW)
        AircraftRegistryEntry.objects.create(**entry(), source='faa',
            source_updated_at=NOW, downloaded_at=NOW, snapshot_digest='a' * 64)
        with patch('registry_lookup.catalog.prepare_catalog', return_value=None), \
                patch('registry_lookup.services.refresh_registration_data', return_value={'unchanged': True}):
            refresh_registry(now=NOW)
        self.assertEqual(AircraftRegistryEntry.objects.get().icao_designator, 'C172')

    def test_six_calendar_month_check_is_not_postponed_by_daily_registry_checks(self):
        replace_catalog(self.snapshot(), NOW)
        AircraftRegistryEntry.objects.create(**entry(), source='faa',
            source_updated_at=NOW, downloaded_at=NOW, snapshot_digest='a' * 64)
        with TemporaryDirectory() as directory, override_settings(AIRCRAFT_REGISTRY_STATE_DIR=directory):
            self.assertFalse(catalog_due(datetime(2027, 5, 28, 7, 30, tzinfo=timezone.utc)))
            due = datetime(2027, 5, 29, 7, 30, tzinfo=timezone.utc)
            self.assertTrue(catalog_due(due))
            record_checked(due, catalog_checked=True)
            record_checked(due + timedelta(days=1), catalog_checked=False)
            self.assertTrue(catalog_due(datetime(2027, 11, 29, 7, 30, tzinfo=timezone.utc)))
            self.assertFalse(catalog_due(datetime(2027, 11, 28, 7, 30, tzinfo=timezone.utc)))

    def test_six_month_interval_clamps_month_end_without_skipping_february(self):
        downloaded = datetime(2026, 8, 31, 0, 0, tzinfo=timezone.utc)
        replace_catalog(self.snapshot(), downloaded)
        with TemporaryDirectory() as directory, override_settings(AIRCRAFT_REGISTRY_STATE_DIR=directory):
            self.assertFalse(catalog_due(datetime(2027, 2, 27, tzinfo=timezone.utc)))
            self.assertTrue(catalog_due(datetime(2027, 2, 28, tzinfo=timezone.utc)))
