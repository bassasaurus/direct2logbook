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

    def test_annual_map_is_private_and_matches_web(self):
        from flights.models import MapData
        from flights.map_routes import flight_map_data

        url = '/api/mobile/map-report/'
        self.assertIn(self.client.get(url).status_code, (401, 403))
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.post(url, {}).status_code, 405)
        for year in ('', 'invalid', 9999):
            self.assertEqual(self.client.get(url, {'year': year}).status_code, 400)
        for code, lat in [('AAA', 10), ('BBB', 30)]:
            MapData.objects.create(country='United States', icao='K'+code, iata=code, latitude=lat, longitude=20)
        row = Flight.objects.create(user=self.user, aircraft_type=self.aircraft, registration=self.tail,
                                    date=date(2024, 1, 2), route='KAAA-KBBB', duration=1)
        other = get_user_model().objects.create_user('other-map')
        expected = flight_map_data([Flight.objects.get(pk=row.pk)], user=self.user)
        result = self.client.get(url, {'year': 2024, 'user_id': other.pk})
        self.assertEqual(result.data['stats'], expected['export_stats'])
        self.assertEqual(result.data['airports'], [[10, 20, 'AAA'], [30, 20, 'BBB']])
        self.assertEqual(result.data['routes'], [[[10, 20], [30, 20]]])
        self.assertNotIn(b'N123AB', result.content)
        self.client.force_authenticate(other)
        self.assertIsNone(self.client.get(url, {'year': 2024, 'user_id': self.user.pk}).data['stats'])
