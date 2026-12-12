from datetime import date
from types import SimpleNamespace
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase
from flights.models import Aircraft, Flight, TailNumber
from flights.tests.factories import with_part_91_default
from csv_app.tests.airport_fixtures import seed_airports
from csv_app.tests.record_fixtures import seed_records
from csv_app.csv_import import csv_import
from csv_app.tests.test_atomic_import import content, row
from csv_app.validation import CSVValidationError


@override_settings(SECURE_SSL_REDIRECT=False)
class RelationshipWorkflowTests(APITestCase):
    def setUp(self):
        seed_airports()
        self.user=with_part_91_default(get_user_model().objects.create_user('relations-workflow'))
        self.aircraft,self.tail=seed_records(self.user)
        self.second=Aircraft.objects.create(user=self.user,aircraft_type='B737')
        self.second_tail=TailNumber.objects.create(user=self.user,aircraft=self.second,registration='N737NEW')
        self.client.force_authenticate(self.user)
        self.data=dict(date='11/30/2026',duration='1.5',aircraft_type='C172',registration='N12345',
            route='KIAH-KCLL',pilot_in_command=True,operating_rule='91')

    def test_pair_can_be_changed_together_but_not_one_field_at_a_time(self):
        response=self.client.post('/api/flights/',self.data,format='json')
        self.assertEqual(response.status_code,201,response.data)
        flight=Flight.objects.get(pk=response.data['id'])
        url=f'/api/flights/{flight.pk}/'
        for changes in ({'aircraft_type':'B737'},{'registration':'N737NEW'},{'registration':''}):
            response=self.client.patch(url,changes,format='json')
            self.assertEqual(response.status_code,400,response.data)
            flight.refresh_from_db()
            self.assertEqual((flight.aircraft_type_id,flight.registration_id),(self.aircraft.pk,self.tail.pk))
        response=self.client.patch(url,{'aircraft_type':'B737','registration':'N737NEW'},format='json')
        self.assertEqual(response.status_code,200,response.data)
        flight.refresh_from_db()
        self.assertEqual((flight.aircraft_type_id,flight.registration_id),(self.second.pk,self.second_tail.pk))

    def test_new_device_requires_metadata_but_historical_device_remains_unchanged(self):
        data={**self.data,'simulator':True,'registration':None,'route':'','operating_rule':''}
        response=self.client.post('/api/flights/',data,format='json')
        self.assertEqual(response.status_code,400,response.data)
        self.assertIn('device_type',response.data)
        response=self.client.post('/api/flights/',{**data,'device_type':'FFS','device_id':'S-737'},format='json')
        self.assertEqual(response.status_code,201,response.data)
        self.assertIsNone(Flight.objects.get(pk=response.data['id']).registration_id)
        legacy=Flight.objects.create(user=self.user,aircraft_type=self.aircraft,registration=self.tail,
            date=date(2020,1,1),duration='1.5',route='',simulator=True,operating_rule='',pilot_in_command=True,legacy_device_metadata=True)
        response=self.client.patch(f'/api/flights/{legacy.pk}/',{'remarks':'Corrected notes'},format='json')
        self.assertEqual(response.status_code,200,response.data)
        legacy.refresh_from_db()
        self.assertEqual((legacy.device_type,legacy.device_id,legacy.registration_id),('','',self.tail.pk))

    @patch('csv_app.orchestration.notifications.email_confirmation')
    def test_conflicting_csv_pair_rolls_back_all_rows_and_does_not_reassign_tailnumber(self,_email):
        text=content([row(),row(**{'1':'B737','2':'N12345'})])
        with self.assertRaises(CSVValidationError):
            csv_import.run(SimpleNamespace(user=self.user),text)
        self.assertFalse(Flight.objects.filter(user=self.user).exists())
        self.tail.refresh_from_db()
        self.assertEqual(self.tail.aircraft_id,self.aircraft.pk)

    def test_obsolete_saved_relationship_error_flags_are_removed(self):
        fields={field.name for field in Flight._meta.fields}
        self.assertNotIn('aircraft_type_error',fields)
        self.assertNotIn('registration_error',fields)
