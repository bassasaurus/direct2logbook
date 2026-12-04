from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from threading import Barrier, Lock
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from flights.models import Aircraft, Flight, AircraftTotal, TailNumber, AllTotal
from flights.rolling_stats import ensure_current_rolling_stats, refresh_rolling_stats, rolling_values
from flights.tests.factories import with_part_91_default


class FreshnessFixtures:
    day = date(2025, 1, 1)

    def seed(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('fresh-owner'))
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL')
        tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='N123A')
        self.flight = Flight.objects.bulk_create([Flight(user=self.user, aircraft_type=self.aircraft,
            registration=tail, route='IAH-MCO', date=self.day-timedelta(days=31), duration='2.5', pilot_in_command=True)])[0]
        self.stat = AircraftTotal.objects.create(user=self.user, aircraft_type='C172', total_time=100, pilot_in_command=75)
        self.total = AllTotal.objects.get(user=self.user, total='All')
        for model in (AircraftTotal, AllTotal):
            model.objects.filter(user=self.user).update(total_time=100, pilot_in_command=75,
                last_30=99, last_60=99, rolling_as_of=self.day-timedelta(days=1))


@override_settings(SECURE_SSL_REDIRECT=False)
class RollingFreshnessTests(FreshnessFixtures, TestCase):
    def setUp(self):
        self.seed()

    def test_fallback_updates_only_owned_derived_windows_and_stamps_completion(self):
        other = with_part_91_default(get_user_model().objects.create_user('other-freshness'))
        private = AircraftTotal.objects.create(user=other, aircraft_type='PRIVATE', last_30=999)
        result = ensure_current_rolling_stats(self.user, self.day)
        self.assertEqual((result['stats'], result['totals']), (1, 1))
        for row in (self.stat, self.total):
            row.refresh_from_db()
            self.assertEqual(row.last_30, 0)
            self.assertEqual(row.last_60, Decimal('2.5'))
            self.assertEqual(row.total_time, 100)
            self.assertEqual(row.pilot_in_command, 75)
            self.assertEqual(row.rolling_as_of, self.day)
        private.refresh_from_db()
        self.assertEqual(private.last_30, 999)
        self.assertIsNone(private.rolling_as_of)

    def test_fresh_rows_and_unsupported_historical_totals_require_only_one_check(self):
        for model in (AircraftTotal, AllTotal):
            model.objects.filter(user=self.user).update(rolling_as_of=self.day)
        legacy = AllTotal.objects.create(user=self.user, total='Unknown Legacy', last_30=77)
        with patch('flights.rolling_stats.rolling_values', side_effect=AssertionError('fresh rows recalculated')):
            with self.assertNumQueries(1):
                result = ensure_current_rolling_stats(self.user, self.day)
        self.assertEqual((result['stats'], result['totals']), (0, 0))
        legacy.refresh_from_db()
        self.assertEqual(legacy.last_30, 77)
        self.assertIsNone(legacy.rolling_as_of)

    def test_older_worker_cannot_overwrite_a_newer_completed_day(self):
        ensure_current_rolling_stats(self.user, self.day)
        with patch('flights.rolling_stats.rolling_values', side_effect=AssertionError('newer results overwritten')):
            result = refresh_rolling_stats(self.day-timedelta(days=1), user_id=self.user.pk, stale_only=True)
        self.assertEqual((result['stats'], result['totals']), (0, 0))
        self.stat.refresh_from_db()
        self.assertEqual(self.stat.rolling_as_of, self.day)

    def test_daily_worker_skips_rows_already_refreshed_on_home(self):
        ensure_current_rolling_stats(self.user, self.day)
        with patch('flights.rolling_stats.rolling_values', side_effect=AssertionError('duplicate calculation')):
            result = refresh_rolling_stats(self.day, stale_only=True)
        self.assertEqual((result['stats'], result['totals']), (0, 0))

    def test_partial_failure_rolls_back_both_values_and_completion_stamps(self):
        with patch('flights.rolling_stats.rolling_values', side_effect=[rolling_values(
                Flight.objects.filter(user=self.user), self.user.imported_set.all(), self.day), RuntimeError('interrupted')]):
            with self.assertRaises(RuntimeError):
                ensure_current_rolling_stats(self.user, self.day)
        for row in (self.stat, self.total):
            row.refresh_from_db()
            self.assertEqual(row.last_30, 99)
            self.assertEqual(row.rolling_as_of, self.day-timedelta(days=1))
        self.assertEqual(ensure_current_rolling_stats(self.user, self.day)['stats'], 1)

    def test_home_refresh_catches_up_once_when_cron_has_not_run(self):
        self.client.force_login(self.user)
        with patch('flights.rolling_stats.timezone.localdate', return_value=self.day):
            response = self.client.get('/home/')
            self.assertEqual(response.status_code, 200)
            self.stat.refresh_from_db()
            self.assertEqual(self.stat.rolling_as_of, self.day)
            with patch('flights.rolling_stats.rolling_values', side_effect=AssertionError('repeated Home recalculation')):
                self.assertEqual(self.client.get('/home/').status_code, 200)

    def test_mobile_snapshot_uses_the_same_server_fallback_without_changing_schema(self):
        client = APIClient(); client.force_authenticate(self.user)
        with patch('flights.rolling_stats.timezone.localdate', return_value=self.day):
            response = client.get('/api/mobile/stats/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['aircraft'][0]['last_30'], '0.0')
        self.assertEqual(response.data['schema_version'], 1)
        self.assertNotIn('rolling_as_of', response.data['aircraft'][0])

    def test_force_command_can_recalculate_an_already_current_row(self):
        ensure_current_rolling_stats(self.user, self.day)
        AircraftTotal.objects.filter(pk=self.stat.pk).update(last_30=99)
        with patch('flights.rolling_stats.timezone.localdate', return_value=self.day):
            from io import StringIO
            call_command('refresh_rolling_stats', '--force', '--user-id', str(self.user.pk), stdout=StringIO())
        self.stat.refresh_from_db()
        self.assertEqual(self.stat.last_30, 0)

    def test_saved_flights_stamp_the_summary_date_too(self):
        with patch('flights.rolling_stats.timezone.localdate', return_value=self.day):
            self.flight.save()
        for row in (self.stat, self.total):
            row.refresh_from_db()
            self.assertEqual(row.rolling_as_of, self.day)

    def test_unstamped_rows_are_stale_and_new_day_ages_values_out(self):
        AircraftTotal.objects.filter(pk=self.stat.pk).update(rolling_as_of=None)
        AllTotal.objects.filter(pk=self.total.pk).update(rolling_as_of=self.day)
        result = ensure_current_rolling_stats(self.user, self.day)
        self.assertEqual((result['stats'], result['totals']), (1, 0))
        tomorrow = self.day+timedelta(days=1)
        self.assertEqual(ensure_current_rolling_stats(self.user, tomorrow)['totals'], 1)


class ConcurrentRollingFreshnessTests(FreshnessFixtures, TransactionTestCase):
    def setUp(self):
        self.seed()

    def test_worker_and_home_request_serialize_and_calculate_each_stale_row_once(self):
        gate, lock, calls = Barrier(2), Lock(), []
        original = rolling_values
        def counted(*args, **kwargs):
            with lock:
                calls.append(True)
            return original(*args, **kwargs)
        def refresh(worker):
            close_old_connections()
            try:
                gate.wait(timeout=10)
                return refresh_rolling_stats(self.day, user_id=self.user.pk, stale_only=True) if worker else ensure_current_rolling_stats(self.user, self.day)
            finally:
                connection.close()
        with patch('flights.rolling_stats.rolling_values', side_effect=counted):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(refresh, value) for value in (True, False)]
                results = [future.result(timeout=20) for future in futures]
        self.assertEqual(sum(row['stats'] for row in results), 1)
        self.assertEqual(sum(row['totals'] for row in results), 1)
        self.assertEqual(len(calls), 2)
