import re
from datetime import timedelta
from urllib.parse import urlsplit
from unittest.mock import patch

from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .correction_requests import review_path
from .models import Endorsement, EndorsementInvitation, EndorsementCorrectionRequest
from .tasks import deliver_endorsement, deliver_correction_requests
from .test_async_custody import SigningFixtures


class InstructorCorrectionTests(SigningFixtures):
    def review_link(self, message):
        return urlsplit(re.search(r'https?://[^\s]+/training/review/[^\s]+/',message.body).group()).path

    def request_change(self, path, reason='Correct the completion date'):
        with patch('endorsement.tasks.queue_correction_request') as queue, self.captureOnCommitCallbacks(execute=True):
            response = Client().post(path, {'reason':reason})
        return response, queue

    def test_invitation_offers_correction_and_request_cancels_old_signing_link(self):
        invitation, sign_path, _ = self.invite()
        path = self.review_link(mail.outbox[-1])
        self.assertContains(Client().get(path),'Request Correction from Pilot')
        self.assertEqual(Client().post(path,{'reason':'  '}).status_code,200)
        invitation.refresh_from_db();self.assertIsNone(invitation.revoked_at)
        response, queue = self.request_change(path)
        self.assertRedirects(response,path)
        item = EndorsementCorrectionRequest.objects.get()
        self.assertEqual(item.invitation_id,invitation.pk)
        self.assertIsNone(item.endorsement_id)
        queue.assert_called_once_with(item.pk)
        invitation.refresh_from_db();self.assertIsNotNone(invitation.revoked_at)
        self.assertEqual(Client().get(sign_path).status_code,404)
        self.assertEqual(Endorsement.objects.count(),0)
        self.request_change(path,'Overwrite reason')
        item.refresh_from_db();self.assertEqual(item.reason,'Correct the completion date')
        self.assertEqual(EndorsementCorrectionRequest.objects.count(),1)

    def test_signed_instructor_copy_contains_review_link_but_pilot_copy_does_not(self):
        endorsement,_ = self.sign()
        frozen = endorsement.encrypted_data, endorsement.fingerprint
        mail.outbox.clear();deliver_endorsement(endorsement.pk)
        pilot = next(m for m in mail.outbox if m.to==['pilot@example.test'])
        instructor = next(m for m in mail.outbox if m.to==['instructor@example.test'])
        self.assertNotIn('/training/review/',pilot.body)
        path = self.review_link(instructor)
        page = Client().get(path)
        self.assertContains(page,endorsement.signed_data['body'])
        self.assertContains(page,'This signed record is locked')
        self.request_change(path)
        event = EndorsementCorrectionRequest.objects.get()
        self.assertEqual(event.endorsement_id,endorsement.pk)
        endorsement.refresh_from_db()
        self.assertEqual((endorsement.encrypted_data,endorsement.fingerprint),frozen)
        self.assertFalse(hasattr(endorsement,'invalidation'))
        self.assertEqual(Endorsement.objects.count(),1)

    def test_review_links_reject_tampering_expiry_and_rotated_invitation_links(self):
        item,_ = self.sign()
        path = review_path(endorsement=item)
        self.assertEqual(Client().get(path.replace('/review/','/review/x',1)).status_code,404)
        with patch('django.core.signing.time.time',return_value=timezone.now().timestamp()-8*86400):
            expired = review_path(endorsement=item)
        self.assertEqual(Client().get(expired).status_code,404)
        EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
        invitation,_,_ = self.invite()
        old = self.review_link(mail.outbox[-1])
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(token_digest='0'*64)
        self.assertEqual(Client().get(old).status_code,404)
        self.assertEqual(EndorsementCorrectionRequest.objects.count(),0)

    def test_pilot_gets_durable_email_and_other_accounts_cannot_open_correction(self):
        invitation,_,_ = self.invite()
        self.request_change(self.review_link(mail.outbox[-1]))
        item = EndorsementCorrectionRequest.objects.get()
        mail.outbox.clear()
        with patch('endorsement.tasks.EmailMessage.send',side_effect=RuntimeError('Mail unavailable')):
            deliver_correction_requests(item.pk)
        item.refresh_from_db();self.assertIsNone(item.notified_at);self.assertEqual(item.attempts,1)
        deliver_correction_requests(item.pk);deliver_correction_requests(item.pk)
        self.assertEqual(len(mail.outbox),1)
        self.assertEqual(mail.outbox[0].to,['pilot@example.test'])
        self.assertIn(item.reason,mail.outbox[0].body)
        url = reverse('pilot_endorsement_correction',args=[item.pk])
        self.assertEqual(Client().get(url).status_code,302)
        self.client.force_login(self.other);self.assertEqual(self.client.get(url).status_code,404)
        self.client.force_login(self.user)
        page = self.client.get(url)
        self.assertEqual(page.status_code,200)
        self.assertEqual(page.context['form']['instructor_email'].value(),'instructor@example.test')
        self.assertNotEqual(str(page.context['form']['submission_id'].value()),str(invitation.submission_id))

    def test_signed_request_prefills_invalidation_reason_and_keeps_confirmation(self):
        endorsement,_ = self.sign()
        self.request_change(review_path(endorsement=endorsement))
        row = EndorsementCorrectionRequest.objects.get()
        self.client.force_login(self.user)
        response = self.client.get(reverse('pilot_endorsement_correction',args=[row.pk]))
        self.assertContains(response,'Invalidate and Create Replacement')
        self.assertEqual(response.context['form']['reason'].value(),row.reason)
        self.assertFalse(hasattr(Endorsement.objects.get(pk=endorsement.pk),'invalidation'))

    def test_unsigned_correction_creates_new_invitation_then_resolves_request(self):
        invitation,_,data = self.invite()
        self.request_change(self.review_link(mail.outbox[-1]))
        row = EndorsementCorrectionRequest.objects.get()
        EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
        self.client.force_login(self.user)
        url = reverse('pilot_endorsement_correction',args=[row.pk])
        page = self.client.get(url)
        data.update(submission_id=str(page.context['form']['submission_id'].value()),instructor_certificate='9999999CFI')
        response = self.client.post(url,data)
        self.assertEqual(response.status_code,302, response.context['form'].errors if response.status_code != 302 and response.context and 'form' in response.context else '')
        row.refresh_from_db();self.assertIsNotNone(row.resolved_at)
        invitation.refresh_from_db();self.assertIsNotNone(invitation.revoked_at)
        self.assertEqual(EndorsementInvitation.objects.filter(revoked_at__isnull=True,consumed_at__isnull=True).count(),1)
        self.assertEqual(Endorsement.objects.count(),0)
