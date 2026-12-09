from types import SimpleNamespace
from unittest.mock import patch
from allauth.account.signals import user_signed_up, user_logged_in
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, RequestFactory, override_settings
from kombu.exceptions import OperationalError
from accounts.tasks import send_signup_admin_notification


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend', SECURE_SSL_REDIRECT=False,
    SIGNUP_NOTIFICATION_EMAIL='admin@direct2logbook.com')
class SignupAdminNotificationTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user('signup-notice',email='new@example.test',first_name='New',last_name='Pilot')
        self.request=RequestFactory().get('/accounts/signup/')

    def test_email_and_social_signup_queue_after_commit_but_login_does_not(self):
        for social in (None,SimpleNamespace(account=SimpleNamespace(provider='google'))):
            with patch('accounts.signals.send_signup_admin_notification.apply_async') as queued:
                with self.captureOnCommitCallbacks(execute=True):
                    user_signed_up.send(sender=type(self.user),request=self.request,user=self.user,sociallogin=social)
                    queued.assert_not_called()
                queued.assert_called_once()
                self.assertEqual(queued.call_args.kwargs['args'][0],self.user.pk)
                self.assertIn(f'/admin/auth/user/{self.user.pk}/change/',queued.call_args.kwargs['args'][1])
        with patch('accounts.signals.send_signup_admin_notification.apply_async') as queued:
            with self.captureOnCommitCallbacks(execute=True):
                user_logged_in.send(sender=type(self.user),request=self.request,user=self.user)
            queued.assert_not_called()

    def test_message_goes_only_to_admin_without_credentials(self):
        send_signup_admin_notification.run(self.user.pk,'https://direct2logbook.com/admin/auth/user/1/change/')
        self.assertEqual(len(mail.outbox),1)
        self.assertEqual(mail.outbox[0].to,['admin@direct2logbook.com'])
        self.assertIn('New Pilot',mail.outbox[0].body)
        self.assertIn(self.user.email,mail.outbox[0].body)
        self.assertNotIn(self.user.password,mail.outbox[0].body)

    def test_publish_failure_does_not_break_signup(self):
        with patch('accounts.signals.send_signup_admin_notification.apply_async',side_effect=OperationalError('TEST ONLY broker unavailable')):
            with self.assertLogs('accounts.signals',level='ERROR'),self.captureOnCommitCallbacks(execute=True):
                user_signed_up.send(sender=type(self.user),request=self.request,user=self.user)

    def test_mail_not_accepted_is_a_retriable_failure(self):
        with patch('accounts.tasks.send_mail',return_value=0),self.assertRaises(RuntimeError):
            send_signup_admin_notification.run(self.user.pk,'https://direct2logbook.com/admin/')

    def test_deleted_account_is_skipped(self):
        send_signup_admin_notification.run(999999,'https://direct2logbook.com/admin/')
        self.assertEqual(len(mail.outbox),0)
