from datetime import date
from types import SimpleNamespace
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase
from flights.models import Flight, Approach, Holding
from flights.forms import ApproachForm
from flights.tests.factories import with_part_91_default
from csv_app.tests.airport_fixtures import seed_airports
from csv_app.tests.record_fixtures import seed_records
from csv_app.tests.test_atomic_import import content, row
from csv_app.validation import OPTIONAL_HEADERS, CSVValidationError
from csv_app.csv_import import csv_import


@override_settings(SECURE_SSL_REDIRECT=False)
class ApproachIntegrityTests(APITestCase):
    def setUp(self):
        seed_airports()
        self.user=with_part_91_default(get_user_model().objects.create_user('approach-integrity'))
        self.user.profile.free_access=True
        self.user.profile.save(update_fields=['free_access'])
        self.aircraft,self.tail=seed_records(self.user)
        self.client.force_authenticate(self.user)
        self.data=dict(date='11/30/2026',duration='1.5',aircraft_type='C172',registration='N12345',
            route='KIAH-KCLL',pilot_in_command=True,operating_rule='91')

    def test_api_rejects_incomplete_invalid_and_zero_approaches_without_saving_flight(self):
        for approach in ({'approach_type':'ILS','number':''},{'approach_type':'ILS'},
                         {'approach_type':'ILS','number':None},{'approach_type':'ILS','number':0},
                         {'approach_type':'ILS','number':-1},{'approach_type':'ILS','number':'1.5'},
                         {'approach_type':'ILS','number':2147483648},{'approach_type':'INVALID','number':1},
                         {'approach_type':'','number':1}):
            with self.subTest(approach=approach):
                response=self.client.post('/api/flights/',{**self.data,'approaches':[approach]},format='json')
                self.assertEqual(response.status_code,400,response.data)
                self.assertIn('approaches',response.data)
                self.assertFalse(Flight.objects.filter(user=self.user).exists())

    def test_api_error_indices_include_unused_rows(self):
        response=self.client.post('/api/flights/',{**self.data,'approaches':[
            {'approach_type':'','number':''},{'approach_type':'ILS','number':''}]},format='json')
        self.assertEqual(response.status_code,400,response.data)
        self.assertEqual(response.data['approaches'][0],{})
        self.assertIn('number',response.data['approaches'][1])

    def test_web_requires_count_for_a_type_and_rejects_zero_and_fractional_counts(self):
        for count in ('',None,0,-1,'1.5',2147483648):
            form=ApproachForm(data={'approach_type':'ILS','number':count})
            self.assertFalse(form.is_valid(),count)
            self.assertIn('number',form.errors)
        self.assertTrue(ApproachForm(data={'approach_type':'ILS','number':2}).is_valid())

    def test_api_ignores_empty_rows_and_preserves_holding_tracking_on_unrelated_patch(self):
        response=self.client.post('/api/flights/',{**self.data,'approaches':[
            {'approach_type':'','number':''},{'approach_type':'ILS','number':2}],
            'hold':True,'intercepting_tracking':True},format='json')
        self.assertEqual(response.status_code,201,response.data)
        flight=Flight.objects.get(pk=response.data['id'])
        self.assertEqual(list(flight.approach_set.values_list('number',flat=True)),[2])
        self.assertTrue(flight.holding_set.get().hold)
        url=f'/api/flights/{flight.pk}/'
        response=self.client.patch(url,{'remarks':'Clean notes'},format='json')
        self.assertEqual(response.status_code,200,response.data)
        flight.refresh_from_db()
        self.assertTrue(flight.hold)
        self.assertTrue(flight.intercepting_tracking)
        response=self.client.patch(url,{'hold':False,'intercepting_tracking':False},format='json')
        self.assertEqual(response.status_code,200,response.data)
        flight.refresh_from_db()
        self.assertFalse(flight.hold)
        self.assertFalse(flight.intercepting_tracking)
        self.assertFalse(flight.holding_set.get().hold)

    def test_holding_write_failure_rolls_back_flight_and_approaches(self):
        with patch('flights.holding.mirror_holding',side_effect=RuntimeError('holding failed')):
            with self.assertRaises(RuntimeError):
                self.client.post('/api/flights/',{**self.data,'approaches':[{'approach_type':'ILS','number':2}],
                    'hold':True},format='json')
        self.assertFalse(Flight.objects.filter(user=self.user).exists())
        self.assertFalse(Approach.objects.exists())

    def test_database_rejects_zero_without_rewriting_unknown_historical_counts(self):
        flight=Flight.objects.create(user=self.user,aircraft_type=self.aircraft,registration=self.tail,
            date=date(2026,11,30),duration='1.5',route='KIAH-KCLL')
        unknown=Approach.objects.create(flight_object=flight,approach_type='GPS',number=None)
        with self.assertRaises(IntegrityError),transaction.atomic():
            Approach.objects.bulk_create([Approach(flight_object=flight,approach_type='ILS',number=0)])
        unknown.refresh_from_db()
        self.assertIsNone(unknown.number)

    @patch('csv_app.csv_import.email_confirmation')
    def test_csv_preserves_unspecified_types_and_typed_counts_with_holding(self,_email):
        extras=['']*len(OPTIONAL_HEADERS)
        extras[OPTIONAL_HEADERS.index('holding')]='Yes'
        extras[OPTIONAL_HEADERS.index('approach types')]='ILS: 2; LPV: 1'
        self.assertEqual(csv_import.run(SimpleNamespace(user=self.user),content([row(**{'10':'3'})+extras])),1)
        flight=Flight.objects.get(user=self.user)
        self.assertEqual(set(flight.approach_set.values_list('approach_type','number')),{('ILS',2),('LPV',1)})
        self.assertTrue(flight.hold)
        self.assertTrue(flight.holding_set.get().hold)
        flight.delete()
        self.assertEqual(csv_import.run(SimpleNamespace(user=self.user),content([row(**{'10':'3'})])),1)
        flight=Flight.objects.get(user=self.user)
        unknown=flight.approach_set.get()
        self.assertEqual((unknown.approach_type,unknown.number),('',3))
        response=self.client.patch(f'/api/flights/{flight.pk}/',{'approaches':[{'approach_type':'','number':3}]},format='json')
        self.assertEqual(response.status_code,200,response.data)

    def test_web_holding_checkbox_updates_currency_flag_and_clears_it(self):
        self.client.force_login(self.user)
        data={**self.data,'aircraft_type':self.aircraft.pk,'registration':self.tail.pk,
            'approach_set-TOTAL_FORMS':'1','approach_set-INITIAL_FORMS':'0',
            'approach_set-0-approach_type':'ILS','approach_set-0-number':'2',
            'holding_set-TOTAL_FORMS':'1','holding_set-INITIAL_FORMS':'0',
            'holding_set-0-hold':'on','intercepting_tracking':'on'}
        response=self.client.post(reverse('flight_create'),data)
        self.assertEqual(response.status_code,302)
        flight=Flight.objects.get(user=self.user)
        self.assertTrue(flight.hold)
        self.assertTrue(flight.intercepting_tracking)
        data.update({'holding_set-INITIAL_FORMS':'1','holding_set-0-id':flight.holding_set.get().pk,
            'approach_set-INITIAL_FORMS':'1','approach_set-0-id':flight.approach_set.get().pk})
        data.pop('holding_set-0-hold')
        response=self.client.post(reverse('flight_update',args=[flight.pk]),data)
        self.assertEqual(response.status_code,302)
        flight.refresh_from_db()
        self.assertFalse(flight.hold)
        self.assertFalse(flight.holding_set.get().hold)

    def test_legacy_related_holding_remains_visible_in_api_and_currency_without_rewriting(self):
        from home.currency import instrument_recency
        from api.serializers import FlightSerializer
        flight=Flight.objects.create(user=self.user,aircraft_type=self.aircraft,registration=self.tail,
            date=date(2026,11,30),duration='1.5',route='KIAH-KCLL',hold=False,instrument='.5')
        Holding.objects.create(flight_object=flight,hold=True)
        self.assertTrue(FlightSerializer(flight).data['hold'])
        with patch('django.utils.timezone.localdate',return_value=date(2026,11,30)):
            result=instrument_recency(self.user,category='A')
        self.assertEqual(result['hold_quantity'],1)
        flight.refresh_from_db()
        self.assertFalse(flight.hold)

    def test_mobile_sync_preserves_exact_counts_holding_tracking_and_retry_receipt(self):
        import uuid
        from api.models import MobileSyncReceipt
        from api.revisions import flight_revision
        data={**self.data,'approaches':[{'approach_type':'ILS','number':2},{'approach_type':'LPV','number':1}],
              'hold':True,'intercepting_tracking':True}
        operation={'operation_id':str(uuid.uuid4()),'action':'create','data':data}
        response=self.client.post('/api/mobile/flight-sync/',operation,format='json')
        self.assertEqual(response.status_code,200,response.data)
        flight=Flight.objects.get(user=self.user)
        retry=self.client.post('/api/mobile/flight-sync/',operation,format='json')
        self.assertEqual(retry.status_code,200,retry.data)
        self.assertEqual(Flight.objects.filter(user=self.user).count(),1)
        self.assertEqual(flight.approach_set.count(),2)
        self.assertTrue(flight.holding_set.get().hold)
        invalid={**data,'hold':False,'intercepting_tracking':False,
                 'approaches':[{'approach_type':'ILS','number':''}]}
        update={'operation_id':str(uuid.uuid4()),'action':'update','flight_id':flight.pk,
                'base_revision':flight_revision(flight),'data':invalid}
        response=self.client.post('/api/mobile/flight-sync/',update,format='json')
        self.assertEqual(response.status_code,400,response.data)
        flight.refresh_from_db()
        self.assertTrue(flight.hold)
        self.assertTrue(flight.intercepting_tracking)
        self.assertEqual(flight.approach_set.count(),2)
        self.assertEqual(MobileSyncReceipt.objects.filter(user=self.user).count(),1)
