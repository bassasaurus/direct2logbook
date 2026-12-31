from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from flights.models import Aircraft, Flight, MapData, TailNumber
from flights.tests.factories import with_part_91_default
from home.statistics import flight_statistics


@override_settings(SECURE_SSL_REDIRECT=False)
class FlightStatisticsTests(TestCase):
    today = date(2026, 12, 4)

    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('statistics-owner'))
        self.other = with_part_91_default(get_user_model().objects.create_user('statistics-other'))
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172')
        self.tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='N123AB')
        self.a = MapData.objects.create(iata='AAA', icao='KAAA', name='Airport A', country='United States')
        self.b = MapData.objects.create(iata='BBB', icao='KBBB', name='Airport B', country='United States')
        self.c = MapData.objects.create(iata='CCC', icao='KCCC', name='Airport C', country='United States')

    def flight(self, day, route='AAA-BBB-AAA', duration='1.0', **extra):
        return Flight.objects.create(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
            date=day, route=route, duration=duration, pilot_in_command=True, **extra)

    def report(self, year=2026):
        return flight_statistics(self.user, year, today=self.today)

    def test_yearly_hours_average_and_months_use_only_own_dated_aircraft_flights(self):
        self.flight(date(2026, 1, 1), duration='1.2')
        self.flight(date(2026, 1, 2), duration='1.3')
        self.flight(date(2025, 2, 1), duration='9.0')
        sim = self.flight(date(2026, 2, 1))
        future = self.flight(date(2026, 2, 2))
        Flight.objects.filter(pk=sim.pk).update(simulator=True, operating_rule='', legacy_device_metadata=True)
        Flight.objects.filter(pk=future.pk).update(date=date(2099, 1, 1))
        other_aircraft = Aircraft.objects.create(user=self.other, aircraft_type='SECRET')
        tail = TailNumber.objects.create(user=self.other, aircraft=other_aircraft, registration='N999ZZ')
        Flight.objects.create(user=self.other, aircraft_type=other_aircraft, registration=tail,
            date=self.today, duration=60, route='CCC', pilot_in_command=True)
        result = self.report()
        self.assertEqual(result['summary'], {'flights': 2, 'hours': Decimal('2.5'), 'average': Decimal('1.3')})
        self.assertEqual(len(result['months']), 12)
        self.assertEqual(result['months'][0]['hours'], Decimal('2.5'))
        self.assertEqual(result['months'][1]['hours'], Decimal('0.0'))
        self.assertEqual(result['aircraft'][0]['percent'], Decimal('100.0'))
        self.assertNotIn('CCC', [row['code'] for row in result['all_time_top_airports']])
        self.assertEqual(result['years'], [2026, 2025])
        self.assertEqual(result['longest']['duration'], Decimal('1.3'))
        self.assertEqual(result['shortest']['duration'], Decimal('1.2'))

    def test_aliases_and_overnight_stays_follow_the_existing_visit_rules(self):
        self.flight(date(2026, 1, 1), route='KAAA-KBBB')
        self.flight(date(2026, 1, 2), route='BBB-AAA')
        self.flight(date(2026, 2, 1), route='AAA-BBB-AAA-CCC-AAA')
        result = self.report()
        counts = {row['code']: row['visits'] for row in result['top_airports']}
        self.assertEqual(counts, {'AAA': 3, 'BBB': 2, 'CCC': 1})
        self.assertEqual(result['airport_count'], 3)
        self.assertEqual(result['new_airports'], 3)
        self.assertEqual(result['unresolved_routes'], 0)

    def test_visits_crossing_new_year_belong_to_the_arrival_year(self):
        self.flight(date(2025, 12, 31), route='AAA-BBB')
        self.flight(date(2026, 1, 1), route='BBB-CCC')
        result = self.report()
        self.assertEqual([(row['code'], row['visits']) for row in result['top_airports']], [('CCC', 1)])
        self.assertEqual(result['new_airports'], 1)
        self.assertEqual({row['code']:row['visits'] for row in result['all_time_top_airports']},{'AAA':1,'BBB':1,'CCC':1})
        self.assertEqual({row['code'] for row in self.report(2025)['top_airports']}, {'AAA', 'BBB'})

    def test_all_time_airports_include_other_years_without_changing_yearly_ranking(self):
        self.flight(date(2025,6,1),route='AAA-BBB-AAA')
        self.flight(date(2026,1,1),route='CCC-BBB-CCC')
        report=self.report()
        self.assertEqual({row['code']:row['visits'] for row in report['top_airports']},{'BBB':1,'CCC':1})
        self.assertEqual([(row['code'],row['visits']) for row in report['all_time_top_airports']],
                         [('BBB',2),('AAA',1),('CCC',1)])
        self.assertEqual(report['all_time_top_airports'],self.report(2025)['all_time_top_airports'])

    def test_unresolved_routes_are_explicit_and_saved_ambiguity_choices_are_honored(self):
        second = MapData.objects.create(iata='AAA', icao='KALT', name='Alternative A', country='United States')
        self.flight(self.today, route='AAA-UNKNOWN', route_airport_choices={
            'route': 'AAA-UNKNOWN', 'airports': {'0': second.pk}})
        result = self.report()
        self.assertEqual(result['unresolved_routes'], 1)
        self.assertEqual(result['top_airports'][0]['id'], second.pk)
        self.assertEqual(result['top_airports'][0]['visits'], 1)

    def test_ranking_is_top_ten_with_stable_ties_and_edits_are_immediate(self):
        for number in range(12):
            code = f'X{number:02}'
            MapData.objects.create(iata=code, icao='K'+code, name=code, country='United States')
            self.flight(self.today, route=code)
        result = self.report()
        self.assertEqual(len(result['new_airport_list']), 12)
        self.assertEqual(len(result['top_airports']), 10)
        self.assertEqual(len(result['all_time_top_airports']), 10)
        self.assertEqual([row['code'] for row in result['top_airports']], [f'X{i:02}' for i in range(10)])
        flight = self.flight(self.today, route='CCC')
        self.assertEqual(self.report()['airport_count'], 13)
        flight.delete()
        self.assertEqual(self.report()['airport_count'], 12)

    def test_no_flights_and_invalid_years(self):
        result = self.report()
        self.assertIsNone(result['summary']['average'])
        self.assertEqual(result['summary']['hours'], Decimal('0.0'))
        self.assertEqual(result['top_airports'], [])
        for invalid in ('bad', 9999, '<script>', 2020):
            with self.subTest(year=invalid), self.assertRaises(ValueError):
                self.report(invalid)

    def test_statistics_endpoint_is_private_and_home_loads_it_lazily(self):
        url = reverse('home_statistics')
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.user)
        with patch('django.utils.timezone.localdate', return_value=self.today):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'Top 10 Most-Visited Airports')
            self.assertContains(response, 'statistics-chart-data')
            self.assertEqual(self.client.get(url, {'year': 'invalid'}).status_code, 400)
            with patch('home.statistics.flight_statistics', side_effect=AssertionError('Statistics must load lazily')):
                response = self.client.get(reverse('home'))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'data-statistics-panel')
                for removed in ('home_statistics_layout.js', 'home_card_order.js', 'data-overview-drag', 'data-layout-url'):
                    self.assertNotContains(response, removed)
        self.user.profile.free_access = False
        self.user.profile.save(update_fields=['free_access'])
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_longest_and_shortest_are_owned_in_year_and_link_to_flight_details(self):
        shortest = self.flight(date(2026, 1, 2), duration='0.5')
        longest = self.flight(date(2026, 1, 3), duration='5.0')
        self.flight(date(2025, 1, 1), duration='60.0')
        self.flight(date(2026, 2, 1), duration='5.0')
        sim = self.flight(date(2026, 3, 1), duration='60.0')
        Flight.objects.filter(pk=sim.pk).update(simulator=True, operating_rule='', legacy_device_metadata=True)
        future = self.flight(date(2026, 4, 1), duration='60.0')
        Flight.objects.filter(pk=future.pk).update(date=date(2099, 1, 1))
        result = self.report()
        self.assertEqual(result['longest']['pk'], longest.pk)
        self.assertEqual(result['shortest']['pk'], shortest.pk)
        self.client.force_login(self.user)
        with patch('django.utils.timezone.localdate', return_value=self.today):
            response = self.client.get(reverse('home_statistics'))
        self.assertContains(response, reverse('flight_detail', args=[longest.pk]))
        self.assertContains(response, reverse('flight_detail', args=[shortest.pk]))
        self.assertContains(response, f'5.0 hr - {longest.route}')
        self.assertContains(response, f'0.5 hr - {shortest.route}')

    def test_duration_extremes_are_empty_without_flights(self):
        result = self.report()
        self.assertIsNone(result['longest'])
        self.assertIsNone(result['shortest'])

    def test_new_airports_link_to_owners_first_visit_flight(self):
        self.flight(date(2025, 6, 1), route='AAA')
        first = self.flight(date(2026, 1, 1), route='AAA-KBBB')
        self.flight(date(2026, 2, 1), route='BBB-CCC')
        result = self.report()
        self.assertEqual([row['code'] for row in result['new_airport_list']], ['BBB', 'CCC'])
        self.assertEqual(result['new_airport_list'][0]['first_flight_pk'], first.pk)
        self.client.force_login(self.user)
        with patch('django.utils.timezone.localdate', return_value=self.today):
            response = self.client.get(reverse('home_statistics'))
        self.assertContains(response, f'href="{reverse("flight_detail", args=[first.pk])}" title="Airport B · First Visit">BBB</a>')

    def test_airport_statistics_display_the_pilots_logged_code(self):
        glacier = MapData.objects.create(icao='KGPI', iata='FCA', name='Glacier Park')
        first = self.flight(date(2026, 1, 1), route='AAA-KGPI')
        result = self.report()
        for field in ('new_airport_list', 'top_airports', 'all_time_top_airports'):
            row = next(row for row in result[field] if row['id'] == glacier.pk)
            self.assertEqual(row['code'], 'KGPI')
            self.assertEqual(row['first_flight_pk'], first.pk)

    def test_airport_aliases_share_visits_and_use_the_latest_logged_code(self):
        glacier = MapData.objects.create(icao='KGPI', iata='FCA', name='Glacier Park')
        first = self.flight(date(2026, 1, 1), route='AAA-FCA')
        latest = self.flight(date(2026, 1, 2), route='KGPI-AAA')
        self.report()
        for code in ('FCA', 'KGPI'):
            Flight.objects.filter(pk=latest.pk).update(route=f'{code}-AAA')
            result = self.report()
            rows = [row for row in result['new_airport_list'] if row['id'] == glacier.pk]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['code'], code)
            self.assertEqual(rows[0]['visits'], 1)
            self.assertEqual(rows[0]['first_flight_pk'], first.pk)

    def test_career_milestones_span_all_years_and_resolve_airport_aliases(self):
        self.flight(date(2025, 1, 1), route='AAA-KBBB', duration='5.0')
        self.flight(date(2025, 2, 1), route='BBB-AAA', duration='4.0')
        self.flight(date(2026, 3, 1), route='AAA-CCC', duration='6.0')
        future = self.flight(self.today, route='SECRET', duration='60.0')
        Flight.objects.filter(pk=future.pk).update(date=date(2099, 1, 1))
        sim = self.flight(self.today, duration='60.0')
        Flight.objects.filter(pk=sim.pk).update(simulator=True, operating_rule='', legacy_device_metadata=True)
        career = self.report(2025)['career']
        self.assertEqual(career, self.report(2026)['career'])
        self.assertEqual(career['highest_month']['month'], date(2026, 3, 1))
        self.assertEqual(career['highest_month']['hours'], Decimal('6.0'))
        self.assertEqual(career['busiest_year'], {'year': 2025, 'hours': Decimal('9.0'), 'flights': 2})
        self.assertEqual(career['airport_count'], 3)

    def test_career_milestones_empty_and_tied_periods(self):
        self.assertEqual(self.report()['career'], {'highest_month': None, 'busiest_year': None, 'airport_count': 0})
        self.flight(date(2025, 2, 1), duration='2.0')
        self.flight(date(2026, 1, 1), duration='2.0')
        career = self.report()['career']
        self.assertEqual(career['highest_month']['month'], date(2025, 2, 1))
        self.assertEqual(career['busiest_year']['year'], 2025)

    def test_year_comparison_uses_same_inclusive_cutoff_and_excludes_other_owners(self):
        self.flight(date(2026, 12, 4), duration='3.0')
        self.flight(date(2025, 12, 4), duration='1.0')
        self.flight(date(2025, 12, 5), duration='9.0')
        comparison = self.report()['comparison']
        self.assertEqual(comparison['previous_cutoff'], date(2025, 12, 4))
        self.assertEqual(comparison['rows'][0], {'label': 'Flight Hours', 'unit': 'hr', 'current': Decimal('3.0'),
            'previous': Decimal('1.0'), 'difference': Decimal('2.0'), 'percent': Decimal('200.0')})
        self.assertEqual(comparison['rows'][1]['current'], 1)
        self.assertEqual(comparison['rows'][1]['previous'], 1)
        self.assertEqual(self.report(2025)['comparison']['cutoff'], date(2025, 12, 31))

    def test_year_comparison_clamps_leap_day_to_february_28(self):
        self.flight(date(2024, 2, 29), duration='2.0')
        self.flight(date(2023, 2, 28), duration='1.0')
        self.flight(date(2023, 3, 1), duration='9.0')
        comparison = flight_statistics(self.user, 2024, today=date(2024, 2, 29))['comparison']
        self.assertEqual(comparison['previous_cutoff'], date(2023, 2, 28))
        self.assertEqual(comparison['rows'][0]['previous'], Decimal('1.0'))

    def test_year_comparison_zero_baseline_and_decrease_render(self):
        comparison = self.report()['comparison']
        self.assertEqual(comparison['rows'][0]['difference'], Decimal('0.0'))
        self.assertIsNone(comparison['rows'][0]['percent'])
        self.flight(date(2025, 1, 1), duration='2.0')
        self.assertEqual(self.report()['comparison']['rows'][0]['percent'], Decimal('-100.0'))
        self.client.force_login(self.user)
        with patch('django.utils.timezone.localdate', return_value=self.today):
            response = self.client.get(reverse('home_statistics'))
        self.assertContains(response, 'Year-over-Year Flying')
        self.assertContains(response, '-100.0%')

    def test_longest_leg_ranks_by_distance_for_selected_year_only(self):
        for airport, longitude in [(self.a, 0), (self.b, 1), (self.c, 4)]:
            airport.latitude, airport.longitude = 0, longitude
            airport.save()
        self.flight(date(2025, 1, 1), 'AAA-CCC')
        self.flight(date(2026, 1, 1), 'AAA-BBB', '5.0')
        self.flight(date(2026, 1, 2), 'AAA-CCC-AAA', '8.0')
        leg = self.flight(date(2026, 1, 3), 'BBB-CCC', '2.0')
        self.flight(date(2026, 1, 4), 'CCC-BBB', '3.0')
        result = self.report()
        self.assertEqual(result['longest_leg']['pk'], leg.pk)
        self.assertEqual(result['longest_leg']['formatted'], '180.1 NM')
        self.assertEqual(result['longest']['duration'], Decimal('8.0'))
        self.client.force_login(self.user)
        with patch('django.utils.timezone.localdate', return_value=self.today):
            response = self.client.get(reverse('home_statistics'))
        self.assertContains(response, 'Longest Leg')
        self.assertContains(response, 'BBB → CCC')
        self.assertContains(response, reverse('flight_detail', args=[leg.pk]))
        self.assertContains(response, 'data-km="333.5 km"')

    def test_distance_and_banana_equivalents_use_resolved_selected_year_routes(self):
        from flights.mileage import route_distance_nm
        from types import SimpleNamespace
        self.a.latitude = self.b.latitude = 0
        self.a.longitude = 0
        self.b.longitude = 1
        self.a.save(); self.b.save()
        self.c.latitude = None
        self.c.save()
        self.flight(date(2026,1,1),route='AAA-BBB')
        self.flight(date(2026,1,2),route='BBB-AAA')
        self.flight(date(2026,1,3),route='AAA-CCC-AAA')
        self.flight(date(2025,1,1),route='AAA-BBB-AAA')
        distance=self.report()['distance']
        leg=route_distance_nm(SimpleNamespace(route='AAA-BBB',route_data=[self.a,self.b]))
        self.assertEqual(distance['nm'],Decimal(str(leg))*2)
        self.assertGreater(distance['lifetime_nm'],distance['nm'])
        self.assertEqual(distance['lifetime_nm'],self.report(2025)['distance']['lifetime_nm'])
        self.assertEqual(distance['flights'],2)
        self.assertEqual(distance['unavailable'],1)
        self.assertEqual(distance['banana_length_cm'],Decimal('19.05'))
        expected=int((Decimal(str(leg))*2*Decimal('1.852')*1000/Decimal('0.1905')).quantize(Decimal('1')))
        self.assertEqual(distance['bananas'],expected)
        self.assertAlmostEqual(distance['average_bananas'],expected/2,delta=1)
        self.assertTrue(distance['formatted'].endswith('NM'))
        self.assertEqual(set(distance['lifetime_values']), {'nm','mi','km'})
        self.assertEqual(distance['lifetime_values']['nm'],f"{float(distance['lifetime_nm']):,.1f}")
        self.assertEqual(distance['lifetime_values']['km'],f"{float(distance['lifetime_nm'])*1.852:,.1f}")
        self.assertEqual(distance['lifetime_values']['mi'],f"{float(distance['lifetime_nm'])*1852/1609.344:,.1f}")

    def test_distance_empty_logbook_has_zero_comparisons(self):
        distance=self.report()['distance']
        for key in ('nm','km','earth_laps','moon_percent','sun_percent','bananas','average_bananas','flights','unavailable'):
            self.assertEqual(distance[key],0)

    def test_local_routes_receive_40_statute_miles_without_changing_saved_flights(self):
        self.a.latitude=29.5;self.a.longitude=-95.4;self.a.save()
        first=self.flight(date(2026,1,1),route='AAA-KAAA')
        self.flight(date(2026,1,2),route='AAA-AAA')
        distance=self.report()['distance']
        self.assertEqual(distance['local_flights'],2)
        self.assertEqual(distance['km'],Decimal('128.7'))
        self.assertEqual(distance['average_bananas'],int((Decimal('40')*Decimal('1609.344')/Decimal('0.1905')).quantize(Decimal('1'))))
        first.refresh_from_db();self.assertEqual(first.route,'AAA-KAAA')

    def test_stats_template_has_average_wording_and_year_all_time_tabs(self):
        from django.template.loader import render_to_string
        self.flight(self.today)
        html=render_to_string('home/statistics_cards.html',{'report':self.report()})
        self.assertIn('Averaged from 1 Flight in 2026.',html)
        self.assertNotIn('Dated Flight',html)
        self.assertIn('id="airports-year-tab"',html)
        self.assertIn('id="airports-all-time-tab"',html)
        self.assertIn('Top 10 Most-Visited Airports of All Time',html)


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'statistics-period-tests'}})
class StatisticsCacheTests(TestCase):
    today = FlightStatisticsTests.today
    setUp = FlightStatisticsTests.setUp
    flight = FlightStatisticsTests.flight
    report = FlightStatisticsTests.report

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        FlightStatisticsTests.setUp(self)

    def test_warm_report_uses_one_lightweight_flight_query_and_no_airport_lookup(self):
        self.flight(date(2026, 1, 1))
        first = self.report()
        with patch('home.statistics.matching_airports', side_effect=AssertionError('Cached routes must be reused')):
            with self.assertNumQueries(1):
                self.assertEqual(self.report(), first)

    def test_switching_year_reuses_route_resolution(self):
        from home.statistics import _resolved_history
        self.flight(date(2025, 1, 1))
        self.flight(date(2026, 1, 1))
        with patch('home.statistics._resolved_history', wraps=_resolved_history) as resolve:
            self.report(2026)
            self.report(2025)
        self.assertEqual(resolve.call_count, 1)

    def test_old_hours_change_refreshes_career_but_not_unrelated_year(self):
        from home.statistics import _yearly_summary
        older = self.flight(date(2024, 1, 1))
        self.flight(date(2026, 1, 1))
        self.report()
        Flight.objects.filter(pk=older.pk).update(duration='5.0')
        with patch('home.statistics._yearly_summary', wraps=_yearly_summary) as annual:
            report = self.report()
        annual.assert_not_called()
        self.assertEqual(report['career']['busiest_year']['hours'], Decimal('5.0'))
        self.assertEqual(report['summary']['hours'], Decimal('1.0'))

    def test_prior_year_change_refreshes_the_comparison(self):
        from home.statistics import _yearly_summary
        earlier = self.flight(date(2025, 1, 1))
        self.flight(date(2026, 1, 1))
        self.report()
        Flight.objects.filter(pk=earlier.pk).update(duration='3.0')
        with patch('home.statistics._yearly_summary', wraps=_yearly_summary) as annual:
            report = self.report()
        self.assertEqual(annual.call_count, 1)
        self.assertEqual(report['comparison']['rows'][0]['previous'], Decimal('3.0'))

    def test_route_edits_and_deletions_refresh_airport_history(self):
        row = self.flight(date(2026, 1, 1), route='AAA-BBB')
        self.report()
        Flight.objects.filter(pk=row.pk).update(route='AAA-CCC')
        report = self.report()
        self.assertEqual({item['code'] for item in report['top_airports']}, {'AAA', 'CCC'})
        row.delete()
        self.assertEqual(self.report()['summary']['flights'], 0)
        self.assertEqual(self.report()['top_airports'], [])

    def test_cached_reports_remain_account_scoped(self):
        self.flight(date(2026, 1, 1))
        self.report()
        report = flight_statistics(self.other, 2026, today=self.today)
        self.assertEqual(report['summary']['flights'], 0)
        self.assertEqual(report['top_airports'], [])

    def test_cache_outage_does_not_block_statistics(self):
        from home.statistics import _cached
        with patch('django.core.cache.cache.get', side_effect=RuntimeError('cache down')), \
             patch('django.core.cache.cache.set', side_effect=RuntimeError('cache down')), \
             self.assertLogs('home.statistics', level='WARNING'):
            self.assertEqual(_cached('test-only', lambda: {'flights': 2}), {'flights': 2})
