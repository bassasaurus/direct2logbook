"""Transactional invitation outbox: commit, recovery, resend, and concurrent delivery."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from unittest.mock import patch

from celery.exceptions import Retry
from django.core import mail
from django.db import connections, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from . import test_endorsements as fixtures
from .endorsements import EndorsementForm
from .encryption import decrypt_payload
from .invitations import send_invitation, resend_invitation
from .models import EndorsementInvitation, EndorsementInvitationDelivery
from .tasks import deliver_invitation, retry_pending_invitations


@override_settings(SECURE_SSL_REDIRECT=False,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    SIGNATURE_ENCRYPTION_KEYS=['47DEQpj8HBSa-_TImW-5JCeuQeRkm5NMpJWZG3hSuFU='],
    SIGNATURE_ENCRYPTION_KEY_FILE='', ENDORSEMENT_PUBLIC_BASE_URL='https://sign.example.test')
class InvitationDeliveryTests(TransactionTestCase):
    payload = fixtures.EndorsementTests.payload

    def setUp(self):
        fixtures.EndorsementTests.setUp(self)
        self.dispatch = patch('endorsement.tasks.queue_invitation_delivery').start()

    def invite(self):
        form = EndorsementForm(self.payload(), flight=self.flight, user=self.user, details_only=True)
        self.assertTrue(form.is_valid(), form.errors)
        row = send_invitation(self.user, form, lambda path: 'https://request.example.test' + path)
        return row, row.email_deliveries.get()

    def eligible(self, invitation):
        invitation.last_sent_at = timezone.now() - timedelta(minutes=2)
        invitation.save(update_fields=['last_sent_at'])

    def test_email_is_encrypted_and_dispatched_only_after_outer_commit(self):
        with transaction.atomic():
            invitation, delivery = self.invite()
            self.dispatch.assert_not_called()
            self.assertEqual(len(mail.outbox), 0)
            self.assertEqual(invitation.send_count, 0)
            message = decrypt_payload(delivery.encrypted_data, self.user.pk)['email']
            self.assertIn('https://sign.example.test/training/sign/', message['message'])
            self.assertNotIn('instructor@example.test', delivery.encrypted_data)
            self.assertNotIn('/training/sign/', delivery.encrypted_data)
        self.dispatch.assert_called_once_with(delivery.pk)
        deliver_invitation(delivery.pk)
        invitation.refresh_from_db(); delivery.refresh_from_db()
        self.assertEqual(invitation.send_count, 1)
        self.assertIsNotNone(invitation.last_sent_at)
        self.assertIsNotNone(delivery.sent_at)
        self.assertEqual(delivery.encrypted_data, '')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['instructor@example.test'])
        self.assertIn('Sign Now', mail.outbox[0].alternatives[0].content)
        self.assertIn('Request Changes', mail.outbox[0].alternatives[0].content)
        deliver_invitation(delivery.pk)
        self.assertEqual(len(mail.outbox), 1)

    def test_queue_delay_does_not_shorten_the_emailed_link_lifetime(self):
        invitation, delivery = self.invite()
        accepted = timezone.now() + timedelta(hours=2)
        with patch('endorsement.tasks.timezone.now', return_value=accepted):
            deliver_invitation(delivery.pk)
        invitation.refresh_from_db()
        self.assertEqual(invitation.last_sent_at, accepted)
        self.assertEqual(invitation.expires_at, accepted + timedelta(hours=24))

    def test_outer_rollback_leaves_no_email_or_delivery_intent(self):
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                self.invite()
                raise RuntimeError('rollback')
        self.dispatch.assert_not_called()
        self.assertFalse(EndorsementInvitation.objects.exists())
        self.assertFalse(EndorsementInvitationDelivery.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_broker_outage_keeps_request_available_for_sweep(self):
        from .delivery import queue_training_task
        with patch('endorsement.tasks.deliver_invitation') as task:
            task.apply_async.side_effect = OSError('broker offline')
            # Exercise the real shared publisher after the durable row commits.
            self.dispatch.side_effect = lambda pk: queue_training_task(task, args=[pk])
            invitation, delivery = self.invite()
        self.assertTrue(EndorsementInvitation.objects.filter(pk=invitation.pk).exists())
        self.dispatch.side_effect = None
        self.dispatch.reset_mock()
        retry_pending_invitations()
        self.dispatch.assert_called_once_with(delivery.pk)
        deliver_invitation(delivery.pk)
        self.assertEqual(len(mail.outbox), 1)

    def test_transport_failure_is_recorded_and_recoverable(self):
        invitation, delivery = self.invite()
        for result in (0, OSError('mail offline')):
            with self.subTest(result=type(result).__name__):
                with patch('endorsement.invitations.send_mail',
                        **({'side_effect': result} if isinstance(result, Exception) else {'return_value': result})):
                    with self.assertRaises(Retry):
                        deliver_invitation(delivery.pk)
                delivery.refresh_from_db(); invitation.refresh_from_db()
                self.assertTrue(delivery.failed)
                self.assertIsNone(delivery.sent_at)
                self.assertEqual(invitation.send_count, 0)
                self.assertIsNone(invitation.last_sent_at)
        self.assertEqual(delivery.attempts, 2)
        deliver_invitation(delivery.pk)
        delivery.refresh_from_db()
        self.assertFalse(delivery.failed)
        self.assertEqual(delivery.attempts, 3)
        self.assertEqual(len(mail.outbox), 1)

    def test_resend_keeps_old_link_until_new_message_is_accepted(self):
        invitation, first = self.invite(); deliver_invitation(first.pk)
        invitation.refresh_from_db(); self.eligible(invitation)
        old_digest, old_expiry = invitation.token_digest, invitation.expires_at
        resend_invitation(self.user, invitation, lambda path: 'https://request.example.test' + path)
        pending = invitation.email_deliveries.get(sent_at__isnull=True)
        resend_invitation(self.user, invitation, lambda path: 'https://request.example.test' + path)
        self.assertEqual(invitation.email_deliveries.count(), 2)
        with patch('endorsement.invitations.send_mail', return_value=0), self.assertRaises(Retry):
            deliver_invitation(pending.pk)
        invitation.refresh_from_db()
        self.assertEqual((invitation.token_digest, invitation.expires_at, invitation.send_count),
                         (old_digest, old_expiry, 1))
        deliver_invitation(pending.pk); invitation.refresh_from_db()
        self.assertEqual(invitation.token_digest, pending.token_digest)
        self.assertNotEqual(invitation.token_digest, old_digest)
        self.assertEqual(invitation.send_count, 2)
        self.assertIn('(Resent)', mail.outbox[-1].subject)

    def test_resend_can_replace_an_expired_unsent_delivery(self):
        invitation, delivery = self.invite()
        expired = timezone.now() - timedelta(minutes=2)
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(
            created_at=expired, expires_at=expired)
        EndorsementInvitationDelivery.objects.filter(pk=delivery.pk).update(expires_at=expired)
        resend_invitation(self.user, invitation, lambda path: 'https://example.test' + path)
        delivery.refresh_from_db()
        self.assertIsNotNone(delivery.cancelled_at)
        self.assertEqual(delivery.encrypted_data, '')
        pending = invitation.email_deliveries.get(cancelled_at__isnull=True)
        deliver_invitation(pending.pk)
        invitation.refresh_from_db()
        self.assertGreater(invitation.expires_at, timezone.now())
        self.assertEqual(len(mail.outbox), 1)

    def test_account_signing_does_not_create_an_email_intent(self):
        self.user.profile.cfi_features_enabled = True
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        data = self.payload()
        data.update(issuing_instructor=True, instructor_email=self.user.email)
        form = EndorsementForm(data, flight=self.flight, user=self.user, details_only=True)
        self.assertTrue(form.is_valid(), form.errors)
        invitation = send_invitation(self.user, form, lambda path: path, signing_method='account')
        self.assertTrue(invitation.account_signing)
        self.assertFalse(invitation.email_deliveries.exists())
        self.dispatch.assert_not_called()
        self.assertEqual(len(mail.outbox), 0)

    def test_revoked_signed_expired_or_deleted_requests_do_not_send(self):
        invitation, delivery = self.invite()
        for field in ('revoked_at', 'consumed_at'):
            with self.subTest(field=field):
                EndorsementInvitation.objects.filter(pk=invitation.pk).update(**{field: timezone.now()})
                deliver_invitation(delivery.pk)
                delivery.refresh_from_db()
                self.assertIsNotNone(delivery.cancelled_at)
                self.assertEqual(delivery.encrypted_data, '')
                EndorsementInvitation.objects.filter(pk=invitation.pk).update(**{field: None})
                delivery.cancelled_at = None
                delivery.save(update_fields=['cancelled_at'])
        delivery.expires_at = timezone.now() - timedelta(seconds=1)
        delivery.save(update_fields=['expires_at'])
        deliver_invitation(delivery.pk)
        self.assertEqual(len(mail.outbox), 0)
        invitation.delete()
        deliver_invitation(delivery.pk)
        self.assertEqual(len(mail.outbox), 0)

    def test_duplicate_submission_reuses_the_same_delivery(self):
        form = EndorsementForm(self.payload(), flight=self.flight, user=self.user, details_only=True)
        self.assertTrue(form.is_valid(), form.errors)
        first = send_invitation(self.user, form, lambda path: 'https://example.test' + path)
        retry = send_invitation(self.user, form, lambda path: 'https://example.test' + path)
        self.assertEqual(first.pk, retry.pk)
        self.assertEqual(EndorsementInvitationDelivery.objects.count(), 1)
        self.dispatch.assert_called_once()

    def test_concurrent_workers_send_one_message(self):
        _, delivery = self.invite()
        entered, release, second_started = Event(), Event(), Event()
        def transport(**kwargs):
            entered.set()
            if not release.wait(10):
                raise RuntimeError('test worker timed out')
            return 1
        def worker(*, second=False):
            if second:
                second_started.set()
            try:
                deliver_invitation(delivery.pk)
            finally:
                connections.close_all()
        with patch('endorsement.invitations.send_mail', side_effect=transport) as send:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(worker)
                try:
                    self.assertTrue(entered.wait(10))
                    second = pool.submit(worker, second=True)
                    self.assertTrue(second_started.wait(10))
                    self.assertFalse(second.done())
                finally:
                    release.set()
                first.result(timeout=15); second.result(timeout=15)
            self.assertEqual(send.call_count, 1)
