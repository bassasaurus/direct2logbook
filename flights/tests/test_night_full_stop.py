from flights.tests.factories import with_part_91_default
from datetime import date
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import override_settings
from django import forms
from rest_framework.test import APITestCase
from flights.models import Flight
from flights.forms import FlightForm
from csv_app.tests.record_fixtures import seed_records
from csv_app.tests.airport_fixtures import seed_airports


@override_settings(SECURE_SSL_REDIRECT=False)
class NightFullStopTests(APITestCase):
    def setUp(self):
        seed_airports()
        self.user=with_part_91_default(get_user_model().objects.create_user('night-full-stop'))
        self.aircraft,self.tail=seed_records(self.user)
        self.client.force_authenticate(self.user)
        self.base=dict(user=self.user,date=date(2026,11,27),aircraft_type=self.aircraft,
            registration=self.tail,route='KIAH-KCLL',duration=Decimal('2.0'))

    def test_full_stop_requires_count_and_night_but_unrecorded_historical_status_is_allowed(self):
        data={'date':'11/27/2026','duration':'2.0','route':'KIAH-KCLL','aircraft_type':self.aircraft.pk,
              'registration':self.tail.pk,'pilot_in_command':True,'night_full_stop_count':1}
        form=FlightForm(user=self.user,data=data)
        self.assertIn('night_full_stop_count',form.errors)
        self.assertIn('night',form.errors)
        form=FlightForm(user=self.user,data={**data,'landings_night':1,'night':'.1'})
        self.assertIsInstance(form.fields['night_full_stop_count'].widget,forms.NumberInput)
        self.assertTrue(form.is_valid(),form.errors)
        f=form.save(commit=False);f.user=self.user;f.save()
        self.assertEqual(f.night_full_stop_count,1)
        old=Flight.objects.create(**self.base,landings_night=1,pilot_in_command=True)
        self.assertIsNone(old.night_full_stop_count)

    def test_api_rejects_full_stop_without_night_and_preserves_unrecorded_on_unrelated_edit(self):
        flight=Flight.objects.create(**self.base,pilot_in_command=True)
        url=f'/api/flights/{flight.pk}/'
        response=self.client.patch(url,{'night_full_stop_count':1},format='json')
        self.assertEqual(response.status_code,400,response.data)
        self.assertIn('night_full_stop_count',response.data)
        self.assertIn('night',response.data)
        response=self.client.patch(url,{'remarks':'Updated'},format='json')
        self.assertEqual(response.status_code,200,response.data)
        flight.refresh_from_db()
        self.assertIsNone(flight.night_full_stop_count)
        response=self.client.patch(url,{'night_full_stop_count':1,'landings_night':1,'night':'0.1'},format='json')
        self.assertEqual(response.status_code,200,response.data)
        flight.refresh_from_db()
        self.assertEqual(flight.night_full_stop_count,1)

    def test_rejects_more_full_stops_than_total_and_partial_patch_cannot_reduce_total_below_count(self):
        flight=Flight.objects.create(**self.base,pilot_in_command=True,landings_night=3,night='.5',night_full_stop_count=1)
        url=f'/api/flights/{flight.pk}/'
        for data in ({'night_full_stop_count':4}, {'night_full_stop_count':-1}, {'night_full_stop_count':1.5}, {'landings_night':0}):
            response=self.client.patch(url,data,format='json')
            self.assertEqual(response.status_code,400,response.data)
        response=self.client.patch(url,{'night_full_stop_count':0,'landings_night':3},format='json')
        self.assertEqual(response.status_code,200,response.data)
        flight.refresh_from_db()
        self.assertEqual(flight.night_full_stop_count,0)
        self.assertEqual(flight.landings_night,3)

    def test_old_client_cannot_infer_count_by_checking_legacy_flag(self):
        flight=Flight.objects.create(**self.base,pilot_in_command=True,landings_night=3,night='.5')
        response=self.client.patch(f'/api/flights/{flight.pk}/',{'night_landings_full_stop':True},format='json')
        self.assertEqual(response.status_code,400,response.data)
        self.assertIn('night_full_stop_count',response.data)

    def test_database_rejects_invalid_full_stop_counts_even_without_form_validation(self):
        from django.db import IntegrityError, transaction
        for values in ({'landings_night':3,'night':'.5','night_full_stop_count':4},
                       {'landings_night':3,'night':None,'night_full_stop_count':1}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Flight.objects.bulk_create([Flight(**self.base,pilot_in_command=True,**values)])
