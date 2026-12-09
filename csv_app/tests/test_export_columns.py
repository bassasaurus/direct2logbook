import csv
import io
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from csv_app.export_columns import EXTRA_FLIGHT_FIELDS, EXPORT_ONLY_HEADERS
from flights.models import Aircraft, Flight, TailNumber


@override_settings(SECURE_SSL_REDIRECT=False)
class CompleteFlightExportTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='complete-export')
        self.client.force_login(self.user)
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172',
                                                aircraft_category='A', aircraft_class='SEL')
        self.tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='N12345')

    def test_flight_columns_except_internal_fields_have_an_export_representation(self):
        portable_fields = {
            'date', 'aircraft_type', 'registration', 'route', 'duration',
            'pilot_in_command', 'second_in_command', 'cross_country', 'night',
            'instrument', 'landings_day', 'landings_night', 'simulated_instrument',
            'instructor', 'dual', 'solo', 'simulator', 'remarks', 'device_type',
            'device_id', 'atd_type', 'instrument_credit_eligible', 'launch_method',
            'hold', 'night_full_stop_count', 'operating_rule',
        }
        exported = portable_fields | set(EXTRA_FLIGHT_FIELDS)
        for field in Flight._meta.concrete_fields:
            if field.name in {
                'id', 'logbook_number', 'user', 'legacy_operating_rules', 'legacy_device_metadata',
                'night_landings_full_stop', 'route_airport_choices', 'route_data',
                'map_error', 'duplicate_error', 'app_markers', 'app_polylines',
            }:
                continue
            self.assertTrue(field.name in exported or field.attname in exported, field.name)

    def test_export_includes_flight_details_excludes_internal_data_and_other_users(self):
        flight = Flight.objects.create(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
            date=date(2026, 11, 20), duration=Decimal('1.5'), route='IAH-AUS',
            pilot_in_command=True, operating_rule='91', intercepting_tracking=True,
            legacy_operating_rules={'is_91': True})
        Flight.objects.filter(pk=flight.pk).update(legacy_operating_rules={'is_91': True})
        other = get_user_model().objects.create_user(username='private-export')
        other_aircraft = Aircraft.objects.create(user=other, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL')
        other_tail = TailNumber.objects.create(user=other, aircraft=other_aircraft, registration='N54321')
        Flight.objects.create(user=other, aircraft_type=other_aircraft, registration=other_tail,
            date=date(2026, 11, 20), duration=Decimal('2.0'), route='SEA-PDX',
            pilot_in_command=True, operating_rule='91')
        response = self.client.get(reverse('csv_download'))
        self.assertEqual(response.status_code, 200)
        records = list(csv.DictReader(io.StringIO(response.content.decode())))
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertTrue(set(EXPORT_ONLY_HEADERS) <= record.keys())
        self.assertNotIn('logbook number', record)
        for name in ('id', 'aircraft type id', 'registration id'):
            self.assertNotIn(name, record)
        self.assertNotIn('user id', record)
        self.assertEqual(record['intercepting tracking'], 'True')
        self.assertEqual(record['night full stops'], '')
        for name in ('legacy operating rules', 'legacy device metadata',
                     'night landings full stop', 'route airport choices', 'route data',
                     'map error', 'duplicate error', 'app markers', 'app polylines'):
            self.assertNotIn(name, record)
        self.assertNotIn(None, record)

    def test_query_count_does_not_grow_per_flight(self):
        for _ in range(3):
            Flight.objects.create(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
                date=date(2026, 11, 20), duration=Decimal('1.0'), route='IAH-AUS',
                pilot_in_command=True, operating_rule='91')
        from csv_app.views.exports import csv_download_view
        from django.test import RequestFactory
        request = RequestFactory().get('/')
        request.user = self.user
        with self.assertNumQueries(3):
            csv_download_view(request)
