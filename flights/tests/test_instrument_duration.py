from datetime import date
from decimal import Decimal
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import override_settings
from rest_framework.test import APITestCase

from csv_app.csv_import import csv_import
from csv_app.rows import stage_rows, validate_rows
from csv_app.tests.airport_fixtures import seed_airports
from csv_app.tests.record_fixtures import seed_records
from csv_app.tests.test_atomic_import import content, row
from csv_app.validation import CSVValidationError
from flights.forms import FlightForm
from flights.models import Flight
from flights.tests.factories import with_part_91_default


@override_settings(SECURE_SSL_REDIRECT=False)
class InstrumentDurationTests(APITestCase):
    def setUp(self):
        seed_airports()
        self.user = with_part_91_default(get_user_model().objects.create_user('instrument-duration'))
        self.aircraft, self.tail = seed_records(self.user)
        self.client.force_authenticate(self.user)
        self.data = dict(date='10/20/2026', aircraft_type='C172', registration='N12345',
            duration='2.0', route='KIAH-KCLL', operating_rule='91', pilot_in_command=True)

    def test_web_and_api_check_both_instrument_fields_for_aircraft_and_devices(self):
        for simulator in (False, True):
            extra = dict(simulator=True, device_type='FFS', device_id='TEST', registration=None,
                         route='', operating_rule='') if simulator else {}
            for field in ('instrument', 'simulated_instrument'):
                for value in ('', '0', '0.5', '2.0', '2.1'):
                    with self.subTest(simulator=simulator, field=field, value=value):
                        data = {**self.data, **extra, field: value}
                        form = FlightForm(user=self.user, data={**data,
                            'aircraft_type': self.aircraft.pk, 'registration': None if simulator else self.tail.pk})
                        response = self.client.post('/api/flights/', data, format='json')
                        if value == '2.1':
                            self.assertIn(field, form.errors)
                            self.assertEqual(response.status_code, 400, response.data)
                            self.assertIn(field, response.data)
                        else:
                            self.assertTrue(form.is_valid(), form.errors)
                            self.assertEqual(response.status_code, 201, response.data)

    def test_partial_updates_recheck_stored_hours_and_allow_a_matching_correction(self):
        for field in ('instrument', 'simulated_instrument'):
            flight = Flight.objects.create(user=self.user, aircraft_type=self.aircraft,
                registration=self.tail, date=date(2026,10,20), duration='2.0', route='KIAH-KCLL',
                operating_rule='91', pilot_in_command=True, **{field: Decimal('1.2')})
            url = f'/api/flights/{flight.pk}/'
            for changes in ({'duration':'1.0'}, {field:'2.1'}):
                response = self.client.patch(url, changes, format='json')
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(field, response.data)
                flight.refresh_from_db()
                self.assertEqual(flight.duration, Decimal('2.0'))
                self.assertEqual(getattr(flight, field), Decimal('1.2'))
            response = self.client.patch(url, {'duration':'1.0', field:'1.0'}, format='json')
            self.assertEqual(response.status_code, 200, response.data)

    @patch('csv_app.orchestration.notifications.email_confirmation')
    def test_csv_overages_are_correctable_and_never_partially_saved(self, _email):
        for field, index in (('instrument',9), ('simulated instrument',13)):
            invalid = content([row(),row(**{str(index):'1.6'})])
            with self.assertRaisesMessage(CSVValidationError, 'Cannot exceed duration.'):
                csv_import.run(SimpleNamespace(user=self.user), invalid)
            self.assertFalse(Flight.objects.filter(user=self.user).exists())
            staged = stage_rows(invalid)
            self.assertEqual(validate_rows(self.user, staged)[3][field], 'Cannot exceed duration.')
            staged['rows'][1]['values'][index] = '1.5' if index == 9 else '1.2'
            self.assertEqual(validate_rows(self.user, staged), {})

    def test_database_prevents_inserts_updates_and_duration_reductions_that_bypass_forms(self):
        values = dict(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
                      date=date(2026,10,20), duration='2.0', route='KIAH-KCLL', operating_rule='91')
        for field in ('instrument','simulated_instrument'):
            flight = Flight.objects.create(**values, **{field:Decimal('1.2')})
            for changes in ({field:Decimal('2.1')}, {'duration':Decimal('1.0')}):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Flight.objects.filter(pk=flight.pk).update(**changes)
            with self.assertRaises(IntegrityError), transaction.atomic():
                Flight.objects.bulk_create([Flight(**values, **{field:Decimal('2.1')})])
            for value in (None, Decimal('0.0'), Decimal('2.0')):
                Flight.objects.filter(pk=flight.pk).update(**{field:value})

    def test_migration_preflight_stops_without_rewriting_historical_hours(self):
        migration = import_module('flights.migrations.0094_instrument_hours_within_duration')
        apps, editor = Mock(), Mock()
        rows = apps.get_model.return_value.objects.using.return_value.filter.return_value.order_by.return_value
        rows.exists.return_value = True
        rows.values_list.return_value = [42]
        with self.assertRaisesMessage(RuntimeError, 'Review flight IDs: [42]'):
            migration.require_instrument_hours_within_duration(apps, editor)
        rows.update.assert_not_called()


    def test_combined_aircraft_instrument_time_cannot_exceed_duration(self):
        for simulator in (False, True):
            data = {**self.data, 'instrument':'1.2', 'simulated_instrument':'1.2'}
            if simulator:
                data.update(simulator=True, registration=None, route='', operating_rule='', device_type='FFS', device_id='TEST')
            form = FlightForm(user=self.user, data={**data,'aircraft_type':self.aircraft.pk,
                'registration':None if simulator else self.tail.pk})
            response = self.client.post('/api/flights/', data, format='json')
            self.assertEqual(form.is_valid(), simulator, form.errors)
            self.assertEqual(response.status_code, 201 if simulator else 400, response.data)
            if not simulator:
                self.assertIn('Combined instrument time cannot exceed Duration.', response.data['instrument'])

    def test_combined_partial_updates_preserve_original_and_allow_equal_total(self):
        response = self.client.post('/api/flights/', {**self.data,'instrument':'1.2','simulated_instrument':'0.8'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        url = f'/api/flights/{response.data["id"]}/'
        for changes in ({'instrument':'1.3'}, {'simulated_instrument':'0.9'}, {'duration':'1.9'}):
            self.assertEqual(self.client.patch(url, changes, format='json').status_code, 400)
        response = self.client.patch(url, {'duration':'1.9','simulated_instrument':'0.7'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)

    def test_database_blocks_combined_overage_even_when_simulator_is_null(self):
        values = dict(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
            date=date(2026,10,20), duration='2.0', route='KIAH-KCLL', operating_rule='91',
            instrument=Decimal('1.2'), simulated_instrument=Decimal('1.2'))
        for simulator in (False, None):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Flight.objects.bulk_create([Flight(**values, simulator=simulator)])
        flight = Flight.objects.create(**{**values,'simulated_instrument':Decimal('0.8')})
        with self.assertRaises(IntegrityError), transaction.atomic():
            Flight.objects.filter(pk=flight.pk).update(duration=Decimal('1.9'))

    @patch('csv_app.orchestration.notifications.email_confirmation')
    def test_csv_combined_overage_is_correctable_before_saving(self, _email):
        invalid = content([row(**{'9':'0.9','13':'0.7'})])
        with self.assertRaisesMessage(CSVValidationError,'Combined instrument time cannot exceed Duration.'):
            csv_import.run(SimpleNamespace(user=self.user),invalid)
        staged = stage_rows(invalid)
        self.assertIn('instrument',validate_rows(self.user,staged)[2])
        staged['rows'][0]['values'][13] = '0.6'
        self.assertEqual(validate_rows(self.user,staged),{})
        self.assertFalse(Flight.objects.filter(user=self.user).exists())

    def test_combined_migration_preflight_keeps_conflicting_records_unchanged(self):
        migration = import_module('flights.migrations.0095_combined_aircraft_instrument_time')
        apps, editor = Mock(), Mock()
        rows = apps.get_model.return_value.objects.using.return_value.exclude.return_value.filter.return_value.order_by.return_value
        rows.exists.return_value = True
        rows.values_list.return_value = [10749,10750]
        with self.assertRaisesMessage(RuntimeError,'Review flight IDs: [10749, 10750]'):
            migration.require_combined_aircraft_instrument_time(apps,editor)
        rows.update.assert_not_called()
