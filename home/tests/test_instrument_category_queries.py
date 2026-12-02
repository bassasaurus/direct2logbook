"""Skipping irrelevant category reports must preserve the previous results."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from flights.models import Aircraft, Flight, Imported, TailNumber
from flights.tests.factories import with_part_91_default
from home.currency import INSTRUMENT_CATEGORIES, instrument_recency, instrument_recency_categories
from profile.models import Reminder


class InstrumentCategoryQueryTests(TestCase):
    def test_pruned_categories_equal_independent_reports_including_imports_and_ipc_only(self):
        user = with_part_91_default(get_user_model().objects.create_user('category-performance'))
        other = with_part_91_default(get_user_model().objects.create_user('private-category'))
        aircraft = Aircraft.objects.create(user=user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL')
        rotor = Aircraft.objects.create(user=user, aircraft_type='R22', aircraft_category='R', aircraft_class='HELO')
        tail = TailNumber.objects.create(user=user, aircraft=aircraft, registration='N123A')
        rotor_tail = TailNumber.objects.create(user=user, aircraft=rotor, registration='N123R')
        today = timezone.localdate()
        Flight.objects.bulk_create([
            Flight(user=user, aircraft_type=aircraft, registration=tail, route='IAH-MCO', date=today-timedelta(days=2), duration=1, instrument='.5'),
            Flight(user=user, aircraft_type=rotor, registration=rotor_tail, route='IAH-MCO', date=today-timedelta(days=1), duration=1, simulated_instrument='.3'),
        ])
        Imported.objects.create(user=user, aircraft_type=aircraft, instrument='2.0')
        Reminder.objects.create(user=user, kind=Reminder.Kind.IPC, ipc_category='PL', ipc_completed_date=today)
        private = Aircraft.objects.create(user=other, aircraft_type='PRIVATE', aircraft_category='A', aircraft_class='SEL')
        private_tail = TailNumber.objects.create(user=other, aircraft=private, registration='N123X')
        Flight.objects.bulk_create([Flight(user=other, aircraft_type=private, registration=private_tail, route='IAH-MCO', date=today, duration=1, instrument=1)])
        expected = [snapshot for category in (*INSTRUMENT_CATEGORIES, '')
                    if (snapshot := instrument_recency(user, category=category))['instrument_applicable']]
        self.assertEqual(instrument_recency_categories(user), expected)
        initial = instrument_recency(user)
        self.assertEqual(instrument_recency_categories(user, initial=initial), expected)

    def test_empty_accounts_do_not_inherit_another_accounts_categories(self):
        user = with_part_91_default(get_user_model().objects.create_user('empty-categories'))
        self.assertEqual(instrument_recency_categories(user), [])
