from datetime import timedelta
from unittest.mock import patch
from django.test import TestCase,SimpleTestCase,override_settings
from django.utils import timezone
from django.core import mail
from django.core.exceptions import ValidationError
from django.urls import reverse
from cryptography.fernet import Fernet
from . import test_endorsements as fixtures
from .endorsements import EndorsementForm
from .test_delivery_support import send_invitation, resend_invitation
from .models import EndorsementInvitation

@override_settings(SECURE_SSL_REDIRECT=False,EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
 ENDORSEMENT_PUBLIC_BASE_URL='https://test.example',SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()],SIGNATURE_ENCRYPTION_KEY_FILE='')
class InvitationResendTests(TestCase):
    setUp=fixtures.EndorsementTests.setUp
    payload=fixtures.EndorsementTests.payload
    def invite(self):
        form=EndorsementForm(self.payload(),flight=self.flight,user=self.user,details_only=True)
        self.assertTrue(form.is_valid(),form.errors)
        row=send_invitation(self.user,form,lambda path:'http://localhost:8000'+path)
        self.assertIn('https://test.example/training/sign/',mail.outbox[-1].body)
        return row
    def eligible(self,row):
        row.last_sent_at=timezone.now()-timedelta(minutes=2);row.save(update_fields=['last_sent_at'])
    def test_resend_rotates_link_and_keeps_one_pending_request(self):
        row=self.invite();old=row.token_digest;self.eligible(row)
        resend_invitation(self.user,row,lambda path:'http://localhost:8000'+path)
        row.refresh_from_db();self.assertNotEqual(row.token_digest,old)
        self.assertEqual(row.send_count,2);self.assertEqual(EndorsementInvitation.objects.count(),1)
        self.assertEqual(len(mail.outbox),2)
        self.assertIn('FAA - A69',mail.outbox[-1].subject)
        self.assertNotIn('localhost:8000',mail.outbox[-1].body)
    def test_resend_is_bounded_and_revoked_or_completed_links_cannot_be_resent(self):
        row=self.invite()
        with self.assertRaisesMessage(ValidationError,'one minute'):resend_invitation(self.user,row,lambda path:path)
        self.eligible(row);row.send_count=5;row.save(update_fields=['send_count'])
        with self.assertRaisesMessage(ValidationError,'Maximum five'):resend_invitation(self.user,row,lambda path:path)
        row.revoked_at=timezone.now();row.save(update_fields=['revoked_at'])
        with self.assertRaisesMessage(ValidationError,'no longer'):resend_invitation(self.user,row,lambda path:path)
    def test_delivery_failure_does_not_invalidate_the_previous_link(self):
        row=self.invite();self.eligible(row);old=row.token_digest
        with patch('endorsement.invitations.send_mail',side_effect=RuntimeError('offline')):
            resend_invitation(self.user,row,lambda path:path)
        pending=row.email_deliveries.get(sent_at__isnull=True)
        self.assertTrue(pending.failed)
        self.assertIsNone(pending.sent_at)
        row.refresh_from_db();self.assertEqual(row.token_digest,old);self.assertEqual(row.send_count,1)
    def test_web_and_mobile_resend_are_owned_post_actions(self):
        row=self.invite();self.eligible(row)
        self.client.force_login(self.user)
        page=self.client.get(reverse('training'));self.assertContains(page,reverse('endorsement_invitation_resend',args=[row.pk]))
        self.assertEqual(self.client.get(reverse('endorsement_invitation_resend',args=[row.pk])).status_code,405)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.post(f'/api/mobile/endorsements/invitations/{row.pk}/resend/').status_code,404)
        self.api.force_authenticate(self.user)
        self.assertEqual(self.api.post(f'/api/mobile/endorsements/invitations/{row.pk}/resend/').status_code,200)

class LocalPDFDeliveryTests(SimpleTestCase):
    def test_explicit_live_local_email_uses_background_delivery(self):
        from .tasks import queue_endorsement_delivery
        with override_settings(LOCAL_RESTORE_MODE=True,LOCAL_RESTORE_LIVE_EMAIL=True),patch('endorsement.tasks.deliver_endorsement') as delivery:
            queue_endorsement_delivery(123);delivery.assert_not_called()
            delivery.app.connection_for_write.assert_called_once_with(connect_timeout=2)
            delivery.apply_async.assert_called_once_with(args=[123],connection=delivery.app.connection_for_write.return_value.__enter__.return_value,retry=False,timeout=2)
    def test_production_keeps_background_delivery(self):
        from .tasks import queue_endorsement_delivery
        with override_settings(LOCAL_RESTORE_MODE=False),patch('endorsement.tasks.deliver_endorsement') as delivery:
            queue_endorsement_delivery(123);delivery.assert_not_called()
            delivery.apply_async.assert_called_once_with(args=[123],connection=delivery.app.connection_for_write.return_value.__enter__.return_value,retry=False,timeout=2)

    def test_queue_outage_never_turns_a_saved_signature_into_a_failed_request(self):
        from .tasks import queue_endorsement_delivery
        with patch('endorsement.tasks.deliver_endorsement') as delivery:
            delivery.apply_async.side_effect=RuntimeError('broker unavailable')
            queue_endorsement_delivery(123)
            delivery.assert_not_called()
