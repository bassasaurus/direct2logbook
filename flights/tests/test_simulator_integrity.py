from datetime import date
from types import SimpleNamespace
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import override_settings
from rest_framework.test import APITestCase
from flights.models import Aircraft, Flight
from flights.forms import FlightForm
from flights.tests.factories import with_part_91_default
from csv_app.tests.airport_fixtures import seed_airports
from csv_app.tests.record_fixtures import seed_records
from csv_app.tests.test_atomic_import import content, device_row
from csv_app.csv_import import csv_import
from csv_app.validation import CSVValidationError


@override_settings(SECURE_SSL_REDIRECT=False)
class SimulatorIntegrityTests(APITestCase):
    def setUp(self):
        seed_airports()
        self.user=with_part_91_default(get_user_model().objects.create_user('sim-integrity'))
        self.aircraft,self.tail=seed_records(self.user)
        self.client.force_authenticate(self.user)
        self.data=dict(date='11/30/2026',duration='1.5',aircraft_type='C172',registration=None,
            route='',pilot_in_command=True,operating_rule='',simulator=True,device_type='FFS',device_id='TRAINER-1')

    def web_form(self,data):
        return FlightForm(user=self.user,data={**data,'aircraft_type':self.aircraft.pk})

    def test_all_device_types_and_atd_subtypes_save_without_tailnumber_and_trim_id(self):
        for kind,level in [('FFS',''),('FTD',''),('ATD','BATD'),('ATD','AATD')]:
            data={**self.data,'device_type':kind,'atd_type':level,'device_id':'  TRAINER-1  '}
            form=self.web_form(data)
            self.assertTrue(form.is_valid(),form.errors)
            response=self.client.post('/api/flights/',data,format='json')
            self.assertEqual(response.status_code,201,response.data)
            flight=Flight.objects.get(pk=response.data['id'])
            self.assertEqual((flight.device_type,flight.atd_type,flight.device_id),(kind,level,'TRAINER-1'))
            self.assertIsNone(flight.registration_id)
            self.assertFalse(flight.legacy_device_metadata)

    def test_web_and_api_reject_invalid_classification_and_credit_prerequisites_before_save(self):
        for fields,error in [({'device_id':'  '},'device_id'),({'device_type':'ATD'},'atd_type'),
            ({'atd_type':'BATD'},'atd_type'),({'device_type':'ATD','atd_type':'OTHER'},'atd_type'),
            ({'instrument_credit_eligible':True},'dual'),
            ({'instrument_credit_eligible':True,'dual':True},'simulated_instrument'),
            ({'instrument_credit_eligible':True,'dual':True,'simulated_instrument':'1.6'},'simulated_instrument')]:
            with self.subTest(fields=fields):
                data={**self.data,**fields}
                form=self.web_form(data)
                self.assertFalse(form.is_valid())
                self.assertIn(error,form.errors)
                response=self.client.post('/api/flights/',data,format='json')
                self.assertEqual(response.status_code,400,response.data)
                self.assertIn(error,response.data)
                self.assertFalse(Flight.objects.filter(user=self.user).exists())

    def test_nonairplane_instrument_credit_rejected_without_disallowing_practice(self):
        rotor=Aircraft.objects.create(user=self.user,aircraft_type='R44',aircraft_category='R',aircraft_class='HELO')
        data={**self.data,'aircraft_type':'R44','dual':True,'simulated_instrument':'1.0','instrument_credit_eligible':True}
        response=self.client.post('/api/flights/',data,format='json')
        self.assertEqual(response.status_code,400,response.data)
        self.assertIn('instrument_credit_eligible',response.data)
        data['instrument_credit_eligible']=False
        response=self.client.post('/api/flights/',data,format='json')
        self.assertEqual(response.status_code,201,response.data)

    def test_database_rejects_incomplete_devices_stale_actual_metadata_credit_and_xc(self):
        values=dict(user=self.user,aircraft_type=self.aircraft,registration=None,date=date(2026,11,30),
            duration='1.5',route='',simulator=True,operating_rule='',device_type='FFS',device_id='T1')
        cases=[{'device_type':''},{'device_id':' '},{'device_type':'ATD'}, {'atd_type':'AATD'},
            {'device_type':'ATD','atd_type':'NOPE'}, {'registration':self.tail}, {'cross_country':True},
            {'instrument_credit_eligible':True,'simulated_instrument':'1.0'},
            {'instrument_credit_eligible':True,'dual':True,'simulated_instrument':None},
            {'simulator':False,'registration':self.tail,'route':'KIAH-KCLL','operating_rule':'91'},
            {'legacy_device_metadata':True}]
        for fields in cases:
            with self.subTest(fields=fields),self.assertRaises(IntegrityError),transaction.atomic():
                Flight.objects.bulk_create([Flight(**{**values,**fields})])

    def test_classifying_a_historical_device_clears_legacy_exemption_and_tailnumber(self):
        legacy=Flight.objects.create(user=self.user,aircraft_type=self.aircraft,registration=self.tail,
            date=date(2020,1,1),duration='1.5',route='',simulator=True,operating_rule='',
            pilot_in_command=True,legacy_device_metadata=True)
        url=f'/api/flights/{legacy.pk}/'
        self.assertEqual(self.client.patch(url,{'remarks':'Existing session'},format='json').status_code,200)
        legacy.refresh_from_db()
        self.assertTrue(legacy.legacy_device_metadata)
        self.assertEqual(legacy.registration_id,self.tail.pk)
        response=self.client.patch(url,{'device_type':'FTD','device_id':'CLASSIFIED'},format='json')
        self.assertEqual(response.status_code,200,response.data)
        legacy.refresh_from_db()
        self.assertFalse(legacy.legacy_device_metadata)
        self.assertIsNone(legacy.registration_id)
        response=self.client.patch(url,{'device_type':'','device_id':'','legacy_device_metadata':True},format='json')
        self.assertEqual(response.status_code,400,response.data)
        legacy.refresh_from_db()
        self.assertEqual(legacy.device_id,'CLASSIFIED')

    @patch('csv_app.orchestration.notifications.email_confirmation')
    def test_csv_saves_classification_and_rejects_missing_subtype_without_partial_flights(self,_email):
        values=device_row()
        values[19]='ATD';values[20]='A42';values[21]='AATD'
        self.assertEqual(csv_import.run(SimpleNamespace(user=self.user),content([values])),1)
        flight=Flight.objects.get(user=self.user)
        self.assertEqual((flight.device_type,flight.atd_type,flight.device_id),('ATD','AATD','A42'))
        flight.delete()
        invalid=values.copy();invalid[21]=''
        with self.assertRaises(CSVValidationError):
            csv_import.run(SimpleNamespace(user=self.user),content([values,invalid]))
        self.assertFalse(Flight.objects.filter(user=self.user).exists())

    def test_clearing_instrument_portion_cannot_silently_retain_credit_on_update(self):
        response=self.client.post('/api/flights/',{**self.data,'dual':True,
            'instrument_credit_eligible':True,'simulated_instrument':'1.0'},format='json')
        self.assertEqual(response.status_code,201,response.data)
        flight=Flight.objects.get(pk=response.data['id'])
        url=f'/api/flights/{flight.pk}/'
        response=self.client.patch(url,{'simulated_instrument':''},format='json')
        self.assertEqual(response.status_code,400,response.data)
        self.assertIn('simulated_instrument',response.data)
        flight.refresh_from_db()
        self.assertEqual(str(flight.simulated_instrument),'1.0')
        response=self.client.patch(url,{'simulated_instrument':'','instrument_credit_eligible':False},format='json')
        self.assertEqual(response.status_code,200,response.data)
        flight.refresh_from_db()
        self.assertIsNone(flight.simulated_instrument)
