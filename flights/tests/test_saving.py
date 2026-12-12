from datetime import date
from decimal import Decimal
from unittest.mock import patch
import csv
import io
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from flights.models import Aircraft, Approach, Flight, Holding, LogbookSequence, MapData
from flights.saving import create_flight, delete_flight, update_flight
from flights.tests.factories import with_part_91_default


class FlightSavingTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('flight_writer'))
        self.other = with_part_91_default(get_user_model().objects.create_user('other_writer'))
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172')
        self.tail = self.aircraft.tailnumber_set.create(user=self.user, registration='NTEST')
        self.values = dict(date=date(2026, 1, 1), aircraft_type=self.aircraft, registration=self.tail,
            route='IAH-MEM', duration=Decimal('1.5'), instrument=Decimal('0.2'), pilot_in_command=True)

    def create(self, **changes):
        return create_flight(user=self.user, values={**self.values, **changes},
            approaches=[{'approach_type': 'ILS', 'number': 1}], holding=[{'hold': False}])

    def test_creation_keeps_numbering_totals_and_holding_consistent(self):
        flight = create_flight(user=self.user, values={**self.values, 'hold': True},
            approaches=[{'approach_type': 'ILS', 'number': 2}])
        self.assertEqual(flight.logbook_number, 1)
        self.assertEqual(flight.approach_set.get().number, 2)
        self.assertTrue(flight.holding_set.get().hold)
        self.assertEqual(self.user.alltotal_set.get(total='All').total_time, Decimal('1.5'))

    def test_partial_update_merges_and_full_snapshot_replaces_approaches(self):
        flight = self.create()
        original = flight.approach_set.get()
        flight = update_flight(user=self.user, flight_id=flight.pk, values={'remarks': 'Changed'},
            approaches=[{'approach_type': 'LPV', 'number': 2}])
        self.assertEqual(flight.approach_set.count(), 2)
        self.assertTrue(flight.approach_set.filter(pk=original.pk).exists())
        flight = update_flight(user=self.user, flight_id=flight.pk,
            values={'instrument': None}, approaches=[], replace_approaches=True)
        self.assertFalse(flight.approach_set.exists())
        self.assertIsNone(flight.instrument)
        self.assertEqual(flight.remarks, 'Changed')

    def test_failed_replacement_restores_flight_approaches_holding_and_totals(self):
        flight = self.create()
        original = list(flight.approach_set.values())
        with patch.object(Holding, 'save', side_effect=RuntimeError('Test storage failure')):
            with self.assertRaises(RuntimeError):
                update_flight(user=self.user, flight_id=flight.pk,
                    values={'duration': Decimal('2.5'), 'hold': True},
                    approaches=[{'approach_type': 'LPV', 'number': 2}], replace_approaches=True,
                    holding=[{'id': flight.holding_set.get().pk, 'hold': True}])
        flight.refresh_from_db()
        self.assertEqual(flight.duration, Decimal('1.5'))
        self.assertFalse(flight.hold)
        self.assertFalse(flight.holding_set.get().hold)
        self.assertEqual(list(flight.approach_set.values()), original)
        self.assertEqual(self.user.alltotal_set.get(total='All').total_time, Decimal('1.5'))

    def test_failed_creation_does_not_consume_index(self):
        with patch.object(Approach, 'save', side_effect=RuntimeError('Test approach failure')):
            with self.assertRaises(RuntimeError):
                self.create()
        self.assertFalse(Flight.objects.exists())
        self.assertFalse(LogbookSequence.objects.filter(user=self.user).exists())
        self.assertEqual(self.create().logbook_number, 1)

    def test_owner_and_related_record_boundaries(self):
        flight = self.create()
        for operation in (update_flight, delete_flight):
            with self.subTest(operation=operation.__name__), self.assertRaises(Flight.DoesNotExist):
                kwargs = {'values': {'remarks': 'Wrong account'}} if operation is update_flight else {}
                operation(user=self.other, flight_id=flight.pk, **kwargs)
        with self.assertRaises(ValidationError):
            create_flight(user=self.other, values=self.values)
        sibling = self.create()
        with self.assertRaises(ValidationError):
            update_flight(user=self.user, flight_id=flight.pk, values={'remarks': 'Wrong approach'},
                deleted_approach_ids=[sibling.approach_set.get().pk])
        flight.refresh_from_db()
        self.assertNotEqual(flight.remarks, 'Wrong approach')

    def test_delete_recalculates_totals(self):
        flight = self.create()
        self.create()
        delete_flight(user=self.user, flight_id=flight.pk)
        self.assertFalse(Flight.objects.filter(pk=flight.pk).exists())
        self.assertEqual(self.user.alltotal_set.get(total='All').total_time, Decimal('1.5'))

    @override_settings(SECURE_SSL_REDIRECT=False)
    def test_web_api_and_csv_save_equivalent_records_and_totals(self):
        from csv_app.csv_import import csv_import
        from csv_app.validation import HEADERS
        for code in ('IAH', 'MCO'):
            MapData.objects.create(icao='K' + code, iata=code, name=code, country='United States')
        snapshots = []
        for mode in ('web', 'api', 'csv'):
            with self.subTest(mode=mode):
                user = with_part_91_default(get_user_model().objects.create_user('writer_' + mode))
                user.profile.free_access = True
                user.profile.save(update_fields=['free_access'])
                aircraft = Aircraft.objects.create(user=user, aircraft_type='C172')
                tail = aircraft.tailnumber_set.create(user=user, registration='NPARITY')
                data = {'date': '2026-01-01', 'aircraft_type': aircraft.pk, 'registration': tail.pk,
                    'route': 'IAH-MCO', 'duration': '1.5', 'instrument': '0.3', 'night': '0.2',
                    'pilot_in_command': True, 'cross_country': True, 'operating_rule': '91',
                    'landings_day': 1, 'landings_night': 0, 'remarks': 'Shared flight write'}
                if mode == 'web':
                    self.client.force_login(user)
                    response = self.client.post(reverse('flight_create'), {**data,
                        'approach_set-TOTAL_FORMS': '1', 'approach_set-INITIAL_FORMS': '0',
                        'approach_set-0-approach_type': 'ILS', 'approach_set-0-runway': '01',
                        'approach_set-0-number': '2', 'holding_set-TOTAL_FORMS': '1',
                        'holding_set-INITIAL_FORMS': '0', 'holding_set-0-hold': True})
                    self.assertEqual(response.status_code, 302)
                elif mode == 'api':
                    client = APIClient()
                    client.force_authenticate(user)
                    response = client.post('/api/flights/', {**data, 'date': '01/01/2026', 'aircraft_type': 'C172',
                        'registration': 'NPARITY', 'hold': True,
                        'approaches': [{'approach_type': 'ILS', 'number': 2, 'runway': '01'}]}, format='json')
                    self.assertEqual(response.status_code, 201, response.data)
                else:
                    stream = io.StringIO()
                    writer = csv.writer(stream)
                    writer.writerow(HEADERS + ['holding', 'approach types'])
                    writer.writerow(['2026-01-01', 'C172', 'NPARITY', 'IAH-MCO', '1.5', '1.5',
                        '0', '1.5', '0.2', '0.3', '2', '1', '0', '0', '0', '0', '0', '0',
                        'Shared flight write', 'Yes', 'ILS RWY 01'])
                    self.assertEqual(csv_import.run(SimpleNamespace(user=user), stream.getvalue()), 1)
                flight = Flight.objects.get(user=user)
                fields = ('date', 'route', 'duration', 'instrument', 'night', 'landings_day',
                    'landings_night', 'pilot_in_command', 'cross_country', 'hold', 'operating_rule', 'remarks')
                snapshots.append((tuple(getattr(flight, name) for name in fields),
                    list(flight.approach_set.values_list('approach_type', 'runway', 'number')),
                    list(flight.holding_set.values_list('hold', flat=True)),
                    user.alltotal_set.get(total='All').total_time))
        self.assertEqual(snapshots[0], snapshots[1])
        self.assertEqual(snapshots[0], snapshots[2])
