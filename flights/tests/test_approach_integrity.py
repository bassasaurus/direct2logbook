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
            route='KIAH-KCLL',pilot_in_command=True,operating_rule='91',instrument='0.1')

    def test_visual_can_save_without_instrument_but_mixed_and_retyped_rows_require_it(self):
        data = {**self.data, 'instrument': '0', 'simulated_instrument': '0',
                'approaches': [{'approach_type': 'VISUAL', 'number': 1, 'airport': 'KIAH', 'runway': '18R'}]}
        response = self.client.post('/api/flights/', data, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        flight = Flight.objects.get(pk=response.data['id'])
        approach = flight.approach_set.get()
        url = f'/api/flights/{flight.pk}/'
        self.assertEqual(self.client.patch(url, {'remarks': 'Visual only'}, format='json').status_code, 200)
        response = self.client.patch(url, {'approaches': [{'id': approach.pk, 'approach_type': 'ILS', 'number': 1, 'airport': 'KIAH', 'runway': '18R'}]}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('instrument', response.data)
        response = self.client.post('/api/flights/', {**data, 'approaches': data['approaches'] +
            [{'approach_type': 'ILS', 'number': 1, 'airport': 'KIAH', 'runway': '18R'}]}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        from csv_app.flight_rules import flight_errors
        errors = flight_errors({'date': date(2026, 11, 30), 'duration': '1.5',
            'instrument': 0, 'simulated_instrument': 0, 'approaches': 1,
            'approach_details': data['approaches']})
        self.assertNotIn('instrument', errors)
        from flights.forms import ApproachFormSet
        formset = ApproachFormSet(data={'approach_set-TOTAL_FORMS': '1', 'approach_set-INITIAL_FORMS': '0',
            'route': 'KIAH-KCLL', 'instrument': '0', 'simulated_instrument': '0',
            'approach_set-0-approach_type': 'VISUAL', 'approach_set-0-number': '1',
            'approach_set-0-airport': 'KIAH', 'approach_set-0-runway': '18R'},
            instance=Flight(route='KIAH-KCLL', instrument=0, simulated_instrument=0))
        self.assertTrue(formset.is_valid(), (formset.errors, formset.non_form_errors()))

    def test_all_adapters_agree_on_visual_and_instrument_approaches(self):
        from flights.forms import ApproachFormSet
        from csv_app.validation import parse_csv
        for kind, actual, simulated, valid in (
            ('VISUAL', '0', '0', True), ('ILS', '0', '0', False),
            ('ILS', '0.1', '0', True), ('ILS', '0', '0.1', True),
        ):
            with self.subTest(kind=kind, actual=actual, simulated=simulated):
                approach = dict(approach_type=kind, number=1, airport='KIAH', runway='18R')
                data = {**self.data, 'instrument': actual, 'simulated_instrument': simulated}
                formset = ApproachFormSet(instance=Flight(), data={**data,
                    'approach_set-TOTAL_FORMS': '1', 'approach_set-INITIAL_FORMS': '0',
                    **{'approach_set-0-' + key: value for key, value in approach.items()}})
                self.assertEqual(formset.is_valid(), valid,
                    (formset.errors, formset.non_form_errors()))
                response = self.client.post('/api/flights/',
                    {**data, 'approaches': [approach]}, format='json')
                self.assertEqual(response.status_code, 201 if valid else 400, response.data)
                extras = [''] * len(OPTIONAL_HEADERS)
                extras[OPTIONAL_HEADERS.index('approach types')] = kind + ' RWY 18R @IAH: 1'
                csv = content([row(**{'9': actual, '13': simulated, '10': '1'}) + extras])
                if valid:
                    parsed, _ = parse_csv(csv)
                    self.assertEqual(parsed[0]['approaches'], 1)
                else:
                    with self.assertRaisesRegex(CSVValidationError,
                            'Actual or Simulated Instrument time required for approaches'):
                        parse_csv(csv)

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
        self.assertTrue(ApproachForm(data={'approach_type':'ILS','number':2,'runway':'18R'}).is_valid())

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

    @patch('csv_app.orchestration.notifications.email_confirmation')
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
            'approach_set-0-approach_type':'ILS','approach_set-0-number':'2','approach_set-0-runway':'18R',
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

    def test_api_requires_instrument_for_approaches_and_checks_patch(self):
        data={**self.data, 'instrument':0, 'simulated_instrument':0,
              'approaches':[{'approach_type':'ILS','number':1}]}
        rejected=self.client.post('/api/flights/',data,format='json')
        self.assertEqual(rejected.status_code,400,rejected.data)
        self.assertIn('instrument',rejected.data)
        self.assertFalse(Flight.objects.filter(user=self.user).exists())
        for field in ('instrument','simulated_instrument'):
            response=self.client.post('/api/flights/',{**data,field:'0.1'},format='json')
            self.assertEqual(response.status_code,201,response.data)
            patched=self.client.patch(f"/api/flights/{response.data['id']}/",{field:0},format='json')
            self.assertEqual(patched.status_code,400,patched.data)

    def test_web_formset_requires_instrument_and_ignores_deleted_rows(self):
        from flights.forms import ApproachFormSet
        data={'approach_set-TOTAL_FORMS':'1','approach_set-INITIAL_FORMS':'0',
              'approach_set-0-approach_type':'ILS','approach_set-0-number':'1','approach_set-0-runway':'18R'}
        formset=ApproachFormSet(data=data,instance=Flight(instrument=0,simulated_instrument=0))
        self.assertFalse(formset.is_valid())
        self.assertIn('Instrument',str(formset.non_form_errors()))
        for field in ('instrument','simulated_instrument'):
            self.assertTrue(ApproachFormSet(data=data,instance=Flight(**{field:'0.1'})).is_valid())
        self.assertTrue(ApproachFormSet(data={**data,'approach_set-0-DELETE':'on'},instance=Flight()).is_valid())

    def test_csv_requires_instrument_for_approaches(self):
        from csv_app.flight_rules import flight_errors
        values={'approaches':1,'duration':'1.5','instrument':0,'simulated_instrument':0}
        self.assertIn('instrument',flight_errors(values))
        self.assertNotIn('instrument',flight_errors({**values,'simulated_instrument':'0.1'}))

    def test_api_preserves_locations_and_blocks_route_changes_that_orphan_airports(self):
        response=self.client.post('/api/flights/',{**self.data,'approaches':[
            {'approach_type':'ILS','number':1,'airport':'KIAH','runway':'9l'}]},format='json')
        self.assertEqual(response.status_code,201,response.data)
        flight=Flight.objects.get(pk=response.data['id'])
        approach=flight.approach_set.get()
        self.assertEqual((approach.airport,approach.runway),('KIAH','09L'))
        url=f'/api/flights/{flight.pk}/'
        self.assertEqual(self.client.patch(url,{'remarks':'Clean notes'},format='json').status_code,200)
        invalid=self.client.patch(url,{'route':'KCLL-KCLL'},format='json')
        self.assertEqual(invalid.status_code,400,invalid.data)
        corrected=self.client.patch(url,{'route':'KCLL-KCLL','approaches':[
            {'id':approach.pk,'approach_type':'ILS','number':1,'airport':'KCLL'}]},format='json')
        self.assertEqual(corrected.status_code,200,corrected.data)
        approach.refresh_from_db()
        self.assertEqual((approach.airport,approach.runway),('KCLL','09L'))

    def test_signed_snapshot_only_adds_location_details_when_recorded(self):
        from endorsement.invitations import flight_snapshot
        from endorsement.training_snapshot import signed_flight_details
        flight=Flight.objects.create(user=self.user,aircraft_type=self.aircraft,registration=self.tail,
            date=date(2026,11,30),duration='1.5',route='KIAH-KCLL',instrument='0.1')
        approach=Approach.objects.create(flight_object=flight,approach_type='ILS',number=1)
        self.assertNotIn('approach_identification',flight_snapshot(flight))
        approach.airport='KIAH'; approach.runway='09L'; approach.save()
        snapshot=flight_snapshot(flight)
        self.assertEqual(snapshot['approach_identification'][0]['runway'],'09L')
        lines=signed_flight_details({'document':{'kind':'LES'},'signing_audit':{'training_record':snapshot}})
        self.assertTrue(any('ILS RWY 09L' in line and 'KIAH' in line for line in lines))

    def test_csv_locations_round_trip_and_reject_airport_outside_route(self):
        from csv_app.validation import parse_csv
        extras=['']*len(OPTIONAL_HEADERS)
        extras[OPTIONAL_HEADERS.index('approach types')]='ILS RWY 18R @IAH: 2'
        values,_=parse_csv(content([row()+extras]))
        self.assertEqual(values[0]['approach_details'],[{'approach_type':'ILS','number':2,'runway':'18R','airport':'IAH'}])
        extras[OPTIONAL_HEADERS.index('approach types')]='ILS RWY 18R @AXH: 2'
        with self.assertRaisesRegex(CSVValidationError,'airport from the route'):
            parse_csv(content([row()+extras]))
