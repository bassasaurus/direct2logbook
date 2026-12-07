from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase, override_settings
from django.urls import reverse
from django.utils.text import slugify
from flights.models import Aircraft, TailNumber, Flight
from flights.tests.factories import with_part_91_default
from .certificate_category_catalog import CATEGORY_REQUIREMENTS
from .certificate_category_progress import evaluate_category
from .certificate_progress import certificate_progress, certificate_completion
from .certificate_requirements import allowed_requirements, normalize_selection, TEST_CONFIRMATION_ITEMS
from .models import CertificateRequirementCompletion

TODAY = date(2026, 12, 2)


def flight(**changes):
    row = dict(pk=1, logbook_number=1, date=TODAY, route='AAA-BBB', route_data=[
        SimpleNamespace(latitude=0, longitude=0), SimpleNamespace(latitude=0, longitude=2)],
        duration=D('1'), simulator=False, dual=False, solo=False, pilot_in_command=True,
        cross_country=True, night=D('0'), instrument=D('0'), simulated_instrument=D('0'),
        landings_day=1, landings_night=0, night_full_stop_count=None,
        aircraft_type__aircraft_category='R', aircraft_type__aircraft_class='HELO')
    row.update(changes)
    return row


def item(progress, certificate, label):
    return next(row for row in progress[certificate] if row['label'] == label)


