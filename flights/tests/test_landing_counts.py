from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import override_settings
from rest_framework.test import APITestCase

from csv_app.csv_import import csv_import
from csv_app.tests.airport_fixtures import seed_airports
from csv_app.tests.record_fixtures import seed_records
from csv_app.tests.test_atomic_import import content, row
from csv_app.validation import CSVValidationError, OPTIONAL_HEADERS
from flights.forms import FlightForm
from flights.models import Flight
from flights.tests.factories import with_part_91_default
from home.passenger_currency import passenger_currency


@override_settings(SECURE_SSL_REDIRECT=False)
class LandingCountTests(APITestCase):
    def setUp(self):
        seed_airports()
        self.user=with_part_91_default(get_user_model().objects.create_user('landing-counts'))
        self.aircraft,self.tail=seed_records(self.user)
        self.client.force_authenticate(self.user)
        self.data=dict(date='11/30/2026',duration='1.5',aircraft_type='C172',registration='N12345',
            route='KIAH-KCLL',pilot_in_command=True,operating_rule='91')

    def test_web_and_api_allow_blank_zero_and_counts_above_twenty(self):
        for field in ('landings_day','landings_night'):
            for count in ('',None,0,21,100):
                with self.subTest(field=field,count=count):
                    data={**self.data,field:count}
                    form=FlightForm(user=self.user,data={**data,'aircraft_type':self.aircraft.pk,'registration':self.tail.pk})
                    self.assertTrue(form.is_valid(),form.errors)
                    response=self.client.post('/api/flights/',data,format='json')
                    self.assertEqual(response.status_code,201,response.data)

    def test_web_and_api_reject_fractional_negative_or_out_of_range_counts(self):
        for field in ('landings_day','landings_night','night_full_stop_count'):
            for count in ('-1','1.5','bad','2147483648'):
                with self.subTest(field=field,count=count):
                    data={**self.data,field:count}
                    form=FlightForm(user=self.user,data={**data,'aircraft_type':self.aircraft.pk,'registration':self.tail.pk})
                    self.assertIn(field,form.errors)
                    response=self.client.post('/api/flights/',data,format='json')
                    self.assertEqual(response.status_code,400,response.data)
                    self.assertIn(field,response.data)

    def test_api_full_stop_blank_and_zero_keep_their_distinct_meanings(self):
        for value,stored in (('',None),(None,None),('0',0)):
            response=self.client.post('/api/flights/',{**self.data,'night_full_stop_count':value},format='json')
            self.assertEqual(response.status_code,201,response.data)
            self.assertEqual(Flight.objects.get(pk=response.data['id']).night_full_stop_count,stored)

    @patch('csv_app.orchestration.notifications.email_confirmation')
    def test_four_night_landings_with_three_full_stops_import_and_count_exactly(self,_email):
        extra=['']*len(OPTIONAL_HEADERS)
        extra[OPTIONAL_HEADERS.index('night full stops')]='3'
        extra[OPTIONAL_HEADERS.index('operating rules')]='91'
        text=content([row(**{'0':'2026-11-30','8':'0.5','11':'0','12':'4'})+extra])
        self.assertEqual(csv_import.run(SimpleNamespace(user=self.user),text),1)
        flight=Flight.objects.get(user=self.user)
        self.assertEqual((flight.landings_night,flight.night_full_stop_count),(4,3))
        status=passenger_currency(self.user,today=date(2026,11,30))['categories'][0]
        self.assertEqual(status['day']['count'],4)
        self.assertEqual(status['night']['count'],3)
        self.assertTrue(status['night']['current'])
        self.assertEqual(len(status['night']['last_dates']),3)

    @patch('csv_app.orchestration.notifications.email_confirmation')
    def test_csv_counts_above_twenty_save_and_fractional_counts_do_not(self,_email):
        self.assertEqual(csv_import.run(SimpleNamespace(user=self.user),content([row(**{'11':'21','12':'25'})])),1)
        for count in ('-1','1.5','2147483648'):
            with self.assertRaises(CSVValidationError):
                csv_import.run(SimpleNamespace(user=self.user),content([row(**{'11':count})]))
        self.assertEqual(Flight.objects.filter(user=self.user).count(),1)

    def test_database_rejects_negative_landing_counts_and_excess_full_stops(self):
        values=dict(user=self.user,aircraft_type=self.aircraft,registration=self.tail,
            date=date(2026,11,30),duration='1.5',operating_rule='91',route='KIAH-KCLL')
        for counts in ({'landings_day':-1},{'landings_night':-1},
                       {'landings_night':4,'night':'.5','night_full_stop_count':5}):
            with self.assertRaises(IntegrityError),transaction.atomic():
                Flight.objects.bulk_create([Flight(**values,**counts)])
