from datetime import date
from decimal import Decimal
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Event
from time import monotonic, sleep
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from flights import change_coordinator, signal_stat, signal_total, signal_extra
from flights.models import Aircraft, AircraftTotal, AllTotal, Flight, Imported, MapData, TailNumber
from flights.tests.factories import with_part_91_default


class FlightChangeCoordinatorTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('summary-coordinator'))
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172',
            aircraft_category='A', aircraft_class='SEL', piston=True, small=True)
        self.tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='NTEST')
        for code in ('IAH', 'MEM', 'AUS'):
            MapData.objects.create(icao='K' + code, iata=code, name=code, country='United States',
                latitude=30, longitude=-90)
        self.flight = Flight.objects.create(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
            date=date(2026, 1, 1), route='IAH-MEM', duration=Decimal('1.5'), pilot_in_command=True)

    def test_remarks_and_unchanged_full_save_skip_maps_and_summaries(self):
        with patch.object(change_coordinator, 'refresh_route') as route, \
                patch.object(change_coordinator, 'rebuild_flight_summaries') as rebuild, \
                CaptureQueriesContext(connection) as queries:
            self.flight.remarks = 'Changed remarks'
            self.flight.save(update_fields=['remarks'])
            self.flight.save()  # Decimal/date normalization must not invent changes.
        route.assert_not_called()
        rebuild.assert_not_called()
        self.assertFalse(any('SUM(' in row['sql'] for row in queries))

    def test_duration_refreshes_each_summary_once_and_only_affected_categories(self):
        unrelated = AllTotal.objects.create(user=self.user, total='AMEL', total_time=Decimal('99'))
        with patch.object(signal_stat, 'stat_update', wraps=signal_stat.stat_update) as stats, \
                patch.object(signal_total, 'total_all_update', wraps=signal_total.total_all_update) as totals, \
                patch.object(signal_extra, 'weight_update', wraps=signal_extra.weight_update) as weights, \
                patch.object(signal_extra, 'power_update', wraps=signal_extra.power_update) as power, \
                patch.object(signal_extra, 'regs_update', wraps=signal_extra.regs_update) as rules, \
                patch.object(signal_extra, 'endorsement_update', wraps=signal_extra.endorsement_update) as attributes:
            self.flight.duration = '2.0'
            self.flight.save(update_fields=['duration'])
        for calculation in (stats, totals, weights, power, rules, attributes):
            calculation.assert_called_once()
        self.assertEqual(totals.call_args.kwargs['categories'], {'All', 'ASEL'})
        unrelated.refresh_from_db()
        self.assertEqual(unrelated.total_time, Decimal('99'))
        self.assertEqual(AllTotal.objects.get(user=self.user, total='All').total_time, Decimal('2'))

    def test_date_only_refreshes_recency_without_attribute_or_map_work(self):
        with patch.object(change_coordinator, 'rebuild_flight_summaries',
                          wraps=change_coordinator.rebuild_flight_summaries) as rebuild:
            self.flight.date = date(2020, 1, 1)
            self.flight.save(update_fields=['date'])
        rebuild.assert_called_once()
        self.assertEqual(rebuild.call_args.kwargs['sections'], {'aircraft', 'categories'})
        total = AllTotal.objects.get(user=self.user, total='All')
        self.assertEqual(total.total_time, Decimal('1.5'))
        self.assertEqual(total.last_flown, date(2020, 1, 1))

    def test_changing_aircraft_rebuilds_old_and_new_category_once(self):
        other = Aircraft.objects.create(user=self.user, aircraft_type='BE58', aircraft_category='A', aircraft_class='MEL')
        tail = TailNumber.objects.create(user=self.user, aircraft=other, registration='NNEW')
        with patch.object(signal_total, 'total_all_update', wraps=signal_total.total_all_update) as totals:
            self.flight.aircraft_type, self.flight.registration = other, tail
            self.flight.save(update_fields=['aircraft_type', 'registration'])
        totals.assert_called_once()
        self.assertEqual(totals.call_args.kwargs['categories'], {'All', 'ASEL', 'AMEL'})
        self.assertEqual(AllTotal.objects.get(user=self.user, total='ASEL').total_time, 0)
        self.assertEqual(AllTotal.objects.get(user=self.user, total='AMEL').total_time, Decimal('1.5'))
        self.assertFalse(AircraftTotal.objects.filter(user=self.user, aircraft_type='C172').exists())
        self.assertEqual(AircraftTotal.objects.get(user=self.user, aircraft_type='BE58').total_time, Decimal('1.5'))

    def test_route_resolves_once_writes_derived_fields_together_and_skips_totals(self):
        from flights.airport_resolution import resolve_route
        with patch('flights.airport_resolution.resolve_route', wraps=resolve_route) as resolve, \
                patch.object(change_coordinator, 'rebuild_flight_summaries') as rebuild, \
                CaptureQueriesContext(connection) as queries:
            self.flight.route = 'IAH-AUS'
            self.flight.save(update_fields=['route'])
        resolve.assert_called_once()
        rebuild.assert_not_called()
        updates = [row['sql'] for row in queries if row['sql'].startswith('UPDATE "flights_flight"')]
        self.assertEqual(len(updates), 2)  # Source update plus one combined derived update.
        self.flight.refresh_from_db()
        self.assertEqual([row.iata for row in self.flight.route_data], ['IAH', 'AUS'])
        self.assertEqual([row['iata'] for row in self.flight.app_markers], ['IAH', 'AUS'])
        self.assertFalse(self.flight.map_error or self.flight.duplicate_error)

    def test_unsaved_classification_and_preferences_do_not_affect_summaries(self):
        self.aircraft.aircraft_class = 'MEL'  # Not included in update_fields.
        with patch.object(change_coordinator, 'rebuild_flight_summaries') as rebuild:
            self.aircraft.default_crew_role = 'SIC'
            self.aircraft.save(update_fields=['default_crew_role'])
            self.tail.registration = 'NRENAMED'
            self.tail.save(update_fields=['registration'])
        rebuild.assert_not_called()
        self.assertEqual(AllTotal.objects.get(user=self.user, total='ASEL').total_time, Decimal('1.5'))

    def test_classification_refreshes_old_and_new_scopes_without_rebuilding_all(self):
        with patch.object(signal_total, 'total_all_update', wraps=signal_total.total_all_update) as totals:
            self.aircraft.aircraft_category, self.aircraft.aircraft_class = 'R', 'HELO'
            self.aircraft.save(update_fields=['aircraft_category', 'aircraft_class'])
        totals.assert_called_once()
        self.assertEqual(totals.call_args.kwargs['categories'], {'ASEL', 'HELO'})
        self.assertEqual(AllTotal.objects.get(user=self.user, total='ASEL').total_time, 0)
        self.assertEqual(AllTotal.objects.get(user=self.user, total='HELO').total_time, Decimal('1.5'))
        self.assertEqual(AllTotal.objects.get(user=self.user, total='All').total_time, Decimal('1.5'))

    def test_direct_aircraft_save_and_rename_rollback_when_rebuild_fails(self):
        self.aircraft.aircraft_type = 'RENAMED'
        with patch.object(signal_stat, 'stat_update', side_effect=RuntimeError('Test rebuild failure')):
            with self.assertRaises(RuntimeError):
                self.aircraft.save(update_fields=['aircraft_type'])
        self.aircraft.refresh_from_db()
        self.assertEqual(self.aircraft.aircraft_type, 'C172')
        self.assertTrue(AircraftTotal.objects.filter(user=self.user, aircraft_type='C172').exists())

    def test_rebuild_removes_stale_rename_without_double_counting_or_crossing_accounts(self):
        from flights.summary_batch import rebuild_flight_summaries

        stale = AircraftTotal.objects.create(user=self.user, aircraft_type='737', total_time='279.6')
        other = with_part_91_default(get_user_model().objects.create_user('other-summary-owner'))
        other_aircraft = Aircraft.objects.create(user=other, aircraft_type='737')
        other_total = AircraftTotal.objects.create(user=other, aircraft_type='737', total_time='236.2')
        # A real same-account aircraft is retained even when rebuilding another type.
        retained_aircraft = Aircraft.objects.create(user=self.user, aircraft_type='BE58')
        retained_total = AircraftTotal.objects.create(user=self.user, aircraft_type='BE58', total_time='99')
        flights_before = list(Flight.objects.values())
        balances_before = list(Imported.objects.values())
        for _ in range(2):  # Maintenance and retry must be idempotent.
            rebuild_flight_summaries(self.user, {self.aircraft.pk}, sections={'aircraft'})
        self.assertFalse(AircraftTotal.objects.filter(pk=stale.pk).exists())
        self.assertEqual(AircraftTotal.objects.get(user=self.user, aircraft_type='C172').total_time, Decimal('1.5'))
        other_total.refresh_from_db()
        retained_total.refresh_from_db()
        self.assertEqual(other_total.total_time, Decimal('236.2'))
        self.assertEqual(retained_total.total_time, Decimal('99'))
        self.assertTrue(Aircraft.objects.filter(pk=other_aircraft.pk).exists())
        self.assertTrue(Aircraft.objects.filter(pk=retained_aircraft.pk).exists())
        self.assertEqual(list(Flight.objects.values()), flights_before)
        self.assertEqual(list(Imported.objects.values()), balances_before)

    def test_duration_update_removes_old_summary_and_cleanup_rolls_back_on_failure(self):
        stale = AircraftTotal.objects.create(user=self.user, aircraft_type='OLD', total_time='99')
        self.flight.duration = '2.0'
        with patch.object(signal_stat, 'stat_update', side_effect=RuntimeError('Test rebuild failure')):
            with self.assertRaises(RuntimeError):
                self.flight.save(update_fields=['duration'])
        self.assertTrue(AircraftTotal.objects.filter(pk=stale.pk).exists())
        self.flight.refresh_from_db()
        self.assertEqual(self.flight.duration, Decimal('1.5'))
        self.flight.duration = '2.0'
        self.flight.save(update_fields=['duration'])
        self.assertFalse(AircraftTotal.objects.filter(pk=stale.pk).exists())
        self.assertEqual(AircraftTotal.objects.get(user=self.user, aircraft_type='C172').total_time, Decimal('2.0'))

    def test_direct_balance_save_rolls_back_source_and_summaries(self):
        balance = Imported.objects.create(user=self.user, aircraft_type=self.aircraft, total_time='10', pilot_in_command='10')
        balance.pilot_in_command = '5'
        with patch.object(signal_extra, 'power_update', side_effect=RuntimeError('Test rebuild failure')):
            with self.assertRaises(RuntimeError):
                balance.save(update_fields=['pilot_in_command'])
        balance.refresh_from_db()
        self.assertEqual(balance.pilot_in_command, Decimal('10'))
        self.assertEqual(AllTotal.objects.get(user=self.user, total='All').pilot_in_command, Decimal('11.5'))

    def test_aircraft_cascade_rebuilds_once_after_all_children_are_removed(self):
        Flight.objects.create(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
            date=date(2026, 1, 2), route='IAH-MEM', duration='1.0')
        Imported.objects.create(user=self.user, aircraft_type=self.aircraft, total_time='10')
        with patch.object(change_coordinator, 'rebuild_flight_summaries',
                          wraps=change_coordinator.rebuild_flight_summaries) as rebuild:
            self.aircraft.delete()
        rebuild.assert_called_once()
        self.assertFalse(Flight.objects.filter(user=self.user).exists())
        self.assertFalse(AircraftTotal.objects.filter(user=self.user).exists())
        self.assertEqual(AllTotal.objects.get(user=self.user, total='All').total_time, 0)

    def test_account_deletion_does_not_rebuild_deleted_summaries(self):
        with patch.object(change_coordinator, 'rebuild_flight_summaries') as rebuild:
            self.user.delete()
        rebuild.assert_not_called()

    def test_full_maintenance_rebuild_handles_unclassified_aircraft_and_repairs_all_scopes(self):
        from flights.summary_batch import rebuild_flight_summaries
        unknown = Aircraft.objects.create(user=self.user, aircraft_type='UNCLASSIFIED')
        tail = TailNumber.objects.create(user=self.user, aircraft=unknown, registration='NUNKNOWN')
        Flight.objects.bulk_create([Flight(user=self.user, aircraft_type=unknown, registration=tail,
            date=date(2026, 1, 1), route='IAH-MEM', duration='2.0')])
        AllTotal.objects.create(user=self.user, total='AMEL', total_time='99')
        rebuild_flight_summaries(self.user, {unknown.pk})
        self.assertEqual(AllTotal.objects.get(user=self.user, total='All').total_time, Decimal('3.5'))
        self.assertEqual(AllTotal.objects.get(user=self.user, total='AMEL').total_time, 0)
        self.assertEqual(AircraftTotal.objects.get(user=self.user, aircraft_type='UNCLASSIFIED').total_time, Decimal('2'))


