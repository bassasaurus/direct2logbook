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


@override_settings(SECURE_SSL_REDIRECT=False)
class CategoryEntrySummaryTests(TestCase):
    """Exercise actual create forms, then every category-dependent report."""

    def test_new_category_class_entries_populate_all_related_tables(self):
        from django.utils import timezone
        from flights.models import MapData, AllTotal, AircraftTotal
        from pdf_output import pdf_generate_task as pdf_module
        from pdf_output import rendering as pdf_rendering
        user = with_part_91_default(get_user_model().objects.create_user('category-entry-summaries'))
        user.profile.free_access = True
        user.profile.save(update_fields=['free_access'])
        self.client.force_login(user)
        MapData.objects.create(icao='KIAH', iata='IAH', name='Houston', country='United States')
        MapData.objects.create(icao='KMEM', iata='MEM', name='Memphis', country='United States')
        today = timezone.localdate()
        seen = set()
        for index, (code, (category, klass)) in enumerate(SUMMARY_CLASSIFICATIONS.items(), 1):
            with self.subTest(classification=code):
                model = 'ENTRY'+code
                aircraft_data = {'aircraft_type':model, 'aircraft_category':category,
                    'aircraft_class':klass, 'weight_category':'small'}
                if category != 'GL' and klass != 'BALLOON':
                    aircraft_data['engine'] = 'electric' if category == 'PL' else 'piston'
                response = self.client.post(reverse('aircraft_create'), aircraft_data)
                self.assertEqual(response.status_code, 302, getattr(response, 'context_data', None))
                aircraft = Aircraft.objects.get(user=user, aircraft_type=model)
                response = self.client.post(reverse('tailnumber_create'), {'aircraft':aircraft.pk, 'registration':f'N{index:03d}XX'})
                self.assertEqual(response.status_code, 302, getattr(response, 'context_data', None))
                tail = TailNumber.objects.get(user=user, aircraft=aircraft)
                instrument = category in ('A', 'PL') or klass in ('HELO', 'AIRSHIP')
                response = self.client.post(reverse('flight_create'), {
                    'date':today.isoformat(), 'aircraft_type':aircraft.pk, 'registration':tail.pk,
                    'route':'IAH-MEM', 'duration':'1.5', 'operating_rule':'91', 'pilot_in_command':'on',
                    'night':'0.5', 'landings_day':'1', 'landings_night':'3', 'night_full_stop_count':'3',
                    'launch_method':'AEROTOW' if category == 'GL' else '',
                    'instrument':'0.2' if instrument else '',
                    'approach_set-TOTAL_FORMS':'1' if instrument else '0', 'approach_set-INITIAL_FORMS':'0',
                    'approach_set-0-approach_type':'ILS', 'approach_set-0-number':'6',
                    'approach_set-0-runway':'01', 'approach_set-0-airport':'IAH',
                    'holding_set-TOTAL_FORMS':'1' if instrument else '0', 'holding_set-INITIAL_FORMS':'0',
                    'holding_set-0-hold':'on' if instrument else '',
                })
                self.assertEqual(response.status_code, 302, getattr(response, 'context_data', None))
                seen.add(code)
                page = self.client.get(reverse('home'))
                self.assertEqual(page.status_code, 200)
                context = page.context
                totals = {row.total:row for row in context['totals']}
                self.assertEqual(totals[code].total_time, Decimal('1.5'))
                self.assertEqual(totals['All'].total_time, Decimal('1.5')*index)
                self.assertTrue(seen.issubset(totals))
                stats = {str(row.aircraft_type):row for row in context['stats']}
                self.assertEqual(stats[model].total_time, Decimal('1.5'))
                passenger = {row['label']:row for row in context['passenger_categories']}
                self.assertEqual(set(passenger), seen)
                self.assertTrue(passenger[code]['night']['current'])
                self.assertTrue(passenger[code]['day']['current'])
                classes = {row['code']:row for row in context['iacra_classes']}
                self.assertEqual(classes[code]['total'], Decimal('1.5'))
                self.assertEqual(classes[code]['pic'], Decimal('1.5'))
                self.assertEqual(Regs.objects.get(user=user,reg_type='91').pilot_in_command, Decimal('1.5')*index)
                self.assertEqual(Weight.objects.get(user=user,weight='Small').total, Decimal('1.5')*index)
                self.assertContains(page, model)
        self.assertEqual(set(row.total for row in AllTotal.objects.filter(user=user)) & set(SUMMARY_CLASSIFICATIONS), seen)
        self.assertEqual(AircraftTotal.objects.filter(user=user).count(), 10)
        self.assertEqual({row['instrument_category'] for row in page.context['instrument_categories']}, {'A','R','PL','AS'})
        self.assertEqual(next(row for row in page.context['iacra_launches'] if row['code']=='GL')['aerotow'], 1)
        # Build the real PDF and inspect its source table cells, without sending email.
        with patch.object(pdf_rendering, 'PageWidthTable', wraps=pdf_rendering.PageWidthTable) as tables:
            result = pdf_module._build_pdf(user)
        self.assertTrue(result.startswith(b'%PDF-'))
        cells = [str(cell) for call in tables.call_args_list for row in call.args[0]._cellvalues for cell in row]
        for code in seen:
            self.assertIn(code, cells)
        for code in seen:
            self.assertIn('ENTRY'+code, cells)
