"""Repeatable synthetic measurements; never seed an application database."""
from datetime import timedelta
import json
import os
from pathlib import Path
from statistics import median
from time import perf_counter

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from csv_app.tests.airport_fixtures import seed_airports
from flights.models import Aircraft, Approach, Flight, Holding, TailNumber
from flights.summary_batch import rebuild_flight_summaries
from flights.tests.factories import with_part_91_default


@override_settings(SECURE_SSL_REDIRECT=False)
class PerformancePathTests(TestCase):
    def exercise(self, size):
        seed_airports()
        user = with_part_91_default(get_user_model().objects.create_user('benchmark-pilot'))
        profile = user.profile
        profile.free_access = True
        profile.first_class = True
        profile.save()
        aircraft = Aircraft.objects.create(user=user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL', piston=True)
        tail = TailNumber.objects.create(user=user, aircraft=aircraft, registration='N123PERF')
        rows = Flight.objects.bulk_create([
            Flight(user=user, aircraft_type=aircraft, registration=tail,
                   date=timezone.localdate()-timedelta(days=index % 365+1),
                   route='IAH-MCO', duration='1.0', pilot_in_command=True, landings_day=1)
            for index in range(size)
        ])
        Approach.objects.bulk_create([Approach(flight_object=row, approach_type='ILS', number=1) for row in rows[:100]])
        Holding.objects.bulk_create([Holding(flight_object=row, hold=True) for row in rows[:100]])
        rebuild_flight_summaries(user, [aircraft.pk])
        api = APIClient(); api.force_authenticate(user)
        self.client.force_login(user)

        def download():
            response = api.get('/api/flights/?limit=100')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.data['results']), 100)
            return response

        def home():
            response = self.client.get('/home/')
            self.assertEqual(response.status_code, 200)
            return response

        def save():
            rows[0].remarks = 'Benchmark save'
            rows[0].save()

        results = {'flights': size}
        for name, action in [('flight_api', download), ('home', home), ('save', save)]:
            action()  # Warm template/Site caches before measuring.
            times, counts = [], []
            for _ in range(3):
                with CaptureQueriesContext(connection) as queries:
                    started = perf_counter(); action(); times.append((perf_counter()-started)*1000)
                counts.append(len(queries))
            results[name] = {'queries': max(counts), 'median_ms': round(median(times), 2)}
            # Query budgets catch repeated-read regressions without flaky
            # machine-dependent timing assertions.
            self.assertLessEqual(max(counts), {'flight_api': 4, 'home': 50, 'save': 70}[name])
        print('PERFORMANCE '+json.dumps(results, sort_keys=True), flush=True)
        if destination := os.environ.get('PERFORMANCE_RESULTS'):
            with Path(destination).open('a') as output:
                output.write(json.dumps(results)+'\n')

    def test_100_flights(self):
        self.exercise(100)

    def test_5000_flights(self):
        self.exercise(5000)
