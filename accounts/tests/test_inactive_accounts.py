from datetime import datetime, timedelta, timezone as dt_timezone
from importlib import import_module
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from allauth.account.models import EmailAddress
from dateutil.relativedelta import relativedelta
from django.apps import apps
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command, CommandError
from django.http import HttpResponse
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from accounts.activity import record_activity, AccountActivityMiddleware
from accounts.inactivity import deletion_deadline, eligible
from accounts.models import AccountActivity
from api.authentication import DeviceTokenAuthentication
from api.device_sessions import issue_device_session
from flights.models import Aircraft, AllTotal, TailNumber, Flight
from payments.models import BillingProvisioning


@override_settings(SIGNATURE_ENCRYPTION_KEYS=['c2lnbmF0dXJlLXRlc3Qta2V5LW9ubHktMzItYnl0ZXM='])
class InactiveAccountTests(TestCase):
    def setUp(self):
        retrieve_patch = patch('accounts.inactivity_billing.stripe.Subscription.retrieve', return_value={'status':'canceled'})
        list_patch = patch('accounts.inactivity_billing.stripe.Subscription.list', return_value=SimpleNamespace(auto_paging_iter=lambda: iter([{'status':'canceled'}])))
        self.stripe_retrieve = retrieve_patch.start()
        self.stripe_list = list_patch.start()
        self.addCleanup(retrieve_patch.stop)
        self.addCleanup(list_patch.stop)
        self.now = datetime(2026, 12, 3, 12, tzinfo=dt_timezone.utc)
        self.user = self.make_user('empty')

    def make_user(self, name):
        old = self.now - relativedelta(months=13)
        user = get_user_model().objects.create_user(username=name, email=f'{name}@example.com')
        get_user_model().objects.filter(pk=user.pk).update(date_joined=old, last_login=old)
        AccountActivity.objects.filter(user=user).update(last_seen_at=old)
        user.refresh_from_db()
        profile = user.profile
        profile.medical_issue_date = old.date()
        profile.save()
        EmailAddress.objects.create(user=user, email=user.email, verified=True)
        return user

    def run_cleanup(self, apply=True, now=None, **kwargs):
        output = StringIO()
        with patch('accounts.management.commands.cleanup_inactive_accounts.timezone.now', return_value=now or self.now):
            call_command('cleanup_inactive_accounts', apply=apply, stdout=output, **kwargs)
        return output.getvalue()

    def test_preview_sends_nothing_and_notice_is_idempotent(self):
        self.assertIn('notices=1', self.run_cleanup(apply=False))
        self.assertFalse(mail.outbox)
        self.user.account_activity.refresh_from_db()
        self.assertIsNone(self.user.account_activity.delete_after)
        self.run_cleanup()
        self.run_cleanup()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('30 days', mail.outbox[0].body)
        self.assertIn('https://direct2logbook.com/accounts/login/', mail.outbox[0].body)
        state = AccountActivity.objects.get(user=self.user)
        self.assertEqual(state.delete_after, deletion_deadline(self.now, 'UTC'))

    def test_waits_full_grace_then_deletes_using_existing_hooks(self):
        self.run_cleanup()
        deadline = deletion_deadline(self.now, 'UTC')
        self.run_cleanup(now=deadline - timedelta(days=7))
        self.run_cleanup(now=deadline - timedelta(days=1))
        self.assertIn('deletions=0', self.run_cleanup(now=deadline - timedelta(microseconds=1)))
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        with patch('accounts.deletion.publish_cleanup'):
            self.assertIn('deletions=1', self.run_cleanup(now=deletion_deadline(self.now, 'UTC')))
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_calendar_year_boundary_and_recent_login(self):
        boundary = self.now - relativedelta(years=1)
        AccountActivity.objects.filter(user=self.user).update(last_seen_at=boundary + timedelta(seconds=1))
        self.assertIn('notices=0', self.run_cleanup())
        AccountActivity.objects.filter(user=self.user).update(last_seen_at=boundary)
        self.assertIn('notices=1', self.run_cleanup())
        get_user_model().objects.filter(pk=self.user.pk).update(last_login=self.now)
        self.assertIn('canceled=1', self.run_cleanup())
        leap_now = datetime(2024, 2, 29, tzinfo=dt_timezone.utc)
        self.assertEqual((leap_now - relativedelta(years=1)).day, 28)

    def test_failed_or_unaccepted_email_never_starts_grace(self):
        for result in (RuntimeError('Mail unavailable'), 0):
            kwargs = {'side_effect': result} if isinstance(result, Exception) else {'return_value': result}
            with patch('accounts.inactivity_mail.send_mail', **kwargs):
                with self.assertRaises(CommandError):
                    self.run_cleanup()
            state = AccountActivity.objects.get(user=self.user)
            self.assertIsNone(state.delete_after)
            self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_web_activity_cancels_warning_before_view(self):
        self.run_cleanup()
        def view(request):
            self.assertIsNone(AccountActivity.objects.get(user=self.user).delete_after)
            return HttpResponse()
        AccountActivityMiddleware(view)(SimpleNamespace(user=self.user))
        self.assertIn('deletions=0', self.run_cleanup(now=self.now + timedelta(days=31)))

    def test_support_access_does_not_count_as_student_activity(self):
        before = AccountActivity.objects.get(user=self.user).last_seen_at
        request = SimpleNamespace(user=self.user, support_access_active=True)
        AccountActivityMiddleware(lambda request: HttpResponse())(request)
        self.assertEqual(AccountActivity.objects.get(user=self.user).last_seen_at, before)

    def test_mobile_activity_both_device_and_legacy_tokens(self):
        auth = DeviceTokenAuthentication()
        for device in (False, True):
            AccountActivity.objects.filter(user=self.user).update(last_seen_at=self.now - relativedelta(months=13))
            self.run_cleanup()
            key = issue_device_session(self.user, {})['token'] if device else Token.objects.create(user=self.user).key
            auth.authenticate_credentials(key)
            state = AccountActivity.objects.get(user=self.user)
            self.assertIsNone(state.delete_after)
            self.assertGreater(state.last_seen_at, self.now - timedelta(minutes=1))

    def test_changed_verified_email_gets_a_fresh_30_day_notice(self):
        self.run_cleanup()
        get_user_model().objects.filter(pk=self.user.pk).update(email='changed@example.com')
        EmailAddress.objects.create(user=self.user, email='changed@example.com', verified=True)
        later = self.now + timedelta(days=31)
        self.assertIn('notices=1', self.run_cleanup(now=later))
        self.assertEqual(mail.outbox[-1].to, ['changed@example.com'])
        self.assertEqual(AccountActivity.objects.get(user=self.user).delete_after, deletion_deadline(later, 'UTC'))

    def test_current_access_staff_and_uncertain_billing_protect_accounts(self):
        for field, value in (('active', True), ('free_access', True), ('monthly', True), ('yearly', True)):
            user = self.make_user(field)
            setattr(user.profile, field, value)
            user.profile.save()
            self.assertFalse(eligible(user, user.account_activity, self.now), field)
        for field in ('is_staff', 'is_superuser'):
            user = self.make_user(field)
            setattr(user, field, True)
            self.assertFalse(eligible(user, user.account_activity, self.now))
            get_user_model().objects.filter(pk=user.pk).update(**{field: True})
        BillingProvisioning.objects.create(user=self.user, status='processing')
        self.assertIn('notices=0', self.run_cleanup())

    def test_historical_billing_and_profile_settings_do_not_prevent_notices(self):
        profile = self.user.profile
        profile.customer_id = 'cus_old'
        profile.subscription_id = 'sub_canceled'
        profile.canceled = profile.expired = profile.trial = profile.trial_expiring = True
        profile.end_date = self.now.date() - timedelta(days=400)
        profile.company = 'Former Company'
        profile.pilot_certificate_number = '1234567'
        profile.first_class = True
        profile.save()
        BillingProvisioning.objects.create(user=self.user, status='completed', stripe_customer_id='cus_old', stripe_subscription_id='sub_canceled')
        self.assertTrue(eligible(self.user, self.user.account_activity, self.now))
        self.assertIn('notices=1', self.run_cleanup())
        self.assertIn('one year', mail.outbox[0].body)
        self.assertIsNotNone(AccountActivity.objects.get(user=self.user).delete_after)

    def test_unverified_address_can_receive_notice_but_invalid_address_cannot(self):
        EmailAddress.objects.filter(user=self.user).update(verified=False)
        self.assertTrue(eligible(self.user, self.user.account_activity, self.now))
        self.assertIn('notices=1', self.run_cleanup())
        self.user.email = 'not-an-address'
        self.assertFalse(eligible(self.user, self.user.account_activity, self.now))

    def test_current_paid_period_and_uncertain_billing_protect_even_if_active_flag_is_false(self):
        profile = self.user.profile
        profile.subscription_id = 'sub_current'
        profile.end_date = self.now.date() + timedelta(days=10)
        profile.save()
        self.assertFalse(eligible(self.user, self.user.account_activity, self.now))
        profile.end_date = self.now.date() - timedelta(days=1)
        profile.save()
        provision = BillingProvisioning.objects.create(user=self.user, status='failed', outcome_uncertain=True)
        self.assertFalse(eligible(self.user, self.user.account_activity, self.now))
        provision.outcome_uncertain = False
        provision.save()
        self.assertTrue(eligible(self.user, self.user.account_activity, self.now))

    def test_saved_flights_and_nonzero_totals_protect_account_even_after_notice(self):
        self.run_cleanup()
        aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL', piston=True, small=True)
        tail = TailNumber.objects.create(user=self.user, aircraft=aircraft, registration='N123', is_91=True)
        Flight.objects.create(user=self.user, aircraft_type=aircraft, registration=tail, date=self.now.date(), duration=1, pilot_in_command=True, route='KAAA-KBBB', operating_rule='91')
        self.assertIn('canceled=1', self.run_cleanup(now=self.now + timedelta(days=31)))
        self.assertTrue(Aircraft.objects.filter(pk=aircraft.pk).exists())
        aircraft.delete()
        AllTotal.objects.filter(user=self.user).update(total_time=1)
        self.assertFalse(eligible(self.user, self.user.account_activity, self.now))

    def test_signed_endorsements_are_preserved_by_both_automatic_cleanups(self):
        import uuid
        from endorsement.models import Endorsement
        from endorsement.encryption import encrypt_payload
        from endorsement.endorsements import digest
        payload = {'document': {'pilot_name': 'Test Pilot'}, 'signature': 'test snapshot'}
        item = Endorsement.objects.create(user=self.user, submission_id=uuid.uuid4(), kind='BFR',
            completed_date=self.now.date(), encrypted_data=encrypt_payload({'endorsement': payload}, self.user.pk),
            fingerprint=digest(payload), request_fingerprint='f' * 64)
        original = item.encrypted_data
        self.assertFalse(eligible(self.user, self.user.account_activity, self.now))
        self.assertIn('notices=0', self.run_cleanup())
        EmailAddress.objects.filter(user=self.user).delete()
        get_user_model().objects.filter(pk=self.user.pk).update(last_login=None)
        output = StringIO()
        call_command('cleanup_unverified_signups', stdout=output)
        item.refresh_from_db()
        self.assertEqual(item.encrypted_data, original)
        self.assertIn('Removed 0', output.getvalue())

    def test_unreviewed_relations_fail_closed_and_encryption_failure_preserves(self):
        # Endorsements/invitations/progress are not on the metadata allowlist.
        from accounts.inactivity import METADATA
        from endorsement.models import Endorsement, EndorsementInvitation, CertificateRequirementCompletion
        for model in (Endorsement, EndorsementInvitation, CertificateRequirementCompletion):
            self.assertNotIn(model._meta.label_lower, METADATA)
        with patch('accounts.management.commands.cleanup_inactive_accounts.eligible', side_effect=ValueError('Cannot decrypt')):
            with self.assertRaises(CommandError):
                self.run_cleanup()
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_limits_and_missing_activity_start_now(self):
        self.make_user('second')
        self.assertIn('notices=1', self.run_cleanup(limit=1))
        with self.assertRaises(CommandError):
            self.run_cleanup(limit=0)
        AccountActivity.objects.filter(user=self.user).delete()
        record_activity(self.user)
        self.assertGreater(AccountActivity.objects.get(user=self.user).last_seen_at, self.now - timedelta(minutes=1))

    def test_migration_uses_available_history_and_admin_is_readonly(self):
        AccountActivity.objects.all().delete()
        module = import_module('accounts.migrations.0004_accountactivity')
        module.start_existing_clocks(apps, SimpleNamespace(connection=SimpleNamespace(alias='default')))
        self.assertEqual(AccountActivity.objects.get(user=self.user).last_seen_at, self.user.last_login)
        model_admin = admin.site._registry[AccountActivity]
        request = SimpleNamespace(user=self.user)
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))

    def test_deadline_is_local_midnight_and_preserves_30_full_days_across_dst(self):
        from zoneinfo import ZoneInfo
        for moment in (datetime(2026, 2, 20, 12, tzinfo=dt_timezone.utc),
                       datetime(2026, 10, 20, 12, tzinfo=dt_timezone.utc)):
            deadline = deletion_deadline(moment, 'America/Chicago')
            self.assertEqual((deadline.hour, deadline.minute, deadline.second), (0, 0, 0))
            self.assertEqual(deadline.tzinfo, ZoneInfo('America/Chicago'))
            self.assertGreaterEqual(deadline - moment, timedelta(days=30))
            self.assertLess(deadline - moment, timedelta(days=32))

    def test_activity_remembers_timezone_and_email_identifies_calendar_midnight(self):
        from flights.local_dates import flight_date_timezone
        with flight_date_timezone('America/Chicago'):
            record_activity(self.user)
        self.assertEqual(AccountActivity.objects.get(user=self.user).timezone_name, 'America/Chicago')
        AccountActivity.objects.filter(user=self.user).update(last_seen_at=self.now - relativedelta(months=13))
        self.run_cleanup()
        self.assertIn('midnight (12:00 AM) at the start of', mail.outbox[-1].body)
        self.assertIn('(America/Chicago)', mail.outbox[-1].body)

    def test_notice_statuses_follow_successful_sends_and_reset_on_return(self):
        self.run_cleanup()
        state = AccountActivity.objects.get(user=self.user)
        self.assertEqual(state.deletion_status, 'Notified 30')
        self.run_cleanup(now=state.delete_after - timedelta(days=7))
        state.refresh_from_db()
        self.assertEqual(state.deletion_status, 'Reminder 7')
        self.run_cleanup(now=state.delete_after - timedelta(days=1))
        state.refresh_from_db()
        self.assertEqual(state.deletion_status, f'Final {state.delete_after:%b %d, %Y}')
        self.assertEqual(len(mail.outbox), 3)
        self.assertIn('Download My Information', mail.outbox[-1].body)
        self.assertIn('/accounts/information/download/', mail.outbox[-1].body)
        self.assertNotIn('/admin/', mail.outbox[-1].body)
        record_activity(self.user)
        state.refresh_from_db()
        self.assertEqual(state.deletion_status, 'Not Scheduled')
        self.assertIsNone(state.reminder_sent_at)
        self.assertIsNone(state.final_notice_sent_at)

    def test_missed_or_failed_final_notice_postpones_deletion(self):
        self.run_cleanup()
        state = AccountActivity.objects.get(user=self.user)
        due = state.delete_after
        with patch('accounts.inactivity_mail.send_mail', side_effect=RuntimeError('Mail unavailable')):
            with self.assertRaises(CommandError):
                self.run_cleanup(now=due)
        state.refresh_from_db()
        self.assertIsNone(state.final_notice_sent_at)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertIn('finals=1', self.run_cleanup(now=due))
        state.refresh_from_db()
        self.assertGreaterEqual(state.delete_after, due + timedelta(days=1))
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.run_cleanup(now=state.delete_after)
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_recent_mobile_history_preserved_when_seeding_existing_accounts(self):
        from api.models import DeviceSession
        issued = issue_device_session(self.user, {})
        AccountActivity.objects.filter(user=self.user).delete()
        module = import_module('accounts.migrations.0004_accountactivity')
        module.start_existing_clocks(apps, SimpleNamespace(connection=SimpleNamespace(alias='default')))
        self.assertEqual(AccountActivity.objects.get(user=self.user).last_seen_at,
                         DeviceSession.objects.get(pk=issued['session_id']).last_seen_at)
        self.assertIn('notices=0', self.run_cleanup())

    @override_settings(SECURE_SSL_REDIRECT=False)
    def test_regular_user_cannot_access_admin_but_can_download_own_empty_account(self):
        from django.urls import reverse
        url = reverse('account_information_download')
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.user)
        for path in ('/admin/', reverse('admin:accounts_accountactivity_changelist'),
                     reverse('admin:accounts_accountactivity_change', args=[self.user.account_activity.pk]),
                     reverse('admin:auth_user_change', args=[self.user.pk])):
            self.assertEqual(self.client.get(path).status_code, 302)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['account']['id'], self.user.pk)
        self.assertNotIn('password', payload['account'])
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('attachment;', response['Content-Disposition'])
        self.assertNotContains(response, 'token_digest')
        self.assertNotContains(response, 'auth_hash')

    @override_settings(SECURE_SSL_REDIRECT=False)
    def test_information_download_includes_unused_aircraft_records(self):
        from django.urls import reverse
        self.client.force_login(self.user)
        Aircraft.objects.create(user=self.user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL', piston=True, small=True)
        response = self.client.get(reverse('account_information_download'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['aircraft'][0]['aircraft_type'], 'C172')

    def test_between_six_months_and_one_year_is_not_eligible(self):
        recent = self.now - relativedelta(months=9)
        AccountActivity.objects.filter(user=self.user).update(last_seen_at=recent)
        self.assertIn('notices=0', self.run_cleanup())

    @override_settings(SECURE_SSL_REDIRECT=False)
    def test_account_download_includes_profile_and_old_billing_without_internal_credentials(self):
        from django.urls import reverse
        profile = self.user.profile
        profile.customer_id = 'cus_old'
        profile.subscription_id = 'sub_old'
        profile.canceled = True
        profile.pilot_certificate_number = '1234567'
        profile.save()
        BillingProvisioning.objects.create(user=self.user, status='completed',
            stripe_customer_id='cus_old', stripe_subscription_id='sub_old', customer_request_key='private-operation-key')
        self.client.force_login(self.user)
        response = self.client.get(reverse('account_information_download'))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['profile']['pilot_certificate_number'], '1234567')
        self.assertEqual(payload['billing_history'][0]['stripe_subscription_id'], 'sub_old')
        self.assertNotContains(response, 'private-operation-key')

    def test_free_access_prevents_notices_and_cancels_an_existing_deletion_queue_entry(self):
        profile = self.user.profile
        profile.customer_id = 'cus_old'
        profile.subscription_id = 'sub_old'
        profile.canceled = True
        profile.free_access = True
        profile.save()
        self.assertIn('notices=0', self.run_cleanup())
        profile.free_access = False
        profile.save()
        self.run_cleanup()
        state = AccountActivity.objects.get(user=self.user)
        self.assertIsNotNone(state.delete_after)
        profile.free_access = True
        profile.save()
        self.assertIn('canceled=1', self.run_cleanup(now=state.delete_after))
        state.refresh_from_db()
        self.assertIsNone(state.delete_after)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_aircraft_and_registration_definitions_without_flights_can_receive_notice(self):
        aircraft = Aircraft.objects.create(user=self.user, aircraft_type='A320', aircraft_category='A', aircraft_class='MEL', turbine=True, large=True)
        TailNumber.objects.create(user=self.user, aircraft=aircraft, registration='N123', is_91=True)
        self.assertTrue(eligible(self.user, self.user.account_activity, self.now))
        self.assertIn('notices=1', self.run_cleanup())

    def test_live_stripe_state_resolves_old_active_flag_without_changing_profile(self):
        p = self.user.profile
        p.active = True
        p.customer_id = 'cus_legacy'
        p.subscription_id = 'sub_legacy'
        p.end_date = self.now.date() - timedelta(days=400)
        p.save()
        self.assertTrue(eligible(self.user, self.user.account_activity, self.now))
        p.refresh_from_db()
        self.assertTrue(p.active)  # Provider inspection is read-only.
        self.stripe_retrieve.return_value = {'status':'active'}
        self.assertFalse(eligible(self.user, self.user.account_activity, self.now))

    def test_provider_failure_preserves_account_and_does_not_start_notice(self):
        import stripe
        p=self.user.profile
        p.subscription_id='sub_unavailable'
        p.save()
        self.stripe_retrieve.side_effect=stripe.APIConnectionError('Unavailable')
        with self.assertRaises(CommandError):
            self.run_cleanup()
        self.assertIsNone(AccountActivity.objects.get(user=self.user).notice_sent_at)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

    @override_settings(SECURE_SSL_REDIRECT=False)
    def test_legacy_account_without_profile_can_log_in_cancel_notice_and_download(self):
        from profile.models import Profile
        from django.urls import reverse
        self.run_cleanup()
        Profile.objects.filter(user=self.user).delete()
        self.user.refresh_from_db()
        self.client.force_login(self.user)
        self.assertTrue(Profile.objects.filter(user=self.user).exists())
        response=self.client.get(reverse('account_information_download'))
        self.assertEqual(response.status_code,200)
        self.assertIsNone(AccountActivity.objects.get(user=self.user).delete_after)
        # Also handle an already-signed-in session whose Profile was removed.
        Profile.objects.filter(user=self.user).delete()
        self.assertEqual(self.client.get(reverse('account_information_download')).status_code,200)