class CategoryRequirementsTests(SimpleTestCase):
    def evaluate(self, rows=(), category='R', aircraft_class='HELO', pathway='', approaches=None):
        return evaluate_category(rows, approaches or {}, TODAY, category, aircraft_class, pathway)

    def test_tower_requirements_use_reference_status_and_never_auto_confirm(self):
        for category, aircraft_class, certificate, label in (
            ('R', 'HELO', 'private', 'Solo towered-airport full stops'),
            ('R', 'GYRO', 'private', 'Solo towered-airport full stops'),
            ('PL', '', 'private', 'Solo towered-airport full stops'),
            ('PL', '', 'commercial', 'Solo / PIC-duty night towered takeoffs / landings')):
            for status in (True, False, None):
                with self.subTest(category=category, aircraft_class=aircraft_class, status=status):
                    row = flight(solo=True, landings_day=3, landings_night=10, night=D('1'),
                        aircraft_type__aircraft_category=category, aircraft_type__aircraft_class=aircraft_class,
                        _tower_airports=[SimpleNamespace(has_control_tower=status)] * 2)
                    result = item(self.evaluate([row], category, aircraft_class), certificate, label)
                    self.assertEqual(result['logged'], ('10' if certificate == 'commercial' else '3') if status is True else '0')
                    self.assertTrue(result['confirmation_required'])
                    self.assertFalse(result['met'])

    def test_glider_flight_counts_link_records_once_not_landing_counts(self):
        rows = [flight(pk=1, landings_day=99, aircraft_type__aircraft_category='GL', aircraft_type__aircraft_class='GL'),
                flight(pk=2, landings_day=0, aircraft_type__aircraft_category='GL', aircraft_type__aircraft_class='GL'),
                flight(pk=3, simulator=True, aircraft_type__aircraft_category='GL', aircraft_type__aircraft_class='GL')]
        progress = self.evaluate(rows, category='GL', aircraft_class='', pathway='standard')
        flight_specs = [spec for spec in CATEGORY_REQUIREMENTS[('GL', '', 'standard')]['private']
                        if spec['kind'] == 'flights' and not spec.get('filters')]
        self.assertTrue(flight_specs)
        for spec in flight_specs:
            result = item(progress, 'private', spec['label'])
            self.assertEqual(result['logged'], '2')
            self.assertEqual([result['flight']['pk'], *[r['pk'] for r in result['other_flights']]], [2, 1])

    def test_each_supported_category_class_and_path_has_only_applicable_certificates(self):
        for selection in CATEGORY_REQUIREMENTS:
            with self.subTest(selection=selection):
                result = self.evaluate(category=selection[0], aircraft_class=selection[1], pathway=selection[2])
                self.assertEqual(set(result), set(CATEGORY_REQUIREMENTS[selection]))
                self.assertEqual(normalize_selection(*selection), selection)
                expected = {cert + ':' + slugify(row['label']) for cert, rows in result.items() for row in rows}
                self.assertEqual(allowed_requirements(*selection), expected)
                for rows in result.values():
                    for label in TEST_CONFIRMATION_ITEMS:
                        self.assertFalse(next(r for r in rows if r['label'] == label)['met'])
        for selection in [('GL', '', 'standard'), ('LTA', 'AIRSHIP', ''), ('LTA', 'BALLOON', 'heated'), ('R', 'GYRO', '')]:
            result = self.evaluate(category=selection[0], aircraft_class=selection[1], pathway=selection[2])
            self.assertNotIn('atp', result)
            self.assertNotIn('instrument', result)

    def test_faa_hour_targets_for_helicopter_gyroplane_powered_lift_and_airship(self):
        cases = [
            (('R','HELO',''), 'private', 'Total flight time', '40 hr'),
            (('R','HELO',''), 'commercial', 'Total pilot flight time', '150 hr'),
            (('R','HELO',''), 'commercial', 'PIC time in selected class', '35 hr'),
            (('R','HELO',''), 'atp', 'Total pilot flight time', '1200 hr'),
            (('R','HELO',''), 'atp', 'Helicopter flight time', '200 hr'),
            (('R','HELO',''), 'atp', 'Instrument time in flight', '50 hr'),
            (('R','GYRO',''), 'commercial', 'Time in selected class', '25 hr'),
            (('R','GYRO',''), 'commercial', 'View-limiting instrument training', '2.5 hr'),
            (('PL','',''), 'commercial', 'Total pilot flight time', '250 hr'),
            (('PL','',''), 'commercial', 'Powered-lift view-limiting instrument training', '5 hr'),
            (('PL','',''), 'atp', 'Total pilot flight time', '1500 hr'),
            (('LTA','AIRSHIP',''), 'private', 'Airship flight training', '25 hr'),
            (('LTA','AIRSHIP',''), 'commercial', 'Instrument time', '40 hr'),
            (('LTA','AIRSHIP',''), 'commercial', 'Airship instrument time in flight', '10 hr'),
        ]
        for selection, cert, label, expected in cases:
            with self.subTest(selection=selection, label=label):
                result = self.evaluate(category=selection[0], aircraft_class=selection[1], pathway=selection[2])
                self.assertEqual(item(result, cert, label)['required'], expected)
        gyro = self.evaluate(category='R', aircraft_class='GYRO')
        self.assertNotIn('Training by reference to instruments', [r['label'] for r in gyro['private']])
        self.assertNotIn('Nighttime training cross-country', [r['label'] for r in gyro['commercial']])

    def test_selected_class_and_aircraft_totals_exclude_devices_future_and_other_classes(self):
        rows = [flight(dual=True, duration=D('2'), instrument=D('0.5'), simulated_instrument=D('0.5')),
                flight(pk=2, duration=D('10'), dual=True, aircraft_type__aircraft_class='GYRO'),
                flight(pk=3, duration=D('20'), simulator=True, dual=True),
                flight(pk=4, duration=D('30'), date=date(2027,1,1), dual=True),
                flight(pk=5, duration=D('40'), aircraft_type__aircraft_category='LTA', aircraft_type__aircraft_class='BALLOON')]
        result = self.evaluate(rows)
        self.assertEqual(item(result, 'private', 'Flight training')['logged'], '2.0 hr')
        self.assertEqual(item(result, 'commercial', 'Time in selected class')['logged'], '2.0 hr')
        self.assertEqual(item(result, 'commercial', 'Powered-aircraft time')['logged'], '12.0 hr')
        self.assertEqual(item(result, 'private', 'Total flight time')['logged'], '52.0 hr')
        self.assertEqual(item(result, 'instrument', 'Actual / simulated instrument')['logged'], '1.0 hr')

    def test_rotorcraft_cross_country_is_strictly_over_25_nm_and_needs_landing_even_for_atp(self):
        for miles, landing, expected in [(25,1,'0.0 hr'), (25.1,1,'2.0 hr'), (26,0,'0.0 hr')]:
            row = flight(dual=True, duration=D('2'), landings_day=landing,
                         route_data=[SimpleNamespace(latitude=0,longitude=0), SimpleNamespace(latitude=0,longitude=miles/60.04054)])
            from unittest.mock import patch
            with patch('endorsement.certificate_progress._distance', return_value=miles):
                result = self.evaluate([row])
            self.assertEqual(item(result, 'private', 'Cross-country flight training')['logged'], expected)
            self.assertEqual(item(result, 'atp', 'Cross-country')['logged'], expected)

    def test_glider_paths_count_records_not_landings_and_exclude_lighter_than_air_prior_time(self):
        rows = [flight(aircraft_type__aircraft_category='GL', aircraft_type__aircraft_class='',
                       solo=True, landings_day=99, duration=D('2')),
                flight(pk=2, aircraft_type__aircraft_category='GL', aircraft_type__aircraft_class='', simulator=True, solo=True),
                flight(pk=3, aircraft_type__aircraft_category='A', aircraft_type__aircraft_class='SEL', duration=D('40')),
                flight(pk=4, aircraft_type__aircraft_category='LTA', aircraft_type__aircraft_class='BALLOON', duration=D('500'))]
        standard = self.evaluate(rows, 'GL', '', 'standard')
        prior = self.evaluate(rows, 'GL', '', 'experienced')
        self.assertEqual(item(standard, 'private', 'Solo glider flights / launches')['logged'], '1')
        self.assertEqual(item(standard, 'private', 'Glider flight time')['required'], '10 hr')
        self.assertEqual(item(prior, 'private', 'Glider flight time')['required'], '3 hr')
        self.assertEqual(item(prior, 'private', 'Heavier-than-air experience')['logged'], '42.0 hr')
        self.assertEqual(item(prior, 'commercial', 'Glider PIC flights')['required'], '20')
        self.assertEqual(item(standard, 'commercial', 'Glider PIC flights')['required'], '100')

    def test_glider_instruction_is_hours_or_flights_not_both(self):
        for rows in ([flight(aircraft_type__aircraft_category='GL', aircraft_type__aircraft_class='', dual=True, duration=D('3'))],
                     [flight(pk=i, aircraft_type__aircraft_category='GL', aircraft_type__aircraft_class='', dual=True, duration=D('.1')) for i in range(10)]):
            row = item(self.evaluate(rows, 'GL', '', 'standard'), 'commercial', 'Glider instructor training')
            self.assertTrue(row['review'])
            self.assertFalse(row['met'])

    def test_balloon_paths_require_confirmation_of_type_and_ascent_above_launch(self):
        row = flight(aircraft_type__aircraft_category='LTA', aircraft_type__aircraft_class='BALLOON', dual=True, solo=True, duration=D('12'))
        heated = self.evaluate([row], 'LTA', 'BALLOON', 'heated')
        gas = self.evaluate([row], 'LTA', 'BALLOON', 'gas')
        self.assertEqual(item(heated, 'private', 'Balloon flight training')['logged'], '12.0 hr')
        self.assertFalse(item(heated, 'private', 'Balloon flight training')['met'])
        self.assertIn('2,000', item(heated, 'private', 'Controlled ascent')['required'])
        self.assertIn('3,000', item(gas, 'private', 'Controlled ascent')['required'])
        self.assertIn('5,000', item(gas, 'commercial', 'Controlled ascent')['required'])
        self.assertEqual(item(gas, 'private', 'Two-hour gas-balloon flights')['required'], '2')
        self.assertEqual(item(gas, 'private', 'Recent practical-test preparation flights')['required'], '1')
        self.assertEqual(item(heated, 'private', 'Recent practical-test preparation flights')['required'], '2')
        self.assertFalse(item(gas, 'private', 'Controlled ascent')['met'])

    def test_cross_country_candidates_keep_links_but_need_confirmation(self):
        rows = [flight(pk=21, logbook_number=12, dual=True, night=D('2'), duration=D('2')),
                flight(pk=22, logbook_number=13, dual=True, night=D('2'), duration=D('2'))]
        result = self.evaluate(rows)
        row = item(result, 'private', 'Night training cross-country')
        self.assertFalse(row['met'])
        self.assertTrue(row['review'])
        self.assertEqual({row['flight']['pk'], *[r['pk'] for r in row['other_flights']]}, {21,22})
        # Helicopter long solo flight needs landings, not the airplane's full stops.
        solo = flight(solo=True, landings_day=0, landings_night=3, night_full_stop_count=0,
                      route='AAA-BBB-CCC', route_data=[SimpleNamespace(latitude=0,longitude=v) for v in (0,1,2)])
        self.assertIsNotNone(item(self.evaluate([solo]), 'private', 'Solo long cross-country')['flight'])

    def test_instrument_helicopter_and_powered_lift_routes_use_100_and_250_nm(self):
        row = flight(dual=True)
        approaches = {1: [{'approach_type': a} for a in ('ILS','VOR','RNAV')]}
        self.assertIsNotNone(item(self.evaluate([row], approaches=approaches), 'instrument', 'IFR training cross-country')['flight'])
        row.update(aircraft_type__aircraft_category='PL', aircraft_type__aircraft_class='')
        self.assertIsNone(item(self.evaluate([row], 'PL', '', '', approaches), 'instrument', 'IFR training cross-country')['flight'])


