from flights.tests.factories import with_part_91_default
from datetime import date
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase, override_settings
from django.urls import reverse

from flights.map_routes import flight_map_data
from flights.models import Flight, Aircraft, TailNumber, MapData


class FlightMapDataTests(SimpleTestCase):
    def test_export_stats_only_count_selected_flights_and_merge_connected_visits(self):
        a = SimpleNamespace(pk=1, latitude=10, longitude=20, country='US')
        b = SimpleNamespace(pk=2, latitude=30, longitude=40, country='CA')
        plane = SimpleNamespace(aircraft_type='C172')
        def flight(pk, route, airports, duration, sim=False):
            return SimpleNamespace(pk=pk, date=date(2026, 1, pk), route=route, route_data=airports,
                                   duration=duration, aircraft_type=plane, simulator=sim)
        stats = flight_map_data([flight(2, 'BBB-AAA', [b, a], 3), flight(1, 'AAA-BBB', [a, b], 2),
                                 flight(3, 'AAA', [a], 8, True)])['export_stats']
        self.assertEqual(stats['top'], [('AAA', 1), ('BBB', 1)])
        self.assertEqual(stats['fleet'], [('C172', 5.0)])
        self.assertEqual(stats['countries'], 2)
        self.assertEqual(stats['average'], 2.5)
        self.assertEqual(stats['longest']['route'], ['AAA', 'BBB'])  # Earlier of two equal distances.
        self.assertEqual(stats['flights'], 2)

    def test_longest_single_leg_excludes_local_and_multi_stop_records_only_from_highlight(self):
        a = SimpleNamespace(pk=1, latitude=10, longitude=20)
        b = SimpleNamespace(pk=2, latitude=30, longitude=40)
        plane = SimpleNamespace(aircraft_type='C172')

        def flight(pk, route, airports, hours):
            return SimpleNamespace(pk=pk, date=date(2026, 1, pk), route=route, route_data=airports,
                                   duration=hours, aircraft_type=plane)

        rows = [flight(1, 'AAA-BBB-AAA', [a, b, a], 8), flight(2, 'AAA-AAA', [a, a], 7),
                flight(3, 'AAA', [a], 6)]
        self.assertIsNone(flight_map_data(rows)['export_stats']['longest'])
        c = SimpleNamespace(pk=3, latitude=11, longitude=21)
        rows.extend([flight(4, 'AAA-CCC', [a, c], 4), flight(5, 'BBB-AAA', [b, a], 2)])
        stats = flight_map_data(rows)['export_stats']
        self.assertEqual(stats['longest']['route'], ['BBB', 'AAA'])
        self.assertEqual(stats['longest']['hours'], 2)
        self.assertEqual(stats['flights'], 5)
        self.assertEqual(stats['hours'], 27)

    def test_keeps_independent_routes_and_deduplicates_only_consecutive_points(self):
        a = SimpleNamespace(pk=1, latitude=10, longitude=20)
        b = SimpleNamespace(pk=2, latitude=30, longitude=40)
        c = SimpleNamespace(pk=3, latitude=50, longitude=60)
        data = flight_map_data([
            SimpleNamespace(pk=10, route_data=[a, a, b, a]),
            SimpleNamespace(pk=11, route_data=[b, c]),
        ])
        self.assertEqual(data['routes']['10'], [[10, 20], [30, 40], [10, 20]])
        self.assertEqual(data['routes']['11'], [[30, 40], [50, 60]])
        self.assertEqual(len(data['airports']['features']), 3)
        self.assertEqual(data['airports']['features'][0]['geometry']['coordinates'], [20, 10])

    def test_simulators_are_not_routes_or_unresolved_flights(self):
        airport = SimpleNamespace(pk=1, latitude=10, longitude=20)
        data = flight_map_data([SimpleNamespace(pk=99, simulator=True, route_data=[airport])])
        self.assertEqual(data['routes'], {})
        self.assertEqual(data['airports']['features'], [])
        self.assertEqual(data['mileage'], {'total_nm': 0.0, 'unavailable': 0, 'distances': {}})

    def test_missing_and_invalid_coordinates_are_safe(self):
        invalid = [None, SimpleNamespace(latitude=None, longitude=20),
                   SimpleNamespace(latitude=float('nan'), longitude=20),
                   SimpleNamespace(latitude=95, longitude=20)]
        data = flight_map_data([SimpleNamespace(pk=10, route_data=invalid),
                                SimpleNamespace(pk=11, route_data=None)])
        self.assertEqual(data['routes'], {'10': [], '11': []})
        self.assertEqual(data['airports']['features'], [])


