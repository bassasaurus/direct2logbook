import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from csv_app.forms import RowCorrectionForm
from csv_app.rows import stage_rows, validate_rows
from csv_app.tests.airport_fixtures import seed_airports
from csv_app.tests.test_atomic_import import content, row
from csv_app.validation import CSVValidationError, parse_csv
from flights.forms import AircraftForm
from flights.models import Aircraft, AircraftTotal


TYPE = 'ABCDEFGHIJKLMNO'


@override_settings(SECURE_SSL_REDIRECT=False)
class AircraftTypeLengthTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('long-aircraft-type')
        self.values = {'aircraft_type': TYPE, 'aircraft_category': 'A',
                       'aircraft_class': 'SEL', 'piston': True, 'small': True}

    def test_web_form_and_summary_store_fifteen_characters(self):
        form = AircraftForm(data=self.values, user=self.user)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.fields['aircraft_type'].widget.attrs['maxlength'], '15')
        aircraft = form.save(commit=False)
        aircraft.user = self.user
        aircraft.save()
        aircraft.refresh_from_db()
        self.assertEqual(aircraft.aircraft_type, TYPE)
        summary = AircraftTotal.objects.create(user=self.user, aircraft_type=TYPE)
        summary.refresh_from_db()
        self.assertEqual(summary.aircraft_type, TYPE)
        form = AircraftForm(data={**self.values, 'aircraft_type': TYPE + 'P'}, user=self.user)
        self.assertFalse(form.is_valid())
        self.assertIn('aircraft_type', form.errors)

    def test_mobile_sync_and_default_preference_accept_the_long_designator(self):
        client = APIClient()
        client.force_authenticate(self.user)
        response = client.post('/api/mobile/aircraft-sync/', {
            'operation_id': str(uuid.uuid4()), 'action': 'create', 'data': self.values}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['record']['aircraft_type'], TYPE)
        revision = client.get('/api/mobile/default-aircraft/').data['revision']
        response = client.post('/api/mobile/default-aircraft/', {
            'operation_id': str(uuid.uuid4()), 'action': 'update', 'base_revision': revision,
            'data': {'aircraft_type': TYPE}}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['record']['aircraft_type'], TYPE)
        response = client.post('/api/mobile/aircraft-sync/', {
            'operation_id': str(uuid.uuid4()), 'action': 'create',
            'data': {**self.values, 'aircraft_type': TYPE + 'P'}}, format='json')
        self.assertEqual(response.status_code, 400, response.data)

    def test_csv_parser_and_corrections_use_the_same_limit(self):
        seed_airports()
        text = content([row(**{'1': TYPE})])
        self.assertEqual(parse_csv(text)[0][0]['aircraft'], TYPE)
        staged = stage_rows(text)
        self.assertNotIn('aircraft', validate_rows(self.user, staged, 'unambiguous').get(2, {}))
        form = RowCorrectionForm(data_rows=staged)
        self.assertEqual(form.fields['row_2_1'].max_length, 15)
        self.assertEqual(form.fields['custom_row_2_1'].max_length, 15)
        self.assertEqual(form.fields['row_2_2'].max_length, 10)
        with self.assertRaises(CSVValidationError):
            parse_csv(content([row(**{'1': TYPE + 'P'})]))
        staged = stage_rows(content([row(**{'1': TYPE + 'P'})]))
        self.assertIn('aircraft', validate_rows(self.user, staged, 'unambiguous')[2])