@override_settings(SECURE_SSL_REDIRECT=False)
class CategoryCompletionTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('category-progress'))
        self.other = with_part_91_default(get_user_model().objects.create_user('category-progress-other'))
        self.client.force_login(self.user)
        self.url = reverse('certificate_requirement_completion')

    def post(self, selection, requirement, action='complete'):
        return self.client.post(self.url, dict(category=selection[0], aircraft_class=selection[1], pathway=selection[2],
                                             requirement=requirement, action=action), HTTP_ACCEPT='application/json')

    def test_all_displayed_items_save_for_each_category_class_and_path(self):
        for selection in CATEGORY_REQUIREMENTS:
            with self.subTest(selection=selection):
                before = certificate_progress(self.user, selection[0], aircraft_class=selection[1], pathway=selection[2])
                for rows in before.values():
                    for row in rows:
                        response = self.post(selection, row['key'])
                        self.assertEqual(response.status_code, 200, (selection, row['key']))
                after = certificate_progress(self.user, selection[0], aircraft_class=selection[1], pathway=selection[2])
                self.assertTrue(all(certificate_completion(after).values()))
                for certificate, rows in after.items():
                    for row, original in zip(rows, before[certificate]):
                        self.assertEqual(row['logged'], original['logged'])
                        self.assertTrue(row['manual'])
                other = certificate_progress(self.other, selection[0], aircraft_class=selection[1], pathway=selection[2])
                self.assertFalse(any(certificate_completion(other).values()))
                page = self.client.get(reverse('training'), dict(tab='certificates', category=selection[0], aircraft_class=selection[1], pathway=selection[2]))
                self.assertEqual(page.status_code, 200)
                self.assertEqual(set(page.context['certificate_progress']), set(before))
                for section in page.context['certificate_sections']:
                    self.assertContains(page, 'id="certificate-' + section['key'] + '"')
                    self.assertContains(page, section['source_url'])

    def test_confirmation_scope_separates_classes_paths_and_airplane_records(self):
        key = 'private:knowledge-test-passed'
        for selection in [('A','',''), ('R','HELO',''), ('R','GYRO',''), ('GL','','standard'), ('GL','','experienced'), ('LTA','BALLOON','heated'), ('LTA','BALLOON','gas')]:
            self.assertEqual(self.post(selection, key).status_code, 200)
        self.assertEqual(CertificateRequirementCompletion.objects.filter(user=self.user, requirement=key).count(), 7)
        self.post(('R','GYRO',''), key, 'clear')
        self.assertEqual(CertificateRequirementCompletion.objects.filter(user=self.user, requirement=key).count(), 6)
        self.assertTrue(CertificateRequirementCompletion.objects.filter(user=self.user, aircraft_class='HELO', requirement=key).exists())

    def test_invalid_scope_or_nonexistent_rating_cannot_be_confirmed(self):
        for selection, key in [
            (('R','GYRO',''), 'instrument:knowledge-test-passed'),
            (('LTA','AIRSHIP',''), 'atp:knowledge-test-passed'),
            (('GL','','standard'), 'instrument:knowledge-test-passed'),
            (('R','BALLOON',''), 'private:knowledge-test-passed'),
            (('GL','','gas'), 'private:knowledge-test-passed'),
            (('A','',''), 'private:controlled-ascent'),
        ]:
            self.assertEqual(self.post(selection, key).status_code, 400)
        self.assertFalse(CertificateRequirementCompletion.objects.exists())

    def test_database_totals_are_owner_and_class_scoped_and_new_checklists_keep_test_results_separate(self):
        for user, klass, duration in [(self.user,'HELO',D('2')), (self.user,'GYRO',D('5')), (self.other,'HELO',D('40'))]:
            aircraft = Aircraft.objects.create(user=user, aircraft_type='TEST'+klass, aircraft_category='R', aircraft_class=klass)
            tail = TailNumber.objects.create(user=user, aircraft=aircraft, registration='N'+str(aircraft.pk))
            Flight.objects.create(user=user, aircraft_type=aircraft, registration=tail, date=TODAY, route='AAA-BBB', duration=duration, dual=True)
        result = certificate_progress(self.user, 'R', today=TODAY, aircraft_class='HELO')
        self.assertEqual(item(result, 'private', 'Flight training')['logged'], '2.0 hr')
        self.assertEqual(item(result, 'private', 'Total flight time')['logged'], '7.0 hr')
        for label in TEST_CONFIRMATION_ITEMS:
            self.assertFalse(item(result, 'private', label)['manual'])