@override_settings(SECURE_SSL_REDIRECT=False)
class MonthlyMapOwnershipTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user(username='monthly_map'))
        self.other = with_part_91_default(get_user_model().objects.create_user(username='monthly_map_other'))
        self.user.profile.active = True
        self.user.profile.expired = False
        self.user.profile.save()
        self.client.force_login(self.user)
        self.a = MapData.objects.create(country='United States', icao='KAAA', iata='AAA', latitude=10, longitude=20)
        self.b = MapData.objects.create(country='United States', icao='KBBB', iata='BBB', latitude=30, longitude=40)

    def flight(self, user, day):
        aircraft, _ = Aircraft.objects.get_or_create(user=user, aircraft_type='C172')
        registration, _ = TailNumber.objects.get_or_create(user=user, registration='N726T', defaults={'aircraft': aircraft})
        return Flight.objects.create(user=user, date=day, aircraft_type=aircraft,
                                      registration=registration, route='KAAA-KBBB', duration=1)

    def test_all_routes_link_precedes_latest_year_on_every_archive(self):
        newest = self.flight(self.user, date(2025, 1, 15))
        older = self.flight(self.user, date(2024, 1, 15))
        all_url = reverse('flight_routes')
        year_url = reverse('flight_by_year', args=[2025])
        for url in [all_url, year_url, reverse('flight_by_month', args=[2025, 'jan']),
                    reverse('flight_by_day', args=[2025, 'jan', 15])]:
            with self.subTest(url=url):
                response = self.client.get(url)
                nav = response.content.decode().split('aria-label="Flight years"', 1)[1].split('<hr>', 1)[0]
                self.assertIn('>All</a>', nav)
                self.assertLess(nav.index('>All</a>'), nav.index('>2025</a>'))
                self.assertIn(f'href="{all_url}"', nav)
                if url == all_url:
                    self.assertIn('aria-current="page">All</a>', nav)
                    self.assertEqual(set(response.context['flight_map']['routes']), {str(newest.pk), str(older.pk)})

    def test_simulators_are_excluded_from_every_route_archive(self):
        real = self.flight(self.user, date(2025, 1, 15))
        sim = self.flight(self.user, date(2025, 1, 15))
        Flight.objects.filter(pk=sim.pk).update(simulator=True, operating_rule='', legacy_device_metadata=True)
        sim_only = self.flight(self.user, date(2024, 2, 10))
        Flight.objects.filter(pk=sim_only.pk).update(simulator=True, operating_rule='', legacy_device_metadata=True)
        for url in [reverse('flight_routes'), reverse('flight_by_year', args=[2025]),
                    reverse('flight_by_month', args=[2025, 'jan']),
                    reverse('flight_by_day', args=[2025, 'jan', 15])]:
            with self.subTest(url=url):
                response = self.client.get(url)
                data = response.context['flight_map']
                self.assertEqual(set(data['routes']), {str(real.pk)})
                self.assertContains(response, 'aria-label="Route map view"')
                self.assertContains(response, 'data-route-view="globe"')
                label = 'January 2025 – December 2025' if url == reverse('flight_routes') else (
                    'January – December 2025' if url == reverse('flight_by_year', args=[2025]) else (
                        'January, 2025' if url == reverse('flight_by_month', args=[2025, 'jan']) else 'January 15th, 2025'))
                self.assertContains(response, f'data-map-share-range="{label}"')
                self.assertEqual(data['mileage']['unavailable'], 0)
                self.assertNotContains(response, f'data-flight-id="{sim.pk}"')
                self.assertEqual(list(response.context['years']), [date(2025, 1, 1)])

    def test_mileage_overlay_totals_follow_owner_and_date_filters(self):
        first = self.flight(self.user, date(2025, 1, 15))
        self.flight(self.user, date(2025, 1, 16))
        self.flight(self.user, date(2025, 2, 15))
        self.flight(self.user, date(2024, 1, 15))
        self.flight(self.other, date(2025, 1, 15))
        unresolved = self.flight(self.user, date(2025, 1, 15))
        unresolved.route = 'UNKNOWN-KBBB'
        unresolved.save()
        for url, count in [(reverse('flight_routes'), 4),
                           (reverse('flight_by_year', args=[2025]), 3),
                           (reverse('flight_by_month', args=[2025, 'jan']), 2),
                           (reverse('flight_by_day', args=[2025, 'jan', 15]), 1)]:
            with self.subTest(url=url):
                response = self.client.get(url)
                mileage = response.context['flight_map']['mileage']
                self.assertEqual(mileage['total_nm'], round(first.distance_nm * count, 1))
                self.assertEqual(mileage['unavailable'], 1)
                self.assertContains(response, 'id="route-mileage-value"')

    def test_monthly_map_contains_only_visible_owned_flights(self):
        current = self.flight(self.user, date(2025, 1, 15))
        foreign = self.flight(self.other, date(2025, 1, 15))
        other_month = self.flight(self.user, date(2025, 2, 15))
        response = self.client.get(reverse('flight_by_month', kwargs={'year': 2025, 'month': 'jan'}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.context['flight_map']['routes']), {str(current.pk)})
        self.assertContains(response, f'data-flight-id="{current.pk}"')
        self.assertNotContains(response, f'data-flight-id="{foreign.pk}"')
        self.assertNotContains(response, f'data-flight-id="{other_month.pk}"')
        self.assertContains(response, 'id="flight-map-data"')
        self.assertContains(response, 'flight_route_highlight.js')
        self.assertNotContains(response, f'/flights/geojson/routes/{self.user.pk}/')
        self.assertEqual(response.context['flight_map']['routes'][str(current.pk)], [[10, 20], [30, 40]])

    def test_tailnumber_map_highlights_only_its_owned_flights(self):
        current = self.flight(self.user, date(2025, 1, 15))
        foreign = self.flight(self.other, date(2025, 1, 15))
        other_aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C182')
        other_tail = TailNumber.objects.create(user=self.user, aircraft=other_aircraft, registration='N727T')
        other_flight = self.flight(self.user, date(2025, 2, 15))
        Flight.objects.filter(pk=other_flight.pk).update(registration=other_tail, aircraft_type=other_aircraft)
        response = self.client.get(reverse('tailnumber_detail', args=[current.registration_id]))
        self.assertContains(response, 'data-route-view="map" aria-pressed="true"')
        self.assertContains(response, 'data-route-view="globe" aria-pressed="false"')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.context['flight_map']['routes']), {str(current.pk)})
        self.assertContains(response, f'data-flight-id="{current.pk}"')
        self.assertNotContains(response, f'data-flight-id="{foreign.pk}"')
        self.assertNotContains(response, f'data-flight-id="{other_flight.pk}"')
        self.assertContains(response, 'flight_route_highlight.js')
        self.assertContains(response, 'id="flight-map-data"')

    def test_archive_year_groups_contain_only_owned_dated_flights(self):
        current = self.flight(self.user, date(2025, 1, 15))
        older = self.flight(self.user, date(2024, 2, 15))
        self.flight(self.other, date(2025, 1, 15))
        response = self.client.get(reverse('flight_routes'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['flight_map']['groups'], {
            '2025': [str(current.pk)], '2024': [str(older.pk)],
        })
        self.assertEqual(set(response.context['flight_map']['routes']), {str(current.pk), str(older.pk)})
        self.assertContains(response, 'data-route-group="2025"')
        self.assertContains(response, 'flight_route_highlight.js')

    def test_year_map_groups_routes_by_month(self):
        january = self.flight(self.user, date(2025, 1, 15))
        february = self.flight(self.user, date(2025, 2, 15))
        self.flight(self.user, date(2024, 1, 15))
        self.flight(self.other, date(2025, 1, 15))
        response = self.client.get(reverse('flight_by_year', kwargs={'year': 2025}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['flight_map']['groups'], {
            '01': [str(january.pk)], '02': [str(february.pk)],
        })
        self.assertEqual(set(response.context['flight_map']['routes']), {str(january.pk), str(february.pk)})
        self.assertContains(response, 'data-route-group="01"')
        self.assertContains(response, 'data-route-group="02"')
        self.assertContains(response, 'flight_route_highlight.js')

    def test_year_flight_list_groups_owned_flights_chronologically_without_deferred_registrations(self):
        february = self.flight(self.user, date(2025, 2, 15))
        january = self.flight(self.user, date(2025, 1, 15))
        foreign = self.flight(self.other, date(2025, 1, 15))
        other_year = self.flight(self.user, date(2024, 1, 15))
        response = self.client.get(reverse('flight_by_year', args=[2025]))
        self.assertContains(response, 'aria-label="Flights this year"')
        self.assertContains(response, 'data-route-group="01"', count=1)
        self.assertContains(response, '<hr>', count=1)
        self.assertContains(response, '<details class="route-month border-bottom" aria-label="January 2025 flights">')
        self.assertContains(response, '<details class="route-month border-bottom" aria-label="February 2025 flights">')
        self.assertContains(response, reverse('flight_by_month', args=[2025, 'jan']))
        self.assertEqual(response.context['year_flights'], [january, february])
        content = response.content.decode()
        self.assertLess(content.index(f'data-flight-id="{january.pk}"'), content.index(f'data-flight-id="{february.pk}"'))
        for flight in (foreign, other_year):
            self.assertNotContains(response, f'data-flight-id="{flight.pk}"')
        with self.assertNumQueries(0):
            self.assertEqual([str(f.registration) for f in response.context['year_flights']], ['N726T', 'N726T'])

    def test_dividers_surround_same_day_groups_without_separating_their_flights(self):
        same_day = [self.flight(self.user, date(2025, 1, 15)) for _ in range(3)]
        self.flight(self.user, date(2025, 1, 16))
        self.flight(self.user, date(2025, 2, 1))
        for url in [reverse('flight_by_year', args=[2025]),
                    reverse('flight_by_month', args=[2025, 'jan']),
                    reverse('flight_by_day', args=[2025, 'jan', 15])]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, '<hr class="my-1 route-flight-group-divider">', count=2)
                content = response.content.decode()
                divider_start = content.index('<hr class="my-1 route-flight-group-divider">')
                divider_end = content.index('<hr class="my-1 route-flight-group-divider">', divider_start + 1)
                for flight in same_day:
                    self.assertTrue(divider_start < content.index(f'data-flight-id="{flight.pk}"') < divider_end)
        self.assertNotContains(self.client.get(reverse('flight_by_month', args=[2025, 'feb'])), '<hr class="my-1 route-flight-group-divider">')

    def test_day_view_lists_only_owned_flights_on_the_selected_date(self):
        current = self.flight(self.user, date(2025, 1, 15))
        later = self.flight(self.user, date(2025, 1, 17))
        self.flight(self.other, date(2025, 1, 15))
        month_url = reverse('flight_by_month', args=[2025, 'jan'])
        day_url = reverse('flight_by_day', args=[2025, 'jan', 15])
        month_response = self.client.get(month_url)
        self.assertNotContains(month_response, 'aria-label="Flight days"')
        self.assertContains(month_response, f'data-flight-id="{current.pk}"')
        self.assertContains(month_response, f'data-flight-id="{later.pk}"')
        self.assertEqual(month_response.context['flight_map']['groups'], {
            '2025-01-15': [str(current.pk)],
            '2025-01-17': [str(later.pk)],
        })

        response = self.client.get(day_url)
        self.assertContains(response, f'href="{reverse("flight_by_year", args=[2025])}"')
        self.assertContains(response, f'<a href="{month_url}" class="text-dark">January, 2025</a>')
        self.assertEqual(list(response.context['object_list']), [current])
        self.assertEqual(set(response.context['flight_map']['routes']), {str(current.pk)})
        self.assertContains(response, f'href="{reverse("flight_by_day", args=[2025, "jan", 17])}"')
        self.assertContains(response, f'data-flight-id="{current.pk}"')
        self.assertNotContains(response, f'data-flight-id="{later.pk}"')
