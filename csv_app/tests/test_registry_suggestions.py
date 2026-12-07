from flights.tests.factories import with_part_91_default
from datetime import datetime, timezone
import io
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from csv_app.csv_import import confirm_csv_import
from csv_app.forms import ColumnMappingForm
from csv_app.mapping import normalize_mapping, read_source, source_record_choices
from csv_app.models import CSVImportBatch
from csv_app.tests.airport_fixtures import seed_airports
from csv_app.tests.record_fixtures import seed_records
from csv_app.tests.test_mapping import choices
from csv_app.tests.test_report_headers import report, FLIGHT
from flights.models import Flight, Aircraft
from registry_lookup.models import AircraftRegistryEntry
from csv_app.summary import import_summary


@override_settings(SECURE_SSL_REDIRECT=False)
class RegistrySuggestionTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('registry-import'))
        self.client.force_login(self.user)
        seed_airports()
        seed_records(self.user)
        self.current = self.registry()

    def registry(self, **changes):
        data = dict(registration='N12345', manufacturer='CESSNA', model='172S', model_code='1234567',
            icao_designator='C172',
            serial_number='123', status='current', source='faa',
            source_updated_at=datetime(2026, 11, 28, tzinfo=timezone.utc),
            downloaded_at=datetime(2026, 11, 29, tzinfo=timezone.utc), snapshot_digest='a' * 64)
        return AircraftRegistryEntry.objects.create(**{**data, **changes})

    def data(self, table, **changes):
        return {**choices(table), 'map_1': 'registry', 'ignore_unused': 'on', 'confirm_short_years': 'on',
            'registry_0_reference': str(self.current.pk), 'registry_0_type': 'C172', 'registry_0_confirmed': 'on', **changes}

    def test_registry_confirmation_pages_preserve_native_types_and_prior_confirmations(self):
        from csv_app.tests.test_adapters import source
        table = read_source(source(['Date','Tail Number','Model','Total Flight Time'],
            [[f'2020-01-01', f'N{10000+i}', '', '1.5'] for i in range(51)] +
            [['2020-01-01', 'N99999', 'A320', '1.5']]))
        data = {**choices(table), 'map_1': 'registry', 'ignore_unused': 'on', 'time_units': 'hours'}
        form = ColumnMappingForm(table=table, initial=data)
        self.assertEqual(len(form.registry_rows), 50)
        for row in form.registry_rows:
            data.update({row['reference_name']: 'manual', row['type_name']: 'C172', row['confirm_name']: 'on'})
        form = ColumnMappingForm(data, table=table)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.cleaned_data['mapping']['aircraft']
        self.assertTrue(saved['pending_registry'])
        next_form = ColumnMappingForm(table=table, initial=data, registry_saved=saved)
        self.assertEqual(len(next_form.registry_rows), 1)
        row = next_form.registry_rows[0]
        data.update({row['reference_name']: 'manual', row['type_name']: 'PA28', row['confirm_name']: 'on'})
        form = ColumnMappingForm(data, table=table, registry_saved=saved)
        self.assertTrue(form.is_valid(), form.errors)
        mapping = form.cleaned_data['mapping']
        self.assertNotIn('pending_registry', mapping['aircraft'])
        self.assertEqual(len(mapping['aircraft']['by_registration']), 51)
        canonical = normalize_mapping(table, mapping)
        self.assertIn('A320,N99999', canonical)
        self.assertIn('PA28,N10050', canonical)
        self.assertEqual(set(source_record_choices(table, mapping)['aircraft']), {'C172', 'PA28', 'A320'})

    def test_lookup_requires_explicit_confirmation_and_never_creates_aircraft(self):
        table = read_source(report())
        ordinary = ColumnMappingForm(table=table)
        self.assertEqual(ordinary.registry_rows, [])
        form = ColumnMappingForm(self.data(table, registry_0_confirmed=''), table=table)
        self.assertFalse(form.is_valid())
        self.assertIn('registry_0_confirmed', form.errors)
        self.assertEqual(form.registry_rows[0]['registration'], 'N12345')
        self.assertEqual(Aircraft.objects.filter(user=self.user).count(), 1)
        self.assertFalse(Flight.objects.exists())

    def test_current_and_deregistered_candidates_are_not_silently_selected(self):
        previous = self.registry(status='deregistered', manufacturer='PIPER', model='PA-28-140',
            deregistered_on=datetime(2010, 1, 1).date())
        table = read_source(report())
        form = ColumnMappingForm(table=table, initial={'map_1': 'registry'})
        row = form.registry_rows[0]
        self.assertEqual(row['reference'].value(), 'manual')
        self.assertEqual(row['aircraft_type'].value(), '')
        self.assertEqual(len(row['entries']), 2)
        self.assertIn(str(previous.pk), row['entries'])

    def test_values_map_per_registration_without_changing_the_original_source(self):
        second = FLIGHT.copy()
        second[6] = 'N67890'
        self.registry(registration='N67890', model='PA-28-140', manufacturer='PIPER')
        table = read_source(report(extra=[second]))
        original = [row[:] for row in table.records]
        form = ColumnMappingForm(self.data(table, registry_1_reference='manual',
            registry_1_type='PA28', registry_1_confirmed='on'), table=table)
        self.assertTrue(form.is_valid(), form.errors)
        mapping = form.cleaned_data['mapping']
        self.assertEqual(mapping['aircraft']['by_registration'], {'N12345': 'C172', 'N67890': 'PA28'})
        canonical = normalize_mapping(table, mapping, allow_short_years=True)
        self.assertIn('C172,N12345', canonical)
        self.assertIn('PA28,N67890', canonical)
        self.assertEqual(source_record_choices(table, mapping)['aircraft'], ['C172', 'PA28'])
        self.assertEqual(table.records, original)

    def test_blank_invalid_long_and_unconfirmed_types_cannot_continue(self):
        table = read_source(report())
        for value in ('', 'ABCDEFGHIJKLMNOP', 'C172,SP', 'C172\tSP'):
            with self.subTest(value=value):
                form = ColumnMappingForm(self.data(table, registry_0_type=value), table=table)
                self.assertFalse(form.is_valid())
                self.assertIn('registry_0_type', form.errors)

    def test_missing_registry_match_remains_manual_and_long_model_is_not_truncated(self):
        self.current.delete()
        table = read_source(report())
        form = ColumnMappingForm(table=table, initial={'map_1': 'registry'})
        self.assertEqual(form.registry_rows[0]['reference'].value(), 'manual')
        self.assertEqual(form.registry_rows[0]['aircraft_type'].value(), '')
        self.registry(model='A-MODEL-LONGER-THAN-FIFTEEN', icao_designator='')
        form = ColumnMappingForm(table=table, initial={'map_1': 'registry'})
        self.assertEqual(form.registry_rows[0]['aircraft_type'].value(), '')

    def test_verified_icao_code_replaces_long_label_and_prefills_type(self):
        table = read_source(report())
        self.current.manufacturer = 'GATES LEARJET CORP.'
        self.current.model = '35A'
        self.current.icao_designator = 'LJ35'
        self.current.save()
        form = ColumnMappingForm(table=table, initial={'map_1': 'registry'})
        row = form.registry_rows[0]
        self.assertEqual(row['aircraft_type'].value(), 'LJ35')
        self.assertEqual(form.fields[row['reference_name']].choices[1][1], 'LJ35 — Current')
        self.assertIn('data-aircraft-type="LJ35"', str(row['reference']))
        self.assertNotIn('GATES LEARJET', str(row['reference']))
        self.assertFalse(row['confirmed'].value())

    def test_unknown_models_keep_the_description_without_inventing_a_type(self):
        self.current.manufacturer = 'UNKNOWN BUILDER'
        self.current.model = '35A'
        self.current.icao_designator = ''
        self.current.save()
        form = ColumnMappingForm(table=read_source(report()), initial={'map_1': 'registry'})
        row = form.registry_rows[0]
        self.assertEqual(row['aircraft_type'].value(), '')
        self.assertIn('UNKNOWN BUILDER 35A', str(row['reference']))

    def test_wizard_lookup_confirmation_preview_and_import_preserve_records_and_totals(self):
        response = self.client.post(reverse('csv_inspect'), {'file': SimpleUploadedFile('report.csv', report().encode())})
        self.assertNotContains(response, 'Look Up Aircraft Types')
        self.assertEqual(response.context['mapping_form']['map_1'].value(), 'registry')
        batch = response.context['batch']
        url = reverse('csv_mapping', args=[batch.pk])
        response = self.client.post(url, {**choices(read_source(report())), 'ignore_unused': 'on', 'confirm_short_years': 'on'})
        aircraft_url = reverse('csv_aircraft_lookup', args=[batch.pk])
        self.assertRedirects(response, aircraft_url)
        response = self.client.get(aircraft_url)
        self.assertContains(response, 'Confirm Aircraft Types by Tailnumber')
        self.assertContains(response, 'C172')
        self.assertFalse(Flight.objects.exists())
        data = self.data(read_source(report()))
        response = self.client.post(aircraft_url, {**data, 'registry_0_confirmed': '', 'validate_only': '1'})
        self.assertFalse(response.json()['valid'])
        self.assertIn('registry_0_confirmed', response.json()['errors'])
        response = self.client.post(aircraft_url, {**data, 'validate_only': '1'})
        self.assertTrue(response.json()['valid'], response.json())
        response = self.client.post(aircraft_url, data)
        self.assertTrue(response.context['preview_ready'], response.context)
        batch.refresh_from_db()
        saved = batch.column_mapping['aircraft']['confirmations']['N12345']
        self.assertEqual(saved['source'], 'faa')
        self.assertEqual(saved['model'], '172S')
        confirm_csv_import(SimpleNamespace(user=self.user), batch.pk)
        flight = Flight.objects.get(user=self.user)
        self.assertEqual(str(flight.duration), '1.5')
        self.assertEqual(flight.aircraft_type.aircraft_type, 'C172')
        self.assertEqual(flight.registration.registration, 'N12345')
        self.assertEqual(Aircraft.objects.filter(user=self.user).count(), 1)

    def test_another_account_cannot_read_or_submit_the_batch(self):
        response = self.client.post(reverse('csv_inspect'), {'file': SimpleUploadedFile('report.csv', report().encode())})
        batch = response.context['batch']
        other = with_part_91_default(get_user_model().objects.create_user('other-registry-owner'))
        self.client.force_login(other)
        response = self.client.post(reverse('csv_mapping', args=[batch.pk]), {'lookup_aircraft': '1'})
        self.assertEqual(response.status_code, 404)

    def test_unmatched_registration_can_be_excluded_before_type_resolution_and_audited(self):
        unresolved = FLIGHT.copy()
        unresolved[6] = 'UNRESOLVED'
        source = report(extra=[unresolved])
        response = self.client.post(reverse('csv_inspect'), {'file': SimpleUploadedFile('unmatched.csv', source.encode())})
        batch = response.context['batch']
        data = self.data(read_source(source), registry_1_excluded='on')
        response = self.client.post(reverse('csv_mapping', args=[batch.pk]), data)
        self.assertTrue(response.context.get('preview_ready'), response.context.get('mapping_form', response.context.get('wizard_error')))
        batch.refresh_from_db()
        self.assertEqual(batch.column_mapping['aircraft']['excluded_registrations'], ['UNRESOLVED'])
        self.assertEqual(sum(row['excluded'] for row in batch.row_data['rows']), 1)
        summary = import_summary(batch)
        self.assertEqual(summary['excluded_count'], 1)
        self.assertEqual(str(summary['flight_hours']), '1.5')
        self.assertNotIn('UNRESOLVED', str(batch.source_metadata['record_choices']))
        confirm_csv_import(SimpleNamespace(user=self.user), batch.pk)
        self.assertEqual(Flight.objects.count(), 1)
        self.assertEqual(Flight.objects.get().registration.registration, 'N12345')

    def test_all_registrations_cannot_be_excluded_without_an_included_flight(self):
        table = read_source(report())
        form = ColumnMappingForm(self.data(table, registry_0_excluded='on'), table=table)
        self.assertFalse(form.is_valid())
        self.assertIn('Include at least one registration', str(form.errors))

    def test_aircraft_step_is_owner_scoped_and_preserves_manual_values(self):
        response = self.client.post(reverse('csv_inspect'), {'file': SimpleUploadedFile('report.csv', report().encode())})
        batch = response.context['batch']
        self.client.post(reverse('csv_mapping', args=[batch.pk]), {
            **choices(read_source(report())), 'ignore_unused': 'on', 'confirm_short_years': 'on'})
        url = reverse('csv_aircraft_lookup', args=[batch.pk])
        response = self.client.post(url, {'registry_0_reference': 'manual', 'registry_0_type': '', 'validate_only': '1'})
        self.assertEqual(response.json()['errors']['registry_0_type'][0]['message'], 'Enter Aircraft Type.')
        self.assertNotIn('registry_0_confirmed', response.json()['errors'])
        batch.refresh_from_db()
        self.assertFalse(batch.mapping_complete)
        self.assertFalse(Flight.objects.exists())
        self.client.force_login(get_user_model().objects.create_user('aircraft-step-other'))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {}).status_code, 404)

    def test_aircraft_step_rejects_expired_and_submitted_batches(self):
        from datetime import timedelta
        from django.utils import timezone as django_timezone
        batch = CSVImportBatch.objects.create(user=self.user, content=report(), row_count=1, mapping_complete=False)
        url = reverse('csv_aircraft_lookup', args=[batch.pk])
        CSVImportBatch.objects.filter(pk=batch.pk).update(created_at=django_timezone.now() - timedelta(minutes=11))
        self.assertEqual(self.client.get(url).status_code, 410)
        CSVImportBatch.objects.filter(pk=batch.pk).update(created_at=django_timezone.now(), status=CSVImportBatch.Status.QUEUED)
        self.assertEqual(self.client.post(url, {}).status_code, 409)

    def test_new_wizard_resolves_aircraft_then_tails_before_invalid_flight_values(self):
        flight = FLIGHT.copy()
        flight[7] = 'bad-duration'
        source = report(extra=[flight])
        self.current.registration = 'N12345'
        self.current.save()
        Aircraft.objects.filter(user=self.user).delete()
        response = self.client.post(reverse('csv_inspect'), {'file': SimpleUploadedFile('report.csv', source.encode())})
        batch = response.context['batch']
        self.client.post(reverse('csv_mapping', args=[batch.pk]), {
            **choices(read_source(source)), 'ignore_unused': 'on', 'confirm_short_years': 'on'})
        response = self.client.post(reverse('csv_aircraft_lookup', args=[batch.pk]), self.data(read_source(source)))
        self.assertTrue(response.context['record_choice'])
        self.assertTrue(response.context['aircraft_stage'])
        batch.refresh_from_db()
        self.assertTrue(batch.source_metadata['reference_stage'])
        self.assertFalse(Flight.objects.exists())
        aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172',
            aircraft_category='A', aircraft_class='SEL', piston=True, small=True)
        records_url = reverse('csv_records', args=[batch.pk])
        response = self.client.get(records_url)
        self.assertTrue(response.context['record_choice'])
        self.assertFalse(response.context['aircraft_stage'])
        self.assertEqual(response.context['record_rows'][0]['source'], 'N12345')
        response = self.client.post(records_url, {'aircraft_0': str(aircraft.pk)})
        self.assertTrue(response.context['row_choice'])
        batch.refresh_from_db()
        self.assertFalse(batch.source_metadata['reference_stage'])
        self.assertFalse(batch.rows_complete)
        self.assertFalse(Flight.objects.exists())
