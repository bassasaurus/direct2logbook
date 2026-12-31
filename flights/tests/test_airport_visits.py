from datetime import date
from types import SimpleNamespace
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from flights.airport_visits import airport_key, aggregate_visits, airport_visit_statistics
from flights.map_routes import flight_map_data, map_queryset
from flights.models import Aircraft, TailNumber, Flight, MapData
from flights.tests.factories import with_part_91_default


class AirportVisitCountingTests(SimpleTestCase):
    def test_only_matching_first_and_last_are_collapsed(self):
        airports = {letter: SimpleNamespace(pk=index) for index, letter in enumerate('ABC', 1)}
        targets = {airport_key(a) for a in airports.values()}
        for route, expected in [('ABA', {'A':1,'B':1}), ('ABACA', {'A':2,'B':1,'C':1}),
                                ('ABBCB', {'A':1,'B':3,'C':1}), ('A', {'A':1}),
                                ('AA', {'A':1}), ('AAA', {'A':2})]:
            with self.subTest(route=route):
                result = aggregate_visits([(date(2026,1,1), [airports[code] for code in route])], targets)
                self.assertEqual({code: result[airport_key(airports[code])]['total_visits'] for code in expected}, expected)

    def test_overnight_stopover_is_one_visit_and_repeated_trips_remain_separate(self):
        a, ogg, c = [SimpleNamespace(pk=i) for i in (1,2,3)]
        targets = {airport_key(a), airport_key(ogg), airport_key(c)}
        result = aggregate_visits([(date(2026,1,1),[a,ogg]), (date(2026,1,2),[ogg,a])], targets)
        self.assertEqual(result[airport_key(ogg)], {'first_visit':'2026-01-01', 'last_visit':'2026-01-02', 'total_visits':1})
        self.assertEqual(result[airport_key(a)]['total_visits'], 1)
        result = aggregate_visits([(date(2026,1,1),[a,ogg]), (date(2026,1,2),[ogg,c]),
                                  (date(2026,1,3),[c,ogg]), (date(2026,1,4),[ogg,a]),
                                  (date(2026,2,1),[a,ogg]), (date(2026,2,2),[ogg,a])], targets)
        self.assertEqual(result[airport_key(ogg)]['total_visits'], 3)
        self.assertEqual(result[airport_key(c)]['total_visits'], 1)
        self.assertEqual(result[airport_key(a)]['total_visits'], 2)

    def test_unresolved_or_disconnected_routes_do_not_merge_unrelated_visits(self):
        a, b, c = [SimpleNamespace(pk=i) for i in (1,2,3)]
        for between in ([], [c]):
            result = aggregate_visits([(date(2026,1,1),[a,b]), (date(2026,1,2),between),
                                      (date(2026,1,3),[b,a])], {airport_key(b)})
            self.assertEqual(result[airport_key(b)]['total_visits'], 2)

    def test_first_and_last_dates_are_chronological_and_same_day_flights_count_separately(self):
        a = SimpleNamespace(pk=1)
        key = airport_key(a)
        result = aggregate_visits([(date(2026,2,10), [a]), (date(2020,1,1), [a]),
                                   (date(2026,2,10), [a]), (None,[a]), (date(2026,1,1),[])], {key})[key]
        self.assertEqual(result, {'first_visit':'2020-01-01', 'last_visit':'2026-02-10', 'total_visits':3})

    def test_resolved_airport_identity_survives_code_aliases_and_unknowns_do_not_become_visits(self):
        first = SimpleNamespace(pk=1, icao='KAAA', iata='AAA')
        alias = SimpleNamespace(pk=1, icao='KAAA', iata='OTHER')
        key = airport_key(first)
        result = aggregate_visits([(date(2026,1,1), [None, first, alias, None])], {key})
        self.assertEqual(result[key]['total_visits'], 2)
        self.assertEqual(airport_key(first), airport_key(alias))


