import json
import re
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .endorsements import EndorsementForm
from .test_delivery_support import send_invitation
from .models import Endorsement, EndorsementInvitation, EndorsementInvalidation, EndorsementInvalidationDelivery
from .tasks import deliver_lesson_invalidation_warnings
from .test_async_custody import SigningFixtures


class ReplacementWorkflowTests(SigningFixtures):
    def original(self):
        original, _ = self.sign()
        EndorsementInvitation.objects.update(created_at=timezone.now() - timedelta(minutes=2))
        self.client.force_login(self.user)
        return original

    def replacement_data(self, original):
        return {**self.payload(), 'completed_date': self.day.isoformat(), 'platform': 'aircraft',
                'category': 'A', 'supersedes': original.pk, 'correction_reason': 'Correct instructor certificate',
                'instructor_certificate': '9999999CFI'}

    def test_confirmation_does_not_change_record_until_valid_post(self):
        original = self.original()
        frozen = original.encrypted_data, original.fingerprint
        url = reverse('endorsement_correct', args=[original.pk])
        self.assertContains(self.client.get(url), 'Invalidate and Create Replacement')
        self.assertContains(self.client.get(url), 'even if you leave the replacement unfinished')
        self.assertContains(self.client.get(reverse('endorsement_detail', args=[original.pk])), 'Signed Record Locked')
        self.assertFalse(EndorsementInvalidation.objects.exists())
        self.assertEqual(self.client.post(url, {'reason': '  '}).status_code, 200)
        self.assertFalse(EndorsementInvalidation.objects.exists())
        self.assertRedirects(self.client.post(url, {'reason': 'Correct instructor certificate'}), url)
        event = EndorsementInvalidation.objects.get(endorsement=original)
        self.assertEqual(event.actor_id, self.user.pk)
        self.assertEqual(event.reason, 'Correct instructor certificate')
        self.assertEqual(event.deliveries.count(), 2)
        self.assertEqual(Endorsement.objects.count(), 1)
        page = self.client.get(url)
        self.assertEqual(page.context['form']['supersedes'].value(), original.pk)
        self.assertEqual(page.context['form']['correction_reason'].value(), event.reason)
        self.assertNotEqual(str(page.context['form']['submission_id'].value()), str(original.submission_id))
        original.refresh_from_db()
        self.assertEqual((original.encrypted_data, original.fingerprint), frozen)

    def test_replacement_remains_unsigned_until_instructor_signs_and_preserves_chain(self):
        original = self.original()
        frozen = original.encrypted_data, original.fingerprint
        url = reverse('endorsement_correct', args=[original.pk])
        self.client.post(url, {'reason': 'Correct instructor certificate'})
        mail.outbox.clear()
        self.assertEqual(self.client.post(url, self.replacement_data(original)).status_code, 302)
        self.assertEqual(Endorsement.objects.count(), 1)
        invitation = EndorsementInvitation.objects.filter(consumed_at__isnull=True).get()
        path = re.search(r'http[^\s]+/training/sign/[^\s]+/', mail.outbox[-1].body).group()
        from urllib.parse import urlsplit
        path = urlsplit(path).path
        self.assertFalse(Client().get(path, HTTP_ACCEPT='application/json').json()['signed'])
        signed = {'strokes': json.dumps([[[.2, .3], [.8, .4]]]), 'stroke_aspect_ratio': 3,
                  'signed_at': timezone.now().isoformat(), 'consent': 'on'}
        self.assertEqual(Client().post(path, signed).status_code, 302)
        replacement = Endorsement.objects.get(supersedes=original)
        self.assertEqual(replacement.signed_data['signing_audit']['correction_reason'], 'Correct instructor certificate')
        self.assertEqual(replacement.signed_data['document']['instructor_certificate'], '9999999CFI')
        self.assertNotEqual(replacement.fingerprint, original.fingerprint)
        self.assertContains(self.client.get(reverse('endorsement_detail', args=[replacement.pk])), f'Endorsement {original.pk}')
        self.assertContains(self.client.get(reverse('endorsement_detail', args=[original.pk])), 'Replaced by')
        self.assertEqual(Client().post(path, signed).status_code, 302)
        self.assertEqual(Endorsement.objects.count(), 2)
        self.assertEqual(replacement.deliveries.count(), 2)
        self.assertRedirects(self.client.get(url), reverse('endorsement_detail', args=[replacement.pk]))
        original.refresh_from_db()
        self.assertEqual((original.encrypted_data, original.fingerprint), frozen)
        invitation.refresh_from_db()
        self.assertIsNotNone(invitation.consumed_at)

    def test_invalid_replacement_cannot_be_signed_or_overwrite_original(self):
        original = self.original()
        self.client.post(reverse('endorsement_correct', args=[original.pk]), {'reason': 'Wrong certificate'})
        form = EndorsementForm({**self.replacement_data(original), 'instructor_email': 'other@example.test'},
                               flight=self.flight, user=self.user, details_only=True)
        self.assertFalse(form.is_valid())
        self.assertIn('instructor_email', form.errors)
        self.assertFalse(Endorsement.objects.filter(supersedes=original).exists())
        with self.assertRaises(ValidationError):
            original.save()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Endorsement.objects.filter(pk=original.pk).update(completed_date=self.day - timedelta(days=1))

    def test_another_account_cannot_invalidate_or_replace(self):
        original = self.original()
        self.client.force_login(self.other)
        for url in (reverse('endorsement_correct', args=[original.pk]), reverse('endorsement_invalidate', args=[original.pk])):
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, {'reason': 'Not my record'}).status_code, 404)
        self.assertFalse(EndorsementInvalidation.objects.exists())

    def test_invalidation_retries_keep_reason_and_warn_both_original_signatories(self):
        original = self.original()
        url = reverse('endorsement_correct', args=[original.pk])
        self.client.post(url, {'reason': 'Wrong instructor certificate'})
        # A repeated confirmation reaches the replacement form, never rewrites custody.
        self.client.post(reverse('endorsement_invalidate', args=[original.pk]), {'reason': 'Different reason'})
        self.assertEqual(EndorsementInvalidation.objects.get().reason, 'Wrong instructor certificate')
        self.assertEqual(EndorsementInvalidationDelivery.objects.count(), 2)
        mail.outbox.clear()
        deliver_lesson_invalidation_warnings()
        deliver_lesson_invalidation_warnings()
        self.assertEqual({message.to[0] for message in mail.outbox}, {'pilot@example.test', 'instructor@example.test'})
        self.assertEqual(len(mail.outbox), 2)
        self.assertTrue(all('Wrong instructor certificate' in message.body for message in mail.outbox))
        self.assertTrue(all('a new instructor signature' in message.body for message in mail.outbox))

    def test_api_invitation_cannot_leave_original_valid_and_outbox_failure_rolls_back(self):
        original = self.original()
        form = EndorsementForm(self.replacement_data(original), flight=self.flight, user=self.user, details_only=True)
        self.assertTrue(form.is_valid(), form.errors)
        with patch('endorsement.invitations.schedule_invitation_email', side_effect=RuntimeError('Email unavailable')):
            with self.assertRaises(RuntimeError):
                send_invitation(self.user, form, lambda path: 'http://testserver' + path)
        self.assertFalse(EndorsementInvalidation.objects.exists())
        send_invitation(self.user, form, lambda path: 'http://testserver' + path)
        self.assertTrue(EndorsementInvalidation.objects.filter(endorsement=original).exists())
        self.assertFalse(Endorsement.objects.filter(supersedes=original).exists())

    def test_replacement_form_cannot_drop_its_original_reference(self):
        original = self.original()
        url = reverse('endorsement_correct', args=[original.pk])
        self.client.post(url, {'reason': 'Wrong certificate'})
        data = self.replacement_data(original)
        data.pop('supersedes')
        data.pop('correction_reason')
        response = self.client.post(url, data)
        self.assertContains(response, 'The replacement must reference this signed record.')
        self.assertEqual(EndorsementInvitation.objects.filter(consumed_at__isnull=True).count(), 0)
        self.assertEqual(Endorsement.objects.count(), 1)


    def test_replacement_notice_identifies_faa_date_and_student(self):
        original = self.original()
        url = reverse('endorsement_correct', args=[original.pk])
        self.client.post(url, {'reason': 'Correct instructor certificate'})
        response = self.client.get(url)
        self.assertContains(response, original.reference_label)
        self.assertNotContains(response, f'>Endorsement {original.pk}</a>. The original')


    def test_invalidated_record_is_watermarked_and_muted_in_list(self):
        original = self.original()
        self.client.post(reverse('endorsement_invalidate', args=[original.pk]), {'reason': 'Incorrect details'})
        detail = self.client.get(reverse('endorsement_detail', args=[original.pk]))
        self.assertContains(detail, 'class="endorsement-watermark"')
        self.assertContains(detail, '>INVALID</span>')
        listing = self.client.get(reverse('training'))
        self.assertContains(listing, 'data-endorsement-state="invalidated" class="endorsement-expired"')
        self.assertNotContains(listing, f'href="{reverse("endorsement_pdf", args=[original.pk])}"')
        state = self.client.get(reverse('endorsement_status'), {'id': original.pk}).json()
        self.assertEqual(state['endorsements'][0]['state'], 'invalidated')
