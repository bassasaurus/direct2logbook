from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase
from flights.models import Aircraft, Flight, TailNumber
from flights.tests.factories import with_part_91_default
from home.statistics import flight_statistics


@override_settings(SECURE_SSL_REDIRECT=False)
class MobileFlightStatisticsTests(APITestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('mobile-statistics'))
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172')
        self.tail = TailNumber.objects.create(user=self.user, aircraft=self.aircraft, registration='N123AB')
        Flight.objects.create(user=self.user,aircraft_type=self.aircraft,registration=self.tail,
            date=date(2025,6,1),duration='2.5',route='IAH-MEM',pilot_in_command=True)
        self.url='/api/mobile/flight-statistics/'

    def test_authenticated_read_only_and_invalid_year(self):
        self.assertIn(self.client.get(self.url).status_code,(401,403))
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.post(self.url,{},format='json').status_code,405)
        self.assertEqual(self.client.get(self.url,{'year':'invalid'}).status_code,400)

    def test_mobile_and_web_share_identical_statistics(self):
        self.client.force_authenticate(self.user)
        with patch('django.utils.timezone.localdate',return_value=date(2026,12,4)):
            response=self.client.get(self.url,{'year':2025,'user_id':9999})
            expected=flight_statistics(self.user,2025)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.data['schema_version'],1)
        for key in ('summary','comparison','career','months','aircraft','top_airports','new_airport_list'):
            self.assertEqual(response.data[key],expected[key])
        self.assertNotIn('charts',response.data)
        self.assertEqual(response.data['summary']['flights'],1)
        self.assertEqual(response.data['longest']['logbook_number'],1)
