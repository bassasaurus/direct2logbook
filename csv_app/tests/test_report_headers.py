"""Synthetic regression cases for operational reports with summary preambles."""
from flights.tests.factories import with_part_91_default
import csv
import io
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from csv_app.dates import interpret_dates
from csv_app.forms import ColumnMappingForm
from csv_app.mapping import normalize_mapping, read_source
from csv_app.tests.test_mapping import choices
from csv_app.tests.test_workbooks import xlsx_bytes
from csv_app.validation import CSVValidationError, parse_csv
from flights.models import Flight


HEADINGS = ['Trip #', 'Dept', 'Dest', 'Ramp Out', 'Ramp In', 'Type', 'Reg',
            'Flight', 'PIC', 'SIC', 'Inst', 'App', 'Day Lndg', 'Night Lndg', 'Hold']
FLIGHT = ['123456', 'IAH', 'CLL', '11/20/26 0900', '11/20/26 1030', 'Part 135',
          'N12345', '1.5', '1.5', '0', '0.2', '1', '1', '0', 'Y']


def report(delimiter=',', extra=()):
    rows = [['Flight Report'], [], ['Previous time', '5000'],
            ['Total time', '5001.5'], [], HEADINGS, FLIGHT, *extra]
    stream = io.StringIO()
    csv.writer(stream, delimiter=delimiter).writerows(rows)
    return stream.getvalue()


class ReportHeaderTests(SimpleTestCase):
    def test_report_preamble_is_not_flights_and_source_lines_are_preserved(self):
        for delimiter in (',', '\t', ';'):
            with self.subTest(delimiter=delimiter):
                table = read_source(report(delimiter))
                self.assertEqual(table.source_key, 'ramp-log')
                self.assertEqual(table.delimiter, delimiter)
                self.assertEqual(table.row_count, 1)
                self.assertEqual(table.headers[:len(HEADINGS)], HEADINGS)
                self.assertEqual([line for line, row in enumerate(table.records, 2) if any(row)], [7])
                self.assertIn('row 6', table.notices[0])

    def test_operating_rules_are_not_matched_as_an_aircraft_type(self):
        table = read_source(report())
        matches = table.suggestions()
        self.assertNotIn('aircraft', matches)
        for field, heading in {'registration': 'Reg', 'duration': 'Flight',
                'instrument': 'Inst', 'approaches': 'App', 'holding': 'Hold',
                'day landing': 'Day Lndg', 'night landing': 'Night Lndg',
                'date': 'Flight Date', 'route': 'Complete Route'}.items():
            self.assertEqual(table.headers[matches[field]], heading)
        form = ColumnMappingForm(dict(choices(table), ignore_unused='on', confirm_short_years='on'), table=table)
        self.assertFalse(form.is_valid())
        self.assertIn('map_1', form.errors)

    def test_confirmed_mapping_preserves_hours_dates_route_and_holding(self):
        table = read_source(report())
        data = dict(choices(table, aircraft={'value': 'C172'}), ignore_unused='on', confirm_short_years='on')
        form = ColumnMappingForm(data, table=table)
        self.assertTrue(form.needs_year_confirmation)
        self.assertTrue(form.is_valid(), form.errors)
        content = normalize_mapping(table, form.cleaned_data['mapping'], allow_short_years=True)
        content, _ = interpret_dates(content)
        values = parse_csv(content)[0]
        self.assertEqual(len(values), 1)
        self.assertEqual(values[0]['duration'], Decimal('1.5'))
        self.assertEqual(str(values[0]['date']), '2026-11-20')
        self.assertEqual(values[0]['route'], 'IAH-CLL')
        self.assertTrue(values[0]['pilot_in_command'])
        self.assertFalse(values[0]['second_in_command'])
        self.assertTrue(values[0]['hold'])
        consumed = table.consumed_columns(table.suggestions().values())
        for heading in ('Dept', 'Dest', 'Ramp Out'):
            self.assertIn(str(HEADINGS.index(heading)), consumed)

    def test_report_does_not_hide_invalid_flights_below_the_header(self):
        invalid = FLIGHT.copy()
        invalid[7] = 'not hours'
        table = read_source(report(extra=[invalid]))
        self.assertEqual(table.row_count, 2)
        form = ColumnMappingForm(dict(choices(table, aircraft={'value': 'C172'}),
            ignore_unused='on', confirm_short_years='on'), table=table)
        self.assertTrue(form.is_valid(), form.errors)
        content = normalize_mapping(table, form.cleaned_data['mapping'], allow_short_years=True)
        content, _ = interpret_dates(content)
        with self.assertRaisesRegex(CSVValidationError, 'Row 8:'):
            parse_csv(content)

    def test_unknown_reports_are_not_guessed_and_multiple_tables_need_review(self):
        table = read_source('Summary,Total\nSome value,5000\nDate,Anything\n')
        self.assertEqual(table.headers, ['Summary', 'Total'])
        with self.assertRaisesRegex(CSVValidationError, 'More than one flight table'):
            read_source(report(extra=[HEADINGS, FLIGHT]))

    def test_two_digit_years_still_need_confirmation(self):
        table = read_source(report())
        form = ColumnMappingForm(dict(choices(table, aircraft={'value': 'C172'}),
            ignore_unused='on'), table=table)
        self.assertFalse(form.is_valid())
        self.assertIn('confirm_short_years', form.errors)


@override_settings(SECURE_SSL_REDIRECT=False)
class ReportWorkbookWizardTests(TestCase):
    def test_xlsx_preamble_reaches_correct_mapping_without_creating_flights(self):
        user = with_part_91_default(get_user_model().objects.create_user('report-header-test'))
        self.client.force_login(user)
        rows = list(csv.reader(io.StringIO(report())))
        response = self.client.post(reverse('csv_inspect'), {
            'file': SimpleUploadedFile('report.xlsx', xlsx_bytes([('Flights', rows)]))})
        self.assertNotContains(response, 'Flight headings found on row 6')
        self.assertContains(response, 'Part 135')
        self.assertEqual(response.context['mapping_form'].table.row_count, 1)
        self.assertFalse(Flight.objects.exists())