@skipUnless(connection.vendor == 'postgresql', 'Requires PostgreSQL row locks')
class SummaryCoordinatorConcurrencyTests(TransactionTestCase):
    setUp = FlightChangeCoordinatorTests.setUp

    def test_concurrent_direct_model_saves_do_not_lose_either_flights_totals(self):
        other = Flight.objects.create(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
            date=date(2026, 1, 2), route='IAH-MEM', duration='1.0')
        held, release = Event(), Event()
        writer_pid = Queue()

        def edit(pk, duration, first=False):
            close_old_connections()
            try:
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute("SET LOCAL statement_timeout='15s'")
                        if not first:
                            cursor.execute('SELECT pg_backend_pid()')
                            writer_pid.put(cursor.fetchone()[0])
                    flight = Flight.objects.get(pk=pk)
                    flight.duration = duration
                    flight.save(update_fields=['duration'])
                    if first:
                        held.set()
                        if not release.wait(12):
                            raise RuntimeError('Test release timed out')
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(edit, self.flight.pk, '2.0', True)
            try:
                self.assertTrue(held.wait(8))
                second = workers.submit(edit, other.pk, '3.0')
                pid = writer_pid.get(timeout=8)
                deadline = monotonic() + 8
                while monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute('SELECT cardinality(pg_blocking_pids(%s))', [pid])
                        if cursor.fetchone()[0]:
                            break
                    sleep(.01)
                else:
                    self.fail('Expected a genuine account-lock wait.')
            finally:
                release.set()
            first.result(timeout=20)
            second.result(timeout=20)
        self.assertEqual(AllTotal.objects.get(user=self.user, total='All').total_time, Decimal('5'))
        self.assertEqual(AircraftTotal.objects.get(user=self.user, aircraft_type='C172').total_time, Decimal('5'))
