from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import patch

from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from flights.models import Aircraft, TailNumber, Flight, MapData
from flights.tests.factories import with_part_91_default
from .models import CertificateRequirementCompletion
from .certificate_progress import certificate_progress, evaluate


class CertificateProgressTests(SimpleTestCase):
    today = date(2026, 12, 2)

    def flight(self, **changes):
        row = dict(pk=1, logbook_number=1, date=self.today, route='AAA-BBB', route_data=[
            SimpleNamespace(latitude=0, longitude=0), SimpleNamespace(latitude=0, longitude=2)],
            duration=D('1'), simulator=False, dual=False, solo=False, pilot_in_command=True,
            cross_country=True, night=D('0'), instrument=D('0'), simulated_instrument=D('0'),
            landings_day=1, landings_night=0, night_full_stop_count=None,
            aircraft_type__aircraft_category='A', aircraft_type__aircraft_class='SEL',
            aircraft_type__compleks=False, aircraft_type__turbine=False)
        row.update(changes)
        row.setdefault('_tower_airports', [SimpleNamespace(has_control_tower=True) for _ in row['route'].split('-')])
        return row

    def progress(self, rows, credit=D('0')):
        return evaluate(rows, {}, credit, self.today)

    def item(self, progress, certificate, label):
        return next(row for row in progress[certificate] if row['label'] == label)

    def test_remaining_hours_and_counts_are_clamped_to_zero(self):
        data = self.progress([self.flight(solo=True, duration=D('1.7'), landings_day=1)])
        self.assertEqual(self.item(data, 'private', 'Solo flight time')['remaining'], '8.3 hr')
        self.assertEqual(self.item(data, 'private', 'Solo towered-airport full stops')['remaining'], '2')
        data = self.progress([self.flight(solo=True, duration=D('11'), landings_day=5)])
        self.assertEqual(self.item(data, 'private', 'Solo flight time')['remaining'], '0.0 hr')
        self.assertEqual(self.item(data, 'private', 'Solo towered-airport full stops')['remaining'], '0')
        self.assertTrue(self.item(data, 'private', 'Solo flight time')['met'])

    def test_all_five_private_items_need_confirmation_despite_sufficient_evidence(self):
        from .certificate_requirements import PRIVATE_CONFIRMATION_ITEMS
        data = self.progress([
            self.flight(pk=1, dual=True, duration=D('5'), night=D('5'), night_full_stop_count=10),
            self.flight(pk=2, solo=True, landings_day=3, route='AAA-BBB-CCC', route_data=[
                SimpleNamespace(latitude=0, longitude=value) for value in (0, 2, 1)])])
        for label in PRIVATE_CONFIRMATION_ITEMS:
            with self.subTest(label=label):
                row = self.item(data, 'private', label)
                self.assertTrue(row['confirmation_required'])
                self.assertTrue(row['review'])
                self.assertFalse(row['met'])
        self.assertTrue(self.item(data, 'private', 'Night flight training')['met'])
        self.assertEqual(self.item(data, 'private', 'Night training full-stop takeoffs / landings')['logged'], '10')

    def test_matching_cross_country_links_include_all_matches_and_survive_confirmation(self):
        from django.template.loader import render_to_string
        first = self.flight(pk=11, logbook_number=21, dual=True, duration=D('2'), night=D('2'))
        second = self.flight(pk=12, logbook_number=22, dual=True, duration=D('2'), night=D('2'))
        excluded = self.flight(pk=13, simulator=True, dual=True, night=D('2'))
        row = self.item(self.progress([first, second, excluded]), 'private', 'Night training cross-country')
        self.assertEqual({row['flight']['pk'], *[f['pk'] for f in row['other_flights']]}, {11, 12})
        row.update(key='private:night-training-cross-country', can_mark=True)
        for manual in (False, True):
            row.update(manual=manual, met=manual)
            html = render_to_string('endorsement/certificate_progress_row.html', {'row': row, 'progress_category': 'A'})
            for flight in (first, second):
                self.assertIn(reverse('flight_detail', args=[flight['pk']]), html)
                self.assertIn('Index ' + str(flight['logbook_number']), html)
            self.assertIn('Other Matching Flights (1)', html)
            self.assertNotIn(reverse('flight_detail', args=[13]), html)
        missing = self.item(self.progress([]), 'private', 'Solo long cross-country')
        self.assertIsNone(missing['flight'])
        self.assertEqual(missing['other_flights'], [])

    def test_devices_and_future_entries_never_inflate_aircraft_totals(self):
        data = self.progress([self.flight(duration=D('39')), self.flight(pk=2, simulator=True, duration=D('40')),
                              self.flight(pk=3, date=date(2027, 1, 1), duration=D('40'))])
        row = self.item(data, 'private', 'Total flight time')
        self.assertEqual(row['logged'], '39.0 hr')
        self.assertFalse(row['met'])

    def test_instrument_combines_actual_simulated_and_capped_device_credit_once(self):
        data = self.progress([self.flight(dual=True, duration=D('20'), instrument=D('5'), simulated_instrument=D('15')),
                              self.flight(pk=2, simulator=True, duration=D('20'), simulated_instrument=D('20'))], credit=D('20'))
        self.assertTrue(self.item(data, 'instrument', 'Actual / simulated instrument')['met'])
        self.assertEqual(self.item(data, 'instrument', 'Actual / simulated instrument')['logged'], '40.0 hr')
        self.assertEqual(self.item(data, 'atp', 'Instrument flight time')['logged'], '20.0 hr')

    def test_shared_airplane_training_counts_airplane_classes_but_not_rotorcraft(self):
        rows = [self.flight(dual=True, duration=D('10')),
                self.flight(pk=2, dual=True, duration=D('15'), aircraft_type__aircraft_class='MEL'),
                self.flight(pk=3, dual=True, duration=D('30'), aircraft_type__aircraft_category='R', aircraft_type__aircraft_class='HELO')]
        data = self.progress(rows)
        self.assertEqual(self.item(data, 'private', 'Flight training')['logged'], '25.0 hr')
        self.assertTrue(self.item(data, 'private', 'Flight training')['met'])
        self.assertNotIn('Time in airplane class', [row['label'] for row in data['atp']])

    def test_cross_country_needs_more_than_50_nm_not_just_flag_or_roundtrip_total(self):
        row = self.flight(duration=D('50'))
        with patch('endorsement.certificate_progress._distance', return_value=50):
            data = self.progress([row])
        self.assertFalse(self.item(data, 'instrument', 'PIC cross-country')['met'])
        row['route_data'] = []
        self.assertFalse(self.item(self.progress([row]), 'instrument', 'PIC cross-country')['met'])

    def test_day_full_stops_assumed_but_night_uses_only_qualifying_count(self):
        row = self.flight(solo=True, landings_day=0, landings_night=4, night_full_stop_count=1, night=D('1'))
        self.assertFalse(self.item(self.progress([row]), 'private', 'Solo towered-airport full stops')['met'])
        row['landings_day'] = 2
        result = self.item(self.progress([row]), 'private', 'Solo towered-airport full stops')
        self.assertFalse(result['met'])
        self.assertTrue(result['review'])
        self.assertEqual(result['logged'], '3')
        self.assertIn('tower was operating on the flight date', result['note'])

    def test_count_links_show_only_contributing_flights_even_below_target(self):
        from django.template.loader import render_to_string
        first = self.flight(pk=101, logbook_number=11, solo=True, dual=True, landings_day=1,
                            landings_night=1, night_full_stop_count=1, night=D('1'))
        second = self.flight(pk=102, logbook_number=12, solo=True, dual=True, landings_day=1,
                             landings_night=1, night_full_stop_count=1, night=D('1'))
        zero = self.flight(pk=103, solo=True, dual=True, landings_day=0)
        non_towered = self.flight(pk=104, solo=True, landings_day=99, landings_night=99, night=D('1'),
                                 _tower_airports=[SimpleNamespace(has_control_tower=False)] * 2)
        excluded = self.flight(pk=105, solo=True, dual=True, simulator=True, night_full_stop_count=99)
        data = self.progress([first, second, zero, non_towered, excluded])
        for certificate, label in (('private', 'Night training full-stop takeoffs / landings'),
                                   ('private', 'Solo towered-airport full stops'),
                                   ('commercial', 'Solo night towered takeoffs / landings')):
            with self.subTest(label=label):
                result = self.item(data, certificate, label)
                self.assertEqual(result['flight']['pk'], 102)
                self.assertEqual([r['pk'] for r in result['other_flights']], [101])
                result.update(key='test', can_mark=True)
                for manual in (False, True):
                    result.update(manual=manual, met=manual)
                    html = render_to_string('endorsement/certificate_progress_row.html', {'row': result})
                    for pk in (101, 102):
                        self.assertIn(reverse('flight_detail', args=[pk]), html)
                    for pk in (103, 104, 105):
                        self.assertNotIn(reverse('flight_detail', args=[pk]), html)
        empty = self.item(self.progress([]), 'private', 'Solo towered-airport full stops')
        self.assertIsNone(empty['flight'])
        self.assertEqual(empty['other_flights'], [])

    def test_tower_counts_exclude_unknown_mixed_and_non_towered_routes(self):
        for statuses in ((False, False), (True, False), (True, None), (), (True,)):
            with self.subTest(statuses=statuses):
                row = self.flight(solo=True, landings_day=3, landings_night=10, night=D('1'),
                    _tower_airports=[SimpleNamespace(has_control_tower=value) for value in statuses])
                data = self.progress([row])
                for certificate, label in (('private', 'Solo towered-airport full stops'),
                                           ('commercial', 'Solo night towered takeoffs / landings')):
                    result = self.item(data, certificate, label)
                    self.assertEqual(result['logged'], '0')
                    self.assertFalse(result['met'])

    def test_known_tower_candidates_still_require_confirmation_and_exclude_sim_future_non_solo(self):
        row = self.flight(solo=True, landings_day=3, landings_night=10, night=D('1'))
        data = self.progress([row, self.flight(pk=2, solo=True, simulator=True, landings_day=99),
                              self.flight(pk=3, solo=True, date=date(2027, 1, 1), landings_day=99),
                              self.flight(pk=4, solo=False, landings_day=99)])
        for certificate, label, expected in (('private', 'Solo towered-airport full stops', '3'),
                ('commercial', 'Solo night towered takeoffs / landings', '10')):
            result = self.item(data, certificate, label)
            self.assertEqual(result['logged'], expected)
            self.assertFalse(result['met'])
            self.assertTrue(result['review'])
            self.assertIn('flight date', result['note'])

    def test_long_solo_cross_country_checks_distances_stops_and_assumptions(self):
        row = self.flight(solo=True, route='AAA-BBB-CCC', landings_day=3, route_data=[
            SimpleNamespace(latitude=0, longitude=value) for value in (0, 4.5, 1)])
        data = self.progress([row])
        self.assertFalse(self.item(data, 'private', 'Solo long cross-country')['met'])
        self.assertTrue(self.item(data, 'private', 'Solo long cross-country')['review'])
        self.assertEqual(self.item(data, 'private', 'Solo long cross-country')['flight']['pk'], row['pk'])
        self.assertTrue(self.item(data, 'commercial', 'Solo long cross-country')['met'])
        row['landings_day'] = 2
        self.assertFalse(self.item(self.progress([row]), 'private', 'Solo long cross-country')['met'])

    def test_training_purpose_is_reviewed_and_ordinary_sic_not_pic_credit(self):
        row = self.flight(dual=True, duration=D('5'), pilot_in_command=False)
        data = self.progress([row])
        prep = self.item(data, 'private', 'Recent practical-test preparation')
        self.assertTrue(prep['review'])
        self.assertFalse(prep['met'])
        self.assertEqual(self.item(data, 'atp', 'Airplane PIC')['logged'], '0.0 hr')

    def test_atp_cross_country_does_not_require_landing_but_private_instrument_do(self):
        row = self.flight(duration=D('50'), landings_day=0)
        data = self.progress([row])
        self.assertTrue(self.item(data, 'atp', 'Cross-country')['logged'].startswith('50.0'))
        self.assertFalse(self.item(data, 'instrument', 'PIC cross-country')['met'])


    def test_class_specific_equipment_and_time_targets_are_not_in_shared_checklist(self):
        data = self.progress([])
        labels = [row['label'] for row in data['commercial']]
        self.assertNotIn('Complex / turbine training', labels)
        self.assertNotIn('View-limiting training in class', labels)

    def test_full_and_mixed_night_training_routes_both_need_confirmation(self):
        row = self.flight(dual=True, duration=D('2'), night=D('2'))
        full_night = self.item(self.progress([row]), 'private', 'Night training cross-country')
        self.assertFalse(full_night['met'])
        self.assertTrue(full_night['review'])
        row['night'] = D('1')
        result = self.item(self.progress([row]), 'private', 'Night training cross-country')
        self.assertFalse(result['met'])
        self.assertTrue(result['review'])



