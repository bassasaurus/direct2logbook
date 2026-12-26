from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from flights.forms import ImportedForm
from flights.models import Aircraft, Imported, AllTotal, AircraftTotal
from flights.tests.factories import with_part_91_default


@override_settings(SECURE_SSL_REDIRECT=False)
class StartingBalanceTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user('balance-owner'))
        self.user.profile.free_access = True
        self.user.profile.save()
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL')
        self.client.force_login(self.user)

    def data(self, **changes):
        return {'aircraft_type':self.aircraft.pk, 'operating_rules':'is_91', 'total_time':'100.0',
            'pilot_in_command':'60.0', 'second_in_command':'40.0', 'balance_through':'2025-12-31',
            'exclude_recorded':'on', **changes}

    def test_valid_balance_saves_totals_and_computes_landings_without_recent_inputs(self):
        response = self.client.post(reverse('imported_create'), self.data(landings_day=12,landings_night=3))
        self.assertRedirects(response, reverse('imported_list'))
        balance = Imported.objects.get(user=self.user)
        self.assertEqual(balance.landings_total,15)
        self.assertEqual(balance.balance_through,date(2025,12,31))
        for summary in (AllTotal.objects.get(user=self.user,total='All'), AircraftTotal.objects.get(user=self.user,aircraft_type='C172')):
            self.assertEqual(summary.total_time,Decimal('100.0'))
            self.assertEqual(summary.last_30,0)
        self.assertNotIn('last_30',ImportedForm(user=self.user).fields)
        self.assertNotIn('landings_total',ImportedForm(user=self.user).fields)

    def test_required_fields_and_combined_crew_limit_are_validated(self):
        for changes, field in [({'total_time':''},'total_time'), ({'balance_through':''},'balance_through'),
                ({'operating_rules':''},'operating_rules'), ({'aircraft_type':''},'aircraft_type'),
                ({'exclude_recorded':''},'exclude_recorded'), ({'pilot_in_command':'60.1'},'second_in_command'),
                ({'night':'100.1'},'night'), ({'instrument':'90','simulated_instrument':'20'},'simulated_instrument'),
                ({'solo':'70'},'solo'), ({'night':'-1'},'night'),
                ({'last_flown':'2026-01-01'},'last_flown'),
                ({'balance_through':(timezone.localdate()+timedelta(days=3)).isoformat()},'balance_through')]:
            with self.subTest(changes=changes):
                form=ImportedForm(self.data(**changes),user=self.user)
                self.assertFalse(form.is_valid())
                self.assertIn(field,form.errors)
        form=ImportedForm(self.data(instructor='100',dual='100',cross_country='100'),user=self.user)
        self.assertTrue(form.is_valid(),form.errors)  # Overlapping roles are not added together.

    def test_model_and_database_reject_missing_total_and_excess_combined_crew(self):
        for values, field in [({'total_time':None},'total_time'), ({'total_time':'1','pilot_in_command':'0.6','second_in_command':'0.5'},'second_in_command')]:
            balance=Imported(user=self.user,aircraft_type=self.aircraft,is_91=True,balance_through=date(2025,12,31),**values)
            with self.assertRaises(ValidationError) as error: balance.full_clean()
            self.assertIn(field,error.exception.message_dict)
            with self.assertRaises(IntegrityError), transaction.atomic(): balance.save()
        for missing in ('aircraft_type','balance_through'):
            values={'user':self.user,'aircraft_type':self.aircraft,'is_91':True,'total_time':'1','balance_through':date(2025,12,31)}
            values[missing]=None
            with self.assertRaises(ValidationError) as error: Imported(**values).full_clean()
            self.assertIn(missing,error.exception.message_dict)

    def test_legacy_values_survive_edit_without_inventing_a_cutoff(self):
        balance=Imported.objects.create(user=self.user,aircraft_type=self.aircraft,is_91=True,total_time='100',last_30='12.3',ytd='22.2')
        form=ImportedForm(self.data(balance_through='',total_time='110'),instance=balance,user=self.user)
        self.assertTrue(form.is_valid(),form.errors)
        form.save();balance.refresh_from_db()
        self.assertIsNone(balance.balance_through)
        self.assertEqual((balance.last_30,balance.ytd),(Decimal('12.3'),Decimal('22.2')))
        self.assertEqual(balance.total_time,Decimal('110'))
        self.assertFalse(ImportedForm(self.data(),user=self.user).is_valid())

    def test_starting_balances_are_discoverable_and_other_users_are_rejected(self):
        self.assertNotContains(self.client.get(reverse('aircraft_list')),reverse('imported_list'))
        self.assertContains(self.client.get(reverse('home')),reverse('imported_list'))
        page=self.client.get(reverse('imported_create'))
        self.assertContains(page,'Add Previous Aircraft Totals')
        self.assertNotContains(page,'Last 30 days')
        other=get_user_model().objects.create_user('foreign-balance')
        foreign=Aircraft.objects.create(user=other,aircraft_type='OTHER')
        form=ImportedForm(self.data(aircraft_type=foreign.pk),user=self.user)
        self.assertFalse(form.is_valid());self.assertIn('aircraft_type',form.errors)

    def test_summary_failure_rolls_back_balance_and_summaries_together(self):
        with patch('flights.summary_values.summary_values', side_effect=RuntimeError('TEST ONLY summary failure')):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse('imported_create'), self.data())
        self.assertFalse(Imported.objects.filter(user=self.user).exists())
        self.assertFalse(AircraftTotal.objects.filter(user=self.user).exists())

    def test_duplicate_submissions_do_not_add_the_totals_twice(self):
        self.client.post(reverse('imported_create'), self.data())
        second=self.client.post(reverse('imported_create'), self.data())
        self.assertEqual(second.status_code,200)
        self.assertIn('aircraft_type',second.context['form'].errors)
        self.assertEqual(Imported.objects.filter(user=self.user).count(),1)
        self.assertEqual(AllTotal.objects.get(user=self.user,total='All').total_time,Decimal('100'))
