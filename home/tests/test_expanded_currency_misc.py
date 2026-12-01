from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from flights.aircraft_classification import SUMMARY_CLASSIFICATIONS
from flights.models import Aircraft, Flight, Approach, TailNumber, Power, Regs, Weight
from flights.tests.factories import with_part_91_default
from home.currency import instrument_recency_categories
from profile.models import Reminder


@override_settings(SECURE_SSL_REDIRECT=False)
class ExpandedCurrencyMiscTests(TestCase):
    today = date(2026, 11, 30)

    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('all-category-tables'))
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.aircraft = {}
        for code, (category, klass) in SUMMARY_CLASSIFICATIONS.items():
            hidden_engine = category == 'GL' or klass == 'BALLOON'
            aircraft = Aircraft.objects.create(user=self.user, aircraft_type='TEST'+code,
                aircraft_category=category, aircraft_class=klass, small=True,
                piston=not hidden_engine and category != 'PL', electric=category == 'PL')
            self.aircraft[code] = aircraft
            tail = TailNumber.objects.create(user=self.user, aircraft=aircraft, registration='N'+code)
            instrument = category in ('A', 'PL') or klass in ('HELO', 'AIRSHIP')
            flight = Flight.objects.create(user=self.user, aircraft_type=aircraft, registration=tail,
                date=self.today, route='IAH-MEM', duration=1, operating_rule='91', pilot_in_command=True,
                landings_night=3, night_full_stop_count=3, night='.5', instrument='.2' if instrument else None,
                hold=instrument, launch_method='AEROTOW' if category == 'GL' else '')
            if instrument:
                Approach.objects.create(flight_object=flight, approach_type='ILS', number=6)
        # Devices must not inflate passenger landings, engine/weight hours or operating-rule totals.
        Flight.objects.create(user=self.user, aircraft_type=self.aircraft['PL'], date=self.today,
            duration=5, simulator=True, device_type='FFS', device_id='TEST-FFS', pilot_in_command=True,
            operating_rule='91', night='.5', landings_night=3, night_full_stop_count=3)
        self.client.force_login(self.user)

    def home(self):
        with patch('django.utils.timezone.localdate', return_value=self.today):
            return self.client.get(reverse('home'))

    def test_all_ten_classifications_are_shown_in_passenger_currency(self):
        response = self.home()
        self.assertEqual(response.status_code, 200)
        rows = {row['label']: row for row in response.context['passenger_categories']}
        self.assertEqual(set(rows), set(SUMMARY_CLASSIFICATIONS))
        currency_html = response.content.decode().split('id="currency"', 1)[1].split('id="misc"', 1)[0]
        for row in rows.values():
            with self.subTest(category=row['label']):
                self.assertIn(row['display_label'], currency_html)
                self.assertEqual(row['day']['count'], 3)
                self.assertEqual(row['night']['count'], 3)
                self.assertTrue(row['day']['current'])
                self.assertTrue(row['night']['current'])

    def test_new_categories_contribute_to_misc_without_device_time(self):
        response = self.home()
        self.assertEqual(Regs.objects.get(user=self.user, reg_type='91').pilot_in_command, Decimal('10.0'))
        self.assertEqual(Weight.objects.get(user=self.user, weight='Small').total, Decimal('10.0'))
        power = Power.objects.get(user=self.user, role='Total')
        self.assertEqual(power.piston, Decimal('7.0'))
        self.assertEqual(power.electric, Decimal('1.0'))
        misc = response.content.decode().split('id="misc"', 1)[1].split('id="iacra"', 1)[0]
        for heading in ('Reg', 'Weight Class', 'Piston', 'Electric', 'Aircraft Attribute'):
            self.assertIn(heading, misc)
        self.assertIn('10.0', misc)
        self.assertIn('7.0', misc)
        self.assertIn('1.0', misc)

    def test_powered_lift_and_airship_have_independent_ifr_scopes_on_web_and_mobile(self):
        response = self.home()
        snapshots = {row['instrument_category']: row for row in response.context['instrument_categories']}
        self.assertEqual(set(snapshots), {'A', 'R', 'PL', 'AS'})
        for code, quantity in [('A', 24), ('R', 6), ('PL', 6), ('AS', 6)]:
            self.assertEqual(snapshots[code]['appr_quantity'], quantity)
            self.assertTrue(snapshots[code]['ifr_current'])
        api = APIClient(); api.force_authenticate(self.user)
        with patch('django.utils.timezone.localdate', return_value=self.today):
            payload = api.get('/api/mobile/recency/').data
        self.assertEqual({row['category'] for row in payload['instrument_categories']}, {'A', 'R', 'PL', 'AS'})
        Flight.objects.filter(user=self.user, aircraft_type=self.aircraft['PL']).update(hold=False)
        with patch('django.utils.timezone.localdate', return_value=self.today):
            changed = {row['instrument_category']: row for row in instrument_recency_categories(self.user)}
        self.assertFalse(changed['PL']['ifr_current'])
        self.assertTrue(changed['AS']['ifr_current'])

    def test_new_ipc_categories_validate_and_establish_their_own_review_dates(self):
        for code in ['PL', 'AS']:
            record = Reminder(user=self.user, title='IPC', kind='ipc', ipc_category=code, ipc_completed_date=self.today)
            from home.flight_reviews import calendar_month_due_date
            record.due_date = calendar_month_due_date(self.today, 6)
            record.full_clean(); record.save()
        with patch('django.utils.timezone.localdate', return_value=self.today):
            rows = {row['instrument_category']: row for row in instrument_recency_categories(self.user)}
        self.assertEqual(rows['PL']['ipc_completed_date'], self.today)
        self.assertEqual(rows['AS']['ipc_completed_date'], self.today)