class CertificateProgressOwnershipTests(TestCase):
    def test_progress_uses_only_the_owners_detailed_records(self):
        users = [with_part_91_default(get_user_model().objects.create_user(name)) for name in ('progress-owner', 'progress-other')]
        for user, duration in zip(users, (D('30'), D('40'))):
            aircraft = Aircraft.objects.create(user=user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL')
            tail = TailNumber.objects.create(user=user, aircraft=aircraft, registration='N'+str(user.pk))
            Flight.objects.create(user=user, aircraft_type=aircraft, registration=tail, date=date(2026, 1, 1),
                                  route='AAA-BBB', duration=duration, pilot_in_command=True)
        result = certificate_progress(users[0], today=date(2026, 12, 2))
        row = next(row for row in result['private'] if row['label'] == 'Total flight time')
        self.assertEqual(row['logged'], '30.0 hr')
        self.assertFalse(row['met'])



@override_settings(SECURE_SSL_REDIRECT=False)
class CertificateManualCompletionTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('manual-progress'))
        self.other = with_part_91_default(get_user_model().objects.create_user('manual-other'))
        self.client.force_login(self.user)
        self.url = reverse('certificate_requirement_completion')
        self.payload = {'category':'A', 'requirement':'private:solo-long-cross-country', 'action':'complete'}

    def test_confirmation_is_persistent_idempotent_and_owner_scoped(self):
        for _ in range(2):
            response = self.client.post(self.url, self.payload)
            self.assertEqual(response.status_code, 302)
            self.assertIn('open=private', response.url)
        self.assertEqual(CertificateRequirementCompletion.objects.filter(user=self.user).count(), 1)
        single = certificate_progress(self.user)['private']
        other = certificate_progress(self.other)['private']
        confirmed = next(row for row in single if row['label'] == 'Solo long cross-country')
        self.assertTrue(confirmed['manual'])
        self.assertTrue(confirmed['met'])
        self.assertFalse(next(row for row in other if row['label'] == 'Solo long cross-country')['manual'])
        page = self.client.get(reverse('training'), {'tab':'certificates', 'open':'private'})
        self.assertContains(page, 'Manually Completed')
        self.assertContains(page, 'Confirmed')

    def test_clear_never_removes_another_users_confirmation(self):
        CertificateRequirementCompletion.objects.create(user=self.other, aircraft_category='A',
            requirement=self.payload['requirement'], completed_on=date(2026,12,2))
        self.client.post(self.url, self.payload)
        self.client.post(self.url, {**self.payload, 'action':'clear'})
        self.assertFalse(CertificateRequirementCompletion.objects.filter(user=self.user).exists())
        self.assertTrue(CertificateRequirementCompletion.objects.filter(user=self.other).exists())

    def test_invalid_requirement_class_get_and_missing_csrf_cannot_write(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        for changes in ({'requirement':'private:not-a-requirement'}, {'category':'FOREIGN'}, {'action':'bad'}):
            self.assertEqual(self.client.post(self.url, {**self.payload, **changes}).status_code, 400)
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.user)
        self.assertEqual(browser.post(self.url, self.payload).status_code, 403)
        self.assertFalse(CertificateRequirementCompletion.objects.exists())

    def test_manual_practical_test_preparation_expires_with_calendar_window(self):
        CertificateRequirementCompletion.objects.create(user=self.user, aircraft_category='A',
            requirement='private:recent-practical-test-preparation', completed_on=date(2026,9,30))
        progress = certificate_progress(self.user, today=date(2026,12,2))
        row = next(row for row in progress['private'] if row['label'] == 'Recent practical-test preparation')
        self.assertFalse(row['met'])
        self.assertFalse(row['manual'])

    def test_async_complete_and_clear_return_saved_row_without_redirect(self):
        for action, label in [('complete', 'Confirmed'), ('clear', 'Mark Completed')]:
            # Repeated requests are safe after an interrupted response.
            for _ in range(2):
                response = self.client.post(self.url, {**self.payload, 'action': action},
                                            HTTP_ACCEPT='application/json')
                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.has_header('Location'))
                self.assertEqual(response['Cache-Control'], 'no-store')
                result = response.json()
                self.assertEqual(result['requirement'], self.payload['requirement'])
                self.assertIn(label, result['html'])
                self.assertIn('data-progress-requirement="private:solo-long-cross-country"', result['html'])
                self.assertIn('csrfmiddlewaretoken', result['html'])
                self.assertNotIn('<html', result['html'])
                self.assertEqual(CertificateRequirementCompletion.objects.filter(user=self.user).exists(),
                                 action == 'complete')

    def test_every_displayed_requirement_can_be_confirmed_without_changing_logged_values(self):
        progress = certificate_progress(self.user)
        for certificate, rows in progress.items():
            for row in rows:
                with self.subTest(requirement=row['key']):
                    self.assertTrue(row['can_mark'])
                    response = self.client.post(self.url, {**self.payload, 'requirement': row['key']},
                                                HTTP_ACCEPT='application/json')
                    self.assertEqual(response.status_code, 200)
                    confirmed = next(item for item in certificate_progress(self.user)[certificate]
                                     if item['key'] == row['key'])
                    self.assertTrue(confirmed['manual'])
                    self.assertTrue(confirmed['met'])
                    self.assertEqual(confirmed['logged'], row['logged'])
                    self.assertEqual(confirmed.get('flight'), row.get('flight'))
                    response = self.client.post(self.url,
                        {**self.payload, 'requirement': row['key'], 'action': 'clear'}, HTTP_ACCEPT='application/json')
                    self.assertEqual(response.status_code, 200)
                    restored = next(item for item in certificate_progress(self.user)[certificate]
                                    if item['key'] == row['key'])
                    self.assertFalse(restored['manual'])
                    self.assertEqual(restored['met'], row['met'])
                    self.assertEqual(restored['logged'], row['logged'])

    def test_test_checkboxes_are_independent_persistent_and_owner_scoped(self):
        for certificate in ('private', 'instrument', 'commercial', 'atp'):
            for test in ('knowledge', 'practical'):
                requirement = f'{certificate}:{test}-test-passed'
                before = next(row for row in certificate_progress(self.user)[certificate]
                              if row['key'] == requirement)
                self.assertFalse(before['manual'])
                self.assertTrue(before['is_test_confirmation'])
                response = self.client.post(self.url, {**self.payload, 'requirement': requirement},
                                            HTTP_ACCEPT='application/json')
                self.assertEqual(response.status_code, 200)
                self.assertIn('data-progress-test checked', response.json()['html'])
                self.assertIn(test.title() + ' Test Passed', response.json()['html'])
                other = next(row for row in certificate_progress(self.other)[certificate]
                             if row['key'] == requirement)
                self.assertFalse(other['manual'])
        # Clearing one checkbox must not alter another test or certificate.
        self.client.post(self.url, {**self.payload, 'requirement': 'private:knowledge-test-passed', 'action': 'clear'},
                         HTTP_ACCEPT='application/json')
        self.assertFalse(CertificateRequirementCompletion.objects.filter(
            user=self.user, requirement='private:knowledge-test-passed').exists())
        self.assertEqual(CertificateRequirementCompletion.objects.filter(user=self.user).count(), 7)
        page = self.client.get(reverse('training'), {'tab': 'certificates'})
        self.assertContains(page, 'data-progress-test checked', count=7)

    def test_section_checkmark_requires_all_items_including_both_tests_and_clears_live(self):
        from .certificate_requirements import MANUAL_CHOICES
        from .certificate_progress import certificate_completion
        today = date.today()
        CertificateRequirementCompletion.objects.bulk_create([
            CertificateRequirementCompletion(user=self.user, aircraft_category='A', requirement=key, completed_on=today)
            for key, _ in MANUAL_CHOICES if key.startswith('private:') and key != 'private:practical-test-passed'])
        self.assertFalse(certificate_completion(certificate_progress(self.user))['private'])
        response = self.client.post(self.url,
            {**self.payload, 'requirement': 'private:practical-test-passed'}, HTTP_ACCEPT='application/json')
        self.assertEqual(response.json()['certificate'], 'private')
        self.assertTrue(response.json()['complete'])
        page = self.client.get(reverse('training'), {'tab': 'certificates'})
        self.assertTrue(page.context['certificate_completion']['private'])
        self.assertFalse(page.context['certificate_completion']['instrument'])
        self.assertContains(page, 'data-certificate-complete="private"')
        for key in ('private:knowledge-test-passed', 'private:solo-flight-time'):
            response = self.client.post(self.url, {**self.payload, 'requirement': key, 'action': 'clear'},
                                        HTTP_ACCEPT='application/json')
            self.assertFalse(response.json()['complete'])
            self.client.post(self.url, {**self.payload, 'requirement': key}, HTTP_ACCEPT='application/json')
        self.assertFalse(certificate_completion(certificate_progress(self.other))['private'])

    def test_all_manual_items_return_a_rendered_async_result(self):
        from .certificate_requirements import AIRPLANE_REQUIREMENT_KEYS
        for requirement in AIRPLANE_REQUIREMENT_KEYS:
            with self.subTest(requirement=requirement):
                response = self.client.post(self.url, {**self.payload, 'requirement': requirement},
                                            HTTP_ACCEPT='application/json')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['requirement'], requirement)
                self.assertIn(' checked' if requirement.endswith('-test-passed') else 'Confirmed', response.json()['html'])

    def test_async_render_failure_rolls_back_change(self):
        from unittest.mock import patch
        with patch('endorsement.certificate_views.render_to_string', side_effect=RuntimeError('render failed')):
            with self.assertRaises(RuntimeError):
                self.client.post(self.url, self.payload, HTTP_ACCEPT='application/json')
        self.assertFalse(CertificateRequirementCompletion.objects.filter(user=self.user).exists())


class TowerReferenceProgressTests(TestCase):
    def test_current_reference_overrides_stale_pickled_status_in_one_query(self):
        from .certificate_progress import attach_tower_airports, tower_candidate
        airport = MapData.objects.create(icao='KTST', has_control_tower=False)
        stale = SimpleNamespace(pk=airport.pk, has_control_tower=True)
        rows = [dict(route='KTST-KTST', route_data=[stale, stale]),
                dict(route='KTST-KTST', route_data=[stale, SimpleNamespace(pk=99999999)]),
                dict(route='KTST-KTST', route_data=[SimpleNamespace(has_control_tower=True)] * 2)]
        with self.assertNumQueries(1):
            attach_tower_airports(rows)
        self.assertFalse(any(tower_candidate(row) for row in rows))
        MapData.objects.filter(pk=airport.pk).update(has_control_tower=True)
        attach_tower_airports(rows)
        self.assertTrue(tower_candidate(rows[0]))
        self.assertFalse(tower_candidate(rows[1]))
        self.assertFalse(tower_candidate(rows[2]))