@override_settings(SECURE_SSL_REDIRECT=False)
class AirportVisitHistoryTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('airport-history'))
        self.other = with_part_91_default(get_user_model().objects.create_user('airport-history-other'))
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172')
        self.tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='N123A')
        self.a = MapData.objects.create(icao='KAAA', iata='AAA', name='Airport A', country='United States', latitude=10, longitude=20)
        self.b = MapData.objects.create(icao='KBBB', iata='BBB', name='Airport B', country='United States', latitude=30, longitude=40)

    def flight(self, day, user=None, route='KAAA-KBBB-KAAA'):
        user = user or self.user
        aircraft = self.aircraft if user == self.user else Aircraft.objects.create(user=user, aircraft_type='C172')
        tail = self.tail if user == self.user else TailNumber.objects.create(user=user, aircraft=aircraft, registration='N999Z')
        return Flight.objects.create(user=user, aircraft_type=aircraft, registration=tail, date=day,
                                     duration=1, route=route, pilot_in_command=True)

    def test_export_counts_only_first_visits_in_selection_once(self):
        self.flight(date(2025, 1, 1), route='KAAA-KAAA')
        self.flight(date(2024, 1, 1), user=self.other)
        first = self.flight(date(2026, 1, 1))
        repeat = self.flight(date(2026, 2, 1))
        stats = flight_map_data([repeat, first], user=self.user)['export_stats']
        self.assertEqual(stats['airports'], 2)
        self.assertEqual(stats['new_airports'], 1)
        self.assertEqual(flight_map_data([repeat], user=self.user)['export_stats']['new_airports'], 0)

    def test_history_uses_full_owner_logbook_excludes_simulators_and_future_and_streams_one_query(self):
        self.flight(date(2020,1,1))
        latest = self.flight(date(2026,1,15))
        self.flight(date(2026,1,15))
        sim = self.flight(date(2010,1,1))
        Flight.objects.filter(pk=sim.pk).update(simulator=True, operating_rule='', legacy_device_metadata=True)
        future = self.flight(date(2026,1,1))
        Flight.objects.filter(pk=future.pk).update(date=date(2099,1,1))
        self.flight(date(2000,1,1), user=self.other)
        with patch('django.utils.timezone.localdate', return_value=date(2026,12,2)), self.assertNumQueries(1):
            statistics = airport_visit_statistics(self.user, {airport_key(self.a), airport_key(self.b)})
        self.assertEqual(statistics[airport_key(self.a)], {'first_visit':'2020-01-01', 'last_visit':'2026-01-15', 'total_visits':3})
        self.assertEqual(statistics[airport_key(self.b)]['total_visits'], 3)
        with patch('django.utils.timezone.localdate', return_value=date(2026,12,2)):
            data = flight_map_data([latest], user=self.user)
        self.assertEqual(set(data['routes']), {str(latest.pk)})
        for feature in data['airports']['features']:
            self.assertEqual(feature['properties']['first_visit'], '2020-01-01')
            self.assertEqual(feature['properties']['total_visits'], 3)

    def test_database_orders_old_arrival_before_new_departure_even_if_imported_in_reverse(self):
        self.flight(date(2026,1,2), route='KBBB-KAAA')
        self.flight(date(2026,1,1), route='KAAA-KBBB')
        stats = airport_visit_statistics(self.user, {airport_key(self.b)})[airport_key(self.b)]
        self.assertEqual(stats, {'first_visit':'2026-01-01','last_visit':'2026-01-02','total_visits':1})

    def test_complete_archive_reuses_loaded_history_without_changing_map_output(self):
        self.flight(date(2026,1,2), route='KBBB-KAAA')
        self.flight(date(2026,1,1), route='KAAA-KBBB')
        self.flight(date(2000,1,1), user=self.other)
        flights = list(map_queryset(Flight.objects.filter(user=self.user).order_by('-date', 'pk')))
        expected = flight_map_data(flights, user=self.user)
        with self.assertNumQueries(0):
            actual = flight_map_data(flights, user=self.user, full_history=True)
        self.assertEqual(actual, expected)
        self.assertEqual(actual['airports']['features'][0]['properties']['total_visits'], 1)

    def test_reused_history_still_excludes_simulators_and_future_dates(self):
        self.flight(date(2026,1,1))
        sim = self.flight(date(2010,1,1))
        Flight.objects.filter(pk=sim.pk).update(simulator=True, operating_rule='', legacy_device_metadata=True)
        future = self.flight(date(2026,1,1))
        Flight.objects.filter(pk=future.pk).update(date=date(2099,1,1))
        flights = list(map_queryset(Flight.objects.filter(user=self.user)))
        with patch('django.utils.timezone.localdate', return_value=date(2026,12,2)):
            expected = flight_map_data(flights, user=self.user)
            with self.assertNumQueries(0):
                actual = flight_map_data(flights, user=self.user, full_history=True)
        self.assertEqual(actual, expected)
        for feature in actual['airports']['features']:
            self.assertEqual(feature['properties']['first_visit'], '2026-01-01')
            self.assertEqual(feature['properties']['total_visits'], 1)

    def test_reused_history_rejects_another_accounts_flights(self):
        foreign = self.flight(date(2026,1,1), user=self.other)
        with self.assertNumQueries(0), self.assertRaisesMessage(ValueError, 'requested account'):
            flight_map_data([foreign], user=self.user, full_history=True)

    def test_aircraft_map_groups_only_its_owners_aircraft_flights_by_tailnumber(self):
        first = self.flight(date(2026, 1, 1))
        second = self.flight(date(2026, 1, 2))
        other_tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='N456B')
        Flight.objects.filter(pk=second.pk).update(registration=other_tail)
        simulator = self.flight(date(2026, 1, 3))
        Flight.objects.filter(pk=simulator.pk).update(simulator=True, operating_rule='', legacy_device_metadata=True)
        self.flight(date(2026, 1, 4), user=self.other)
        self.client.force_login(self.user)
        response = self.client.get(reverse('aircraft_detail', args=[self.aircraft.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['flight_map']['groups'], {
            str(self.tail.pk): [str(first.pk)], str(other_tail.pk): [str(second.pk)],
        })
        self.assertContains(response, f'data-route-group="{self.tail.pk}"')
        self.assertContains(response, f'data-route-group="{other_tail.pk}"')
        self.assertContains(response, 'data-route-view="map" aria-pressed="true"')
        self.assertContains(response, 'data-route-view="globe" aria-pressed="false"')
        self.assertContains(response, 'id="route-globe" hidden')

    def test_active_map_pages_never_write_the_legacy_per_user_map_cache(self):
        from django.core.cache import cache
        self.flight(date(2026,1,1))
        latest = self.flight(date(2026,1,2))
        self.client.force_login(self.user)
        for url in (reverse('flight_detail', args=[latest.pk]), reverse('aircraft_detail', args=[self.aircraft.pk]),
                    reverse('flight_routes'), reverse('flight_by_year', args=[2026]),
                    reverse('flight_by_month', args=[2026, 'jan'])):
            with self.subTest(url=url), patch.object(cache, 'set', wraps=cache.set) as writes:
                self.assertEqual(self.client.get(url).status_code, 200)
                self.assertFalse(any(str(call.args[0]).startswith(('airports_', 'routes_'))
                                     for call in writes.call_args_list))

    def test_rendered_flight_detail_reuses_its_object_and_related_records(self):
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.test import RequestFactory
        from django.urls import resolve
        self.flight(date(2026,1,1))
        middle = self.flight(date(2026,1,2))
        self.flight(date(2026,1,3))
        url = reverse('flight_detail', args=[middle.pk])
        request = RequestFactory().get(url)
        request.user, request.session, request.resolver_match = self.user, {}, resolve(url)
        request._messages = FallbackStorage(request)
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as queries:
            response = request.resolver_match.func(request, **request.resolver_match.kwargs)
            response.render()
        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(len(queries), 12)

    def test_history_updates_after_route_edits_and_deletions_without_a_cached_counter(self):
        earlier = self.flight(date(2020,1,1))
        self.flight(date(2026,1,1))
        self.assertEqual(airport_visit_statistics(self.user, {airport_key(self.b)})[airport_key(self.b)]['total_visits'],2)
        earlier.route = 'KAAA'
        earlier.save()
        self.assertEqual(airport_visit_statistics(self.user, {airport_key(self.b)})[airport_key(self.b)]['first_visit'],'2026-01-01')
        earlier.delete()
        self.assertEqual(airport_visit_statistics(self.user, {airport_key(self.a)})[airport_key(self.a)]['total_visits'],1)
        with self.assertNumQueries(0):
            self.assertEqual(airport_visit_statistics(self.user, set()), {})

    def test_date_filtered_route_and_flight_detail_popups_both_show_lifetime_counts(self):
        self.flight(date(2020,1,1))
        latest = self.flight(date(2026,1,15))
        self.client.force_login(self.user)
        for url in (reverse('flight_by_year', args=[2026]), reverse('flight_detail', args=[latest.pk]),
                    reverse('aircraft_detail', args=[self.aircraft.pk]), reverse('tailnumber_detail', args=[self.tail.pk])):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code,200)
                features = response.context['flight_map']['airports']['features']
                self.assertTrue(features)
                self.assertEqual(features[0]['properties']['first_visit'], '2020-01-01')
                self.assertEqual(features[0]['properties']['last_visit'], '2026-01-15')
                self.assertEqual(features[0]['properties']['total_visits'], 2)
