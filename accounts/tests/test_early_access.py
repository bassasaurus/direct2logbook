from datetime import timedelta
from unittest.mock import patch
from allauth.account.models import EmailAddress
from allauth.account.signals import email_confirmed
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings, RequestFactory
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from accounts.models import ReleasePhase, EarlyAccessEnrollment
from accounts.early_access import enroll_signup, early_access_status, send_launch_notices
from profile.access import has_logbook_access


@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class EarlyAccessTests(TestCase):
    def setUp(self):
        ReleasePhase.objects.update_or_create(pk=1, defaults={'phase':'beta'})
        self.user = get_user_model().objects.create_user('beta-student', email='beta@example.test')
        self.address = EmailAddress.objects.create(user=self.user, email=self.user.email, verified=True, primary=True)

    def test_signup_phase_is_assigned_once_without_changing_existing_accounts(self):
        self.assertFalse(EarlyAccessEnrollment.objects.filter(user=self.user).exists())
        for phase in ('alpha', 'beta'):
            ReleasePhase.objects.filter(pk=1).update(phase=phase)
            user = get_user_model().objects.create_user('member-'+phase)
            enroll_signup(user)
            enroll_signup(user)
            self.assertEqual(EarlyAccessEnrollment.objects.filter(user=user).count(), 1)
            self.assertEqual(user.early_access_enrollment.phase, phase)
        ReleasePhase.objects.filter(pk=1).update(phase='public')
        enroll_signup(self.user)
        self.assertFalse(EarlyAccessEnrollment.objects.filter(user=self.user).exists())

    def test_verified_beta_has_access_without_creating_billing_or_unexpiring_trials(self):
        enroll_signup(self.user)
        self.assertTrue(has_logbook_access(self.user.profile))
        with patch('payments.signals.provision_trial_task.apply_async') as queued, self.captureOnCommitCallbacks(execute=True):
            email_confirmed.send(sender=EmailAddress, request=RequestFactory().get('/'), email_address=self.address)
        queued.assert_not_called()
        with patch('payments.services.stripe.Customer.create') as customer:
            from payments.services import provision_trial
            provision_trial(self.user)
            customer.assert_not_called()
        self.assertFalse(self.user.profile.trial)
        self.address.verified = False
        self.address.save()
        self.assertFalse(has_logbook_access(self.user.profile))

    def test_public_launch_starts_one_immutable_thirty_day_grace_period_and_paid_access_survives(self):
        enroll_signup(self.user)
        before = timezone.now()
        policy = ReleasePhase.objects.get(pk=1)
        with patch('accounts.early_access.queue_launch_notices') as queued, self.captureOnCommitCallbacks(execute=True):
            policy.phase = 'public'
            policy.save()
        queued.assert_called_once()
        self.assertGreaterEqual(policy.public_started_at, before)
        deadline = policy.public_started_at + timedelta(days=30)
        self.assertTrue(early_access_status(self.user.pk, now=deadline-timedelta(seconds=1))['active'])
        self.assertFalse(early_access_status(self.user.pk, now=deadline)['active'])
        policy.public_started_at = timezone.now() + timedelta(days=100)
        policy.save()
        self.assertEqual(ReleasePhase.objects.get(pk=1).public_started_at + timedelta(days=30), deadline)
        policy.phase = 'beta'
        with self.assertRaises(ValidationError):
            policy.save()
        with patch('accounts.early_access.timezone.now', return_value=deadline):
            self.assertFalse(has_logbook_access(self.user.profile))
            self.user.profile.active = True
            self.assertTrue(has_logbook_access(self.user.profile))

    def test_launch_notice_is_sent_once_only_to_verified_recipient_and_never_charges(self):
        enroll_signup(self.user)
        ReleasePhase.objects.filter(pk=1).update(phase='public', public_started_at=timezone.now())
        self.assertEqual(send_launch_notices(), 1)
        self.assertEqual(send_launch_notices(), 0)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        self.assertIn('not be charged unless you subscribe', mail.outbox[0].body)
        self.assertIn('view and export', mail.outbox[0].body)

    def test_expired_beta_can_read_and_export_but_cannot_write_web_or_token_api(self):
        enroll_signup(self.user)
        ReleasePhase.objects.filter(pk=1).update(phase='public', public_started_at=timezone.now()-timedelta(days=31))
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/flights/logbook/').status_code, 200)
        self.assertEqual(self.client.post('/flights/logbook/create/', {}).status_code, 403)
        self.assertEqual(self.client.get('/csv/output/').status_code, 200)
        token = Token.objects.create(user=self.user)
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION='Token '+token.key)
        self.assertEqual(api.get('/api/flights/').status_code, 200)
        for path in ('/api/flights/', '/api/mobile/flight-sync/', '/api/mobile/flights/1/lessons/', '/api/mobile/endorsements/invite/'):
            self.assertEqual(api.post(path, {}, format='json').status_code, 403)
        self.user.profile.free_access = True
        self.user.profile.save()
        self.assertNotEqual(api.post('/api/flights/', {}, format='json').status_code, 403)

    def test_phase_controls_are_superuser_only(self):
        request = RequestFactory().get('/admin/')
        request.user = self.user
        self.user.is_staff = True
        controls = admin.site._registry[ReleasePhase]
        self.assertFalse(controls.has_change_permission(request))
        self.user.is_superuser = True
        self.assertTrue(controls.has_change_permission(request))
        self.assertFalse(controls.has_delete_permission(request))

    def test_actual_signup_signal_enrolls_the_new_user(self):
        from allauth.account.signals import user_signed_up
        with patch('accounts.signals.send_signup_admin_notification.apply_async'), self.captureOnCommitCallbacks(execute=True):
            user_signed_up.send(sender=get_user_model(), request=RequestFactory().get('/accounts/signup/'), user=self.user)
        self.assertEqual(EarlyAccessEnrollment.objects.get(user=self.user).phase, 'beta')
