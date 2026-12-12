import json
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .encryption import decrypt_payload
from .models import Endorsement, EndorsementInvitation, EndorsementInvalidation
from .test_async_custody import SigningFixtures


class UnsignedEditTests(SigningFixtures):
    def pending(self):
        invitation, path, _ = self.invite()
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(created_at=timezone.now()-timedelta(minutes=2))
        self.client.force_login(self.user)
        return invitation, path

    def edited_form(self, invitation):
        url = reverse('endorsement_invitation_edit', args=[invitation.pk])
        page = self.client.get(url)
        data = self.payload()
        data.update(submission_id=str(page.context['form'].initial['submission_id']),
                    instructor_certificate='9876543CFI')
        return url, data

    def test_pending_edit_issues_new_link_without_signed_or_invalidated_record(self):
        invitation, path = self.pending()
        url, data = self.edited_form(invitation)
        self.assertContains(self.client.get(url), 'Editing an unsigned request')
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        invitation.refresh_from_db()
        self.assertIsNotNone(invitation.revoked_at)
        updated = EndorsementInvitation.objects.exclude(pk=invitation.pk).get()
        draft = decrypt_payload(updated.encrypted_data, self.user.pk)['invitation']
        self.assertEqual(draft['instructor_certificate'], '9876543CFI')
        self.assertNotEqual(updated.token_digest, invitation.token_digest)
        self.assertFalse(Endorsement.objects.exists())
        self.assertFalse(EndorsementInvalidation.objects.exists())
        self.assertEqual(Client().get(path).status_code, 404)
        # A lost-response retry does not create or email another request.
        count = len(mail.outbox)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(EndorsementInvitation.objects.count(), 2)
        self.assertEqual(len(mail.outbox), count)

    def test_outbox_failure_keeps_previous_link_live_and_values_on_form(self):
        invitation, path = self.pending()
        url, data = self.edited_form(invitation)
        with patch('endorsement.invitations.schedule_invitation_email', side_effect=RuntimeError('test failure')):
            response = self.client.post(url, data)
        self.assertContains(response, 'Invitation could not be emailed')
        self.assertContains(response, '9876543CFI')
        invitation.refresh_from_db()
        self.assertIsNone(invitation.revoked_at)
        self.assertEqual(EndorsementInvitation.objects.count(), 1)
        self.assertContains(Client().get(path), 'Instructor Signature')

    def test_signed_request_cannot_be_edited_even_from_a_stale_form(self):
        invitation, path = self.pending()
        url, data = self.edited_form(invitation)
        signed = {'strokes': json.dumps([[[.1,.2],[.7,.5]]]), 'stroke_aspect_ratio': 3,
                  'signed_at': timezone.now().isoformat(), 'consent': 'on'}
        self.assertEqual(Client().post(path, signed).status_code, 302)
        original = Endorsement.objects.get()
        frozen = original.encrypted_data
        self.assertRedirects(self.client.post(url, data), reverse('endorsement_detail', args=[original.pk]))
        self.assertEqual(EndorsementInvitation.objects.count(), 1)
        original.refresh_from_db()
        self.assertEqual(original.encrypted_data, frozen)
        self.assertFalse(EndorsementInvalidation.objects.exists())

    def test_another_account_cannot_edit_pending_request(self):
        invitation, _ = self.pending()
        self.client.force_login(self.other)
        url = reverse('endorsement_invitation_edit', args=[invitation.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, self.payload()).status_code, 404)
