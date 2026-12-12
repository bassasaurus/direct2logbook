from flights.tests.factories import with_part_91_default
from datetime import date

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from flights.forms import AircraftForm, FlightForm, TailNumberForm
from flights.models import Aircraft, Flight, MapData, TailNumber


@override_settings(SECURE_SSL_REDIRECT=False)
class RecordValidationParityTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = with_part_91_default(get_user_model().objects.create_user(username='validation'))
        cls.aircraft = Aircraft.objects.create(
            user=cls.user, aircraft_type='C172', piston=True, turbine=True,
        )
        cls.tailnumber = TailNumber.objects.create(
            user=cls.user, aircraft=cls.aircraft, registration='LEGACY123',
        )
        cls.flight = Flight.objects.create(
            user=cls.user, aircraft_type=cls.aircraft, registration=cls.tailnumber,
            date=date(2026, 1, 1), duration='1.0', route='KJFK',
            simulator=True, cross_country=False, legacy_device_metadata=True,
        )
        MapData.objects.create(icao='KJFK', iata='JFK', name='John F Kennedy', country='United States')

    def setUp(self):
        self.client.force_authenticate(self.user)
        self.flight_data = {'date': '01/01/2026', 'duration': '1.0', 'route': 'KJFK'}
        self.web_flight_data = {
            **self.flight_data, 'aircraft_type': self.aircraft.pk, 'registration': self.tailnumber.pk,
        }
        self.api_flight_data = {
            **self.flight_data, 'aircraft_type': 'C172', 'registration': 'LEGACY123',
        }

    def test_new_flight_rejects_invalid_combinations_in_form_and_api(self):
        for values, field in (
            ({}, 'pilot_in_command'),
            ({'solo': True}, 'landings_day'),
            ({'pilot_in_command': True, 'simulator': True, 'cross_country': True}, 'cross_country'),
        ):
            with self.subTest(field=field):
                form = FlightForm(data={**self.web_flight_data, **values}, user=self.user)
                self.assertIn(field, form.errors)
                response = self.client.post('/api/flights/', {**self.api_flight_data, **values}, format='json')
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(field, response.data)

    def test_cfi_alone_is_a_valid_role_in_form_and_api(self):
        form = FlightForm(data={**self.web_flight_data, 'instructor': True}, user=self.user)
        self.assertTrue(form.is_valid(), form.errors)
        response = self.client.post('/api/flights/',
            {**self.api_flight_data, 'instructor': True}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        flight = Flight.objects.get(pk=response.data['id'])
        self.assertTrue(flight.instructor)
        self.assertFalse(flight.pilot_in_command)
        self.assertFalse(flight.second_in_command)

    def test_api_rejects_clearing_last_role_but_accepts_switch_to_cfi(self):
        response = self.client.post('/api/flights/',
            {**self.api_flight_data, 'pilot_in_command': True}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        url = f"/api/flights/{response.data['id']}/"
        response = self.client.patch(url, {'pilot_in_command': False}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('pilot_in_command', response.data)
        response = self.client.patch(url,
            {'pilot_in_command': False, 'instructor': True}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        response = self.client.patch(url, {'instructor': False}, format='json')
        self.assertEqual(response.status_code, 400, response.data)

    def test_imported_pic_sic_combination_survives_unrelated_edits(self):
        # Imported combinations remain reviewable; do not add a global ban.
        response = self.client.post('/api/flights/',
            {**self.api_flight_data, 'pilot_in_command': True, 'second_in_command': True}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        flight = Flight.objects.get(pk=response.data['id'])
        form = FlightForm(data={**self.web_flight_data, 'pilot_in_command': True,
            'second_in_command': True, 'remarks': 'Reviewed imported entry'}, instance=flight, user=self.user)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        flight.refresh_from_db()
        self.assertTrue(flight.pilot_in_command)
        self.assertTrue(flight.second_in_command)

    def test_night_time_and_night_landings_do_not_block_each_other(self):
        for values in ({'landings_night': 1}, {'night': 0.5}):
            with self.subTest(values=values):
                form = FlightForm(
                    data={**self.web_flight_data, 'pilot_in_command': True, **values}, user=self.user,
                )
                self.assertTrue(form.is_valid(), form.errors)
                response = self.client.post(
                    '/api/flights/', {**self.api_flight_data, 'pilot_in_command': True, **values}, format='json',
                )
                self.assertEqual(response.status_code, 201, response.data)

    def test_legacy_flight_allows_unrelated_edits_but_checks_landing_changes(self):
        form = FlightForm(
            data={**self.web_flight_data, 'simulator': True, 'cross_country': False, 'remarks': 'Edited',
                  'device_type': 'FFS', 'device_id': 'LEGACY-SIM'},
            instance=self.flight, user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        url = f'/api/flights/{self.flight.pk}/'
        response = self.client.patch(url, {'solo': True, 'landings_day': 1}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        response = self.client.patch(url, {'landings_day': ''}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('landings_day', response.data)
        self.flight.refresh_from_db()
        self.assertEqual(self.flight.landings_day, 1)
        self.assertFalse(self.flight.cross_country)

    def test_web_api_and_csv_share_flight_rules(self):
        from csv_app.tests.test_atomic_import import content, row
        from csv_app.validation import CSVValidationError, parse_csv
        from flights.duration import DURATION_LIMIT_MESSAGE

        # The file adapter parses role hours and strings; the other adapters
        # parse booleans/fields. All three must enforce the same domain rules.
        cases = (
            ({'duration': '60.1'}, {'4': '60.1'}, 'duration', DURATION_LIMIT_MESSAGE),
            ({'night': '1.1'}, {'8': '1.1'}, 'night', 'Night cannot exceed Duration.'),
            ({'instrument': '1.1'}, {'9': '1.1'}, 'instrument', 'Cannot exceed duration.'),
            ({'simulated_instrument': '1.1'}, {'13': '1.1'}, 'simulated_instrument', 'Cannot exceed duration.'),
            ({'instrument': '.6', 'simulated_instrument': '.5'}, {'9': '.6', '13': '.5'},
             'instrument', 'Combined instrument time cannot exceed Duration.'),
            ({'pilot_in_command': False}, {'5': '0'}, 'pilot_in_command',
             'Select PIC, SIC, Solo, Dual Received, or CFI.'),
            ({'solo': True}, {'16': '1'}, 'landings_day', 'Enter Day or Night landings for Solo.'),
        )
        base_csv = {'0': '2026-01-01', '2': 'LEGACY123', '3': 'KJFK', '4': '1.0',
                    '5': '1', '7': '0', '8': '0', '9': '0', '10': '0', '11': '0'}
        for values, cells, field, message in cases:
            with self.subTest(field=field, values=values):
                form = FlightForm(user=self.user, data={**self.web_flight_data,
                    'pilot_in_command': True, **values})
                self.assertIn(message, form.errors[field])
                response = self.client.post('/api/flights/', {**self.api_flight_data,
                    'pilot_in_command': True, **values}, format='json')
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(message, response.data[field])
                with self.assertRaises(CSVValidationError) as error:
                    parse_csv(content([row(**{**base_csv, **cells})]))
                self.assertIn(message, str(error.exception))
                self.assertIn('Row 2:', str(error.exception))

        for roles, cells in (({'instructor': True}, {'14': '1'}),
                             ({'pilot_in_command': True, 'second_in_command': True},
                              {'5': '1', '6': '1'})):
            with self.subTest(roles=roles):
                form = FlightForm(user=self.user, data={**self.web_flight_data, **roles})
                self.assertTrue(form.is_valid(), form.errors)
                response = self.client.post('/api/flights/',
                    {**self.api_flight_data, **roles}, format='json')
                self.assertEqual(response.status_code, 201, response.data)
                parsed, _ = parse_csv(content([row(**{**base_csv, '5': '0', **cells})]))
                for role in roles:
                    self.assertTrue(parsed[0][role])

    def test_new_aircraft_requires_classification_engine_and_weight(self):
        response = self.client.post('/api/aircraft/', {'aircraft_type': 'H125'}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        # Class becomes required only after a category with class ratings is chosen.
        self.assertEqual(set(response.data), {'aircraft_category', 'engine', 'weight_category'})
        response = self.client.post('/api/aircraft/', {'aircraft_type': 'H125', 'aircraft_category': 'R'}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('aircraft_class', response.data)
        form = AircraftForm(data={
            'aircraft_type': 'H125', 'aircraft_category': 'R', 'aircraft_class': 'SEL',
            'engine': 'turbine', 'weight_category': 'small',
        })
        self.assertIn('aircraft_class', form.errors)

    def test_aircraft_form_preserves_untouched_legacy_flags(self):
        form = AircraftForm(data={'aircraft_type': 'C172', 'high_performance': True}, instance=self.aircraft)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.aircraft.refresh_from_db()
        self.assertTrue(self.aircraft.high_performance)
        self.assertTrue(self.aircraft.piston)
        self.assertTrue(self.aircraft.turbine)
        url = f'/api/aircraft/{self.aircraft.pk}/'
        response = self.client.patch(url, {'aircraft_category': 'A'}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('aircraft_class', response.data)
        response = self.client.patch(url, {'piston': False}, format='json')
        self.assertEqual(response.status_code, 200, response.data)

    def test_tailnumber_enforces_new_values_and_preserves_legacy_values(self):
        response = self.client.post('/api/tailnumbers/', {'aircraft': 'C172', 'registration': 'N1'}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(set(response.data), {'registration'})
        # A legacy tail may be reassigned only once no flights depend on it.
        self.flight.delete()
        replacement = Aircraft.objects.create(user=self.user, aircraft_type='C182')
        form = TailNumberForm(
            data={'registration': 'LEGACY123', 'aircraft': replacement.pk, 'operating_rules': 'is_91'},
            instance=self.tailnumber, user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        url = f'/api/tailnumbers/{self.tailnumber.pk}/'
        response = self.client.patch(url, {'registration': 'X' * 10}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('registration', response.data)
        response = self.client.patch(url, {'is_91': True}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        response = self.client.patch(url, {'is_91': False}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
