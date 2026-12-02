from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework.pagination import PageNumberPagination

from api.revisions import flight_revision
from api.serializers import FlightSerializer
from flights.models import Aircraft, Approach, Flight, Holding, TailNumber
from flights.tests.factories import with_part_91_default
from django.utils import timezone


class FlightListPerformanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = with_part_91_default(get_user_model().objects.create_user('list-owner'))
        other = with_part_91_default(get_user_model().objects.create_user('other-owner'))
        aircraft = Aircraft.objects.create(user=cls.user, aircraft_type='C172')
        tail = TailNumber.objects.create(user=cls.user, aircraft=aircraft, registration='N123A')
        cls.flights = Flight.objects.bulk_create([
            Flight(user=cls.user, aircraft_type=aircraft, registration=tail,
                   date=timezone.localdate(), route='IAH-MCO', duration=1)
            for _ in range(100)
        ])
        Approach.objects.bulk_create([Approach(flight_object=row, approach_type='ILS', number=1) for row in cls.flights])
        Holding.objects.bulk_create([Holding(flight_object=row, hold=True) for row in cls.flights])
        private_aircraft = Aircraft.objects.create(user=other, aircraft_type='PRIVATE')
        private_tail = TailNumber.objects.create(user=other, aircraft=private_aircraft, registration='NSECRET')
        Flight.objects.bulk_create([Flight(user=other, aircraft_type=private_aircraft, registration=private_tail,
            date=timezone.localdate(), route='PRIVATE', duration=1)])

    def test_query_count_is_bounded_for_one_or_one_hundred_owned_flights(self):
        client = APIClient(); client.force_authenticate(self.user)
        counts = []
        for size in (1, 100):
            with patch.object(PageNumberPagination, 'page_size', size), CaptureQueriesContext(connection) as queries:
                response = client.get('/api/flights/', {'limit': size})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.data['results']), size)
            self.assertEqual(response.data['count'], 100)
            self.assertEqual({row['aircraft_type'] for row in response.data['results']}, {'C172'})
            self.assertTrue(all(row['holding'][0]['hold'] for row in response.data['results']))
            counts.append(len(queries))
        self.assertEqual(counts, [4, 4])

    def test_prefetch_preserves_all_response_fields_and_the_original_revision_algorithm(self):
        client = APIClient(); client.force_authenticate(self.user)
        response = client.get('/api/flights/', {'limit': 1})
        actual = response.data['results'][0]
        record = Flight.objects.get(pk=actual['id'])
        request = APIRequestFactory().get('/api/flights/'); request.user = self.user
        def old_values(flight, relation):
            model = Approach if relation == 'approaches' else Holding
            return list(model.objects.filter(flight_object=flight).order_by('pk').values())
        with patch('api.revisions.related_revision_values', side_effect=old_values):
            expected = FlightSerializer(record, context={'request': request}).data
            original_revision = flight_revision(record)
        self.assertEqual(actual, expected)
        self.assertEqual(actual['revision'], original_revision)
