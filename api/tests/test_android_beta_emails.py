from io import StringIO
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.management import call_command, CommandError
from django.test import RequestFactory, TestCase, override_settings

from api.beta_emails import confirm_publication, deliver_email
from api.models import AndroidBetaDelivery, AndroidBetaPublication, AndroidBetaTester


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AndroidBetaEmailTests(TestCase):
    def setUp(self):
        self.tester = AndroidBetaTester.objects.create(email='TESTER@example.test', track='internal')
        AndroidBetaTester.objects.create(email='closed@example.test', track='closed')
        AndroidBetaTester.objects.create(email='disabled@example.test', track='internal', active=False)
        self.publication = AndroidBetaPublication.objects.create(track='internal', version='0.32.0', build=63,
            download_url='https://play.google.com/apps/internaltest/4701642067587273040')

    def publish(self):
        with patch('api.tasks.send_android_beta_email.delay') as queued:
            with self.captureOnCommitCallbacks(execute=True):
                count = confirm_publication(self.publication.pk)
            return count, queued

    def test_only_confirmed_publication_queues_active_testers_on_its_track_once(self):
        self.assertFalse(AndroidBetaDelivery.objects.exists())
        count, queued = self.publish()
        self.assertEqual(count, 1)
        delivery = AndroidBetaDelivery.objects.get()
        self.assertEqual(delivery.recipient, 'tester@example.test')
        queued.assert_called_once_with(delivery.pk)
        self.assertEqual(self.publish()[0], 0)
        self.assertEqual(AndroidBetaDelivery.objects.count(), 1)

    def test_email_includes_version_build_and_track_link_and_retries_do_not_resend(self):
        self.publish()
        delivery = AndroidBetaDelivery.objects.get()
        deliver_email(delivery.pk)
        deliver_email(delivery.pk)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ['tester@example.test'])
        self.assertIn('0.32.0', message.subject)
        self.assertIn('63', message.body)
        self.assertIn(self.publication.download_url, message.body)
        self.assertIn('Download or Update Direct2Logbook', message.alternatives[0].content)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, 'sent')
        self.assertEqual(delivery.attempts, 1)
        self.assertIsNotNone(delivery.sent_at)

    def test_draft_publication_and_disabled_recipient_are_not_sent(self):
        draft = AndroidBetaDelivery.objects.create(publication=self.publication, tester=self.tester, recipient=self.tester.email)
        deliver_email(draft.pk)
        self.assertEqual(len(mail.outbox), 0)
        self.publish()
        self.tester.active = False
        self.tester.save()
        deliver_email(draft.pk)
        draft.refresh_from_db()
        self.assertEqual(draft.status, 'skipped')
        self.assertEqual(len(mail.outbox), 0)

    def test_uncertain_provider_response_or_inflight_delivery_is_not_automatically_resent(self):
        self.publish()
        delivery = AndroidBetaDelivery.objects.get()
        with patch('api.beta_emails.EmailMultiAlternatives.send', side_effect=OSError('private provider diagnostic')) as send:
            deliver_email(delivery.pk)
            deliver_email(delivery.pk)
            send.assert_called_once()
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, 'uncertain')
        self.assertEqual(delivery.error_code, 'OSError')
        delivery.status = 'sending'
        delivery.save()
        with patch('api.beta_emails.EmailMultiAlternatives.send') as send:
            deliver_email(delivery.pk)
            send.assert_not_called()

    def test_confirmed_non_submission_can_retry_without_resending_after_success(self):
        self.publish()
        delivery = AndroidBetaDelivery.objects.get()
        with patch('api.beta_emails.EmailMultiAlternatives.send', return_value=0):
            deliver_email(delivery.pk)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, 'failed')
        deliver_email(delivery.pk)
        deliver_email(delivery.pk)
        self.assertEqual(len(mail.outbox), 1)

    def test_broker_failure_keeps_a_durable_pending_delivery(self):
        with patch('api.tasks.send_android_beta_email.delay', side_effect=RuntimeError('broker unavailable')):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(confirm_publication(self.publication.pk), 1)
        self.assertEqual(AndroidBetaDelivery.objects.get().status, 'pending')

    def test_new_build_has_its_own_email_and_closed_beta_uses_the_closed_link(self):
        self.publish()
        closed = AndroidBetaPublication.objects.create(track='closed', version='0.32.0', build=63,
            download_url='https://play.google.com/apps/testing/com.direct2lobook.mobile')
        with patch('api.tasks.send_android_beta_email.delay'):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(confirm_publication(closed.pk), 1)
        delivery = AndroidBetaDelivery.objects.get(publication=closed)
        self.assertEqual(delivery.recipient, 'closed@example.test')
        deliver_email(delivery.pk)
        self.assertIn(closed.download_url, mail.outbox[0].body)

    def test_invalid_links_versions_and_builds_are_rejected(self):
        for values in ({'download_url': 'https://evil.example/app'},
                       {'download_url': 'https://play.google.com/apps/testing/com.direct2lobook.mobile'},
                       {'download_url': 'https://play.google.com@evil.example/app'},
                       {'version': 'invalid'}, {'build': 0}):
            candidate = AndroidBetaPublication(track='internal', version='0.32.0', build=63,
                download_url=self.publication.download_url)
            for key, value in values.items():
                setattr(candidate, key, value)
            with self.assertRaises(ValidationError):
                candidate.clean()

    def test_admin_controls_are_superuser_only_and_published_details_are_read_only(self):
        user = get_user_model().objects.create_user('staff', is_staff=True)
        request = RequestFactory().get('/admin/')
        request.user = user
        for model in (AndroidBetaTester, AndroidBetaPublication, AndroidBetaDelivery):
            model_admin = admin.site._registry[model]
            self.assertFalse(model_admin.has_module_permission(request))
            self.assertFalse(model_admin.has_view_permission(request))
        user.is_superuser = True
        publication_admin = admin.site._registry[AndroidBetaPublication]
        self.assertTrue(publication_admin.has_change_permission(request))
        self.publish()
        self.publication.refresh_from_db()
        self.assertIn('download_url', publication_admin.get_readonly_fields(request, self.publication))
        self.assertFalse(publication_admin.has_delete_permission(request, self.publication))

    def test_release_command_requires_confirmation_and_is_idempotent(self):
        args = ['--track', 'internal', '--app-version', '0.32.0', '--build', '63',
                '--download-url', self.publication.download_url]
        with self.assertRaises(CommandError):
            call_command('publish_android_beta', *args, stdout=StringIO())
        with patch('api.tasks.send_android_beta_email.delay'):
            with self.captureOnCommitCallbacks(execute=True):
                call_command('publish_android_beta', *args, '--confirmed-published', stdout=StringIO())
                call_command('publish_android_beta', *args, '--confirmed-published', stdout=StringIO())
        self.assertEqual(AndroidBetaDelivery.objects.count(), 1)
