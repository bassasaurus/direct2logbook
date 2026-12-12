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
from csv_app.tests.airport_fixtures import seed_airports
from csv_app.tests.record_fixtures import seed_records
from csv_app.tests.test_atomic_import import content, row
from csv_app.validation import CSVValidationError, parse_csv
from flights.duration import DURATION_LIMIT_MESSAGE
from flights.forms import FlightForm
from flights.models import Flight, AllTotal
from flights.tests.factories import with_part_91_default


@override_settings(SECURE_SSL_REDIRECT=False)
class DurationLimitTests(APITestCase):
    def setUp(self):
        seed_airports()
        self.user = with_part_91_default(get_user_model().objects.create_user('duration-limit'))
        self.aircraft, self.tail = seed_records(self.user)
        self.client.force_authenticate(self.user)
        self.data = dict(date='2026-10-20', duration='60.0', route='KIAH-KCLL',
                         pilot_in_command=True, operating_rule='91')

    def api_data(self, **changes):
        return {**self.data, 'date': '10/20/2026', 'aircraft_type': 'C172', 'registration': 'N12345', **changes}

    def web_data(self, **changes):
        return {**self.data, 'aircraft_type': self.aircraft.pk, 'registration': self.tail.pk, **changes}

    def test_web_and_api_accept_sixty_and_reject_above_limit_without_saving(self):
        for duration in ('30.1', '59.9', '60.0'):
            form = FlightForm(user=self.user, data=self.web_data(duration=duration))
            self.assertTrue(form.is_valid(), form.errors)
            response = self.client.post('/api/flights/', self.api_data(duration=duration), format='json')
            self.assertEqual(response.status_code, 201, response.data)
        before = Flight.objects.count()
        for duration in ('60.1', '99.9'):
            form = FlightForm(user=self.user, data=self.web_data(duration=duration))
            self.assertIn(DURATION_LIMIT_MESSAGE, form.errors['duration'])
            response = self.client.post('/api/flights/', self.api_data(duration=duration), format='json')
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn(DURATION_LIMIT_MESSAGE, response.data['duration'])
        self.assertEqual(Flight.objects.count(), before)

    def test_api_updates_preserve_record_on_rejected_duration(self):
        response = self.client.post('/api/flights/', self.api_data(), format='json')
        flight = Flight.objects.get(pk=response.data['id'])
        response = self.client.patch(f'/api/flights/{flight.pk}/', {'duration': '60.1'}, format='json')
        self.assertEqual(response.status_code, 400)
        flight.refresh_from_db()
        self.assertEqual(flight.duration, Decimal('60.0'))

    def test_simulator_uses_the_same_limit(self):
        for duration, expected in (('60.0', 201), ('60.1', 400)):
            response = self.client.post('/api/flights/', self.api_data(duration=duration,
                simulator=True, registration=None, route='', operating_rule='',
                device_type='FFS', device_id='TEST-60'), format='json')
            self.assertEqual(response.status_code, expected, response.data)

    @patch('csv_app.orchestration.notifications.email_confirmation')
    def test_csv_sixty_imports_and_updates_totals_but_larger_duration_saves_nothing(self, _email):
        accepted = content([row(**{'4': '60.0', '5': '60.0', '7': '60.0'})])
        self.assertEqual(parse_csv(accepted)[0][0]['duration'], Decimal('60.0'))
        request = SimpleNamespace(user=self.user)
        self.assertEqual(csv_import.run(request, accepted), 1)
        self.assertEqual(AllTotal.objects.get(user=self.user, total='All').total_time, Decimal('60.0'))
        for duration in ('60.1', '99.9'):
            rejected = content([row(), row(**{'4': duration, '5': duration, '7': duration})])
            with self.assertRaisesMessage(CSVValidationError, DURATION_LIMIT_MESSAGE):
                csv_import.run(request, rejected)
        self.assertEqual(Flight.objects.filter(user=self.user).count(), 1)

    def test_database_rejects_bypassed_validation_on_insert_and_update(self):
        values = dict(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
                      date=date(2026, 10, 20), route='KIAH-KCLL', operating_rule='91')
        flight = Flight.objects.create(**values, duration=Decimal('60.0'))
        for duration in (Decimal('60.1'), Decimal('0.0'), Decimal('-0.1'), None):
            with self.subTest(duration=duration):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Flight.objects.filter(pk=flight.pk).update(duration=duration)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Flight.objects.bulk_create([Flight(**values, duration=duration)])
        flight.refresh_from_db()
        self.assertEqual(flight.duration, Decimal('60.0'))

    def test_migration_preflight_reports_conflicts_without_editing_them(self):
        migration = import_module('flights.migrations.0093_flight_duration_limit')
        apps, editor = Mock(), Mock()
        rows = apps.get_model.return_value.objects.using.return_value.filter.return_value.order_by.return_value
        rows.exists.return_value = True
        rows.values_list.return_value = [42]
        with self.assertRaisesMessage(RuntimeError, 'Review flight IDs: [42]'):
            migration.require_durations_within_limit(apps, editor)
        rows.update.assert_not_called()
        rows.delete.assert_not_called()


    def test_completed_flight_and_sim_require_positive_duration(self):
        for simulator in (False, True):
            extra = dict(simulator=True, device_type='FFS', device_id='TEST',
                         route='', registration=None, operating_rule='') if simulator else {}
            for duration in ('', None, '0', '-0.1'):
                with self.subTest(simulator=simulator, duration=duration):
                    form = FlightForm(user=self.user, data=self.web_data(**extra, duration=duration))
                    self.assertIn('duration', form.errors)
                    response = self.client.post('/api/flights/', self.api_data(**extra, duration=duration), format='json')
                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertIn('duration', response.data)
            payload = self.api_data(**extra)
            payload.pop('duration')
            response = self.client.post('/api/flights/', payload, format='json')
            self.assertEqual(response.status_code, 400)
            self.assertIn('duration', response.data)
        self.assertFalse(Flight.objects.filter(user=self.user).exists())

    @patch('csv_app.orchestration.notifications.email_confirmation')
    def test_csv_zero_missing_and_negative_duration_are_not_saved(self, _email):
        for duration in ('', '0', '-0.1'):
            with self.subTest(duration=duration), self.assertRaises(CSVValidationError):
                csv_import.run(SimpleNamespace(user=self.user), content([row(**{'4': duration})]))
        self.assertFalse(Flight.objects.filter(user=self.user).exists())
