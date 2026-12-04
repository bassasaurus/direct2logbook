"""Read-only, account-scoped signing receipts and Training presentation."""
import uuid
from datetime import timedelta
from cryptography.fernet import Fernet
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from endorsement import test_endorsements as fixtures
from endorsement.models import EndorsementInvitation


@override_settings(SECURE_SSL_REDIRECT=False,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()], SIGNATURE_ENCRYPTION_KEY_FILE='')
class LiveSignoffTests(TestCase):
    setUp = fixtures.EndorsementTests.setUp
    payload = fixtures.EndorsementTests.payload
    sign = fixtures.EndorsementTests.sign
    sign_form = fixtures.EndorsementTests.sign_form

    def invitation(self, user=None, **changes):
        return EndorsementInvitation.objects.create(user=user or self.user,
            submission_id=uuid.uuid4(), token_digest=uuid.uuid4().hex,
            encrypted_data='not returned by the status endpoint',
            expires_at=timezone.now()+timedelta(hours=1), **changes)

    def test_receipts_require_login_ownership_and_never_expose_drafts_or_tokens(self):
        mine = self.invitation()
        foreign = self.invitation(self.other)
        url = reverse('endorsement_invitation_status')
        self.assertEqual(self.client.get(url, {'id': mine.pk}).status_code, 302)
        self.client.force_login(self.user)
        response = self.client.get(url, {'id': [mine.pk, foreign.pk, 999999]})
        self.assertEqual(response.json(), {'invitations': [{'id': mine.pk, 'state': 'pending'}]})
        self.assertIn('no-store', response['Cache-Control'])
        self.assertNotContains(response, 'token_digest')
        self.assertNotContains(response, 'encrypted_data')
        self.assertEqual(self.client.post(url).status_code, 405)
        self.assertEqual(self.client.get(url, {'id': 'invalid'}).status_code, 400)
        self.assertEqual(self.client.get(url, {'id': ['1']*201}).status_code, 400)

    def test_signed_cancelled_and_expired_receipts_return_terminal_states(self):
        item, _ = self.sign()
        signed = EndorsementInvitation.objects.get(endorsement=item)
        cancelled = self.invitation(revoked_at=timezone.now())
        expired = self.invitation()
        EndorsementInvitation.objects.filter(pk=expired.pk).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.client.force_login(self.user)
        response = self.client.get(reverse('endorsement_invitation_status'),
            {'id': [signed.pk, cancelled.pk, expired.pk]})
        receipts = {row['id']: row for row in response.json()['invitations']}
        self.assertEqual(receipts[signed.pk], {'id': signed.pk, 'state': 'signed',
            'url': reverse('endorsement_detail', args=[item.pk])})
        self.assertEqual(receipts[cancelled.pk]['state'], 'cancelled')
        self.assertEqual(receipts[expired.pk]['state'], 'expired')

    def test_training_has_endorsements_and_certificates_tabs(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('training'))
        self.assertContains(response, 'id="training-endorsements-tab"')
        self.assertContains(response, '>Endorsements Received</button>')
        self.assertContains(response, 'id="training-certificates-tab"')
        self.assertContains(response, '>Certificate Progress</button>')
        self.assertContains(response, '>Flight Lessons Received</button>')
        html = response.content.decode()
        self.assertLess(html.index('id="training-endorsements-tab"'), html.index('id="training-lessons-tab"'))
        self.assertLess(html.index('id="training-lessons-tab"'), html.index('id="training-certificates-tab"'))
        self.assertNotContains(response, 'Coming Soon')
        for certificate in ('private', 'instrument', 'commercial', 'atp'):
            self.assertContains(response, f'id="certificate-{certificate}"')
        self.assertContains(response, 'Part 61 Airplane Requirements')
        self.assertNotContains(response, '1,250 hours')
        self.assertContains(response, 'aria-labelledby="training-certificates-tab"')

    def test_flight_form_and_logbook_use_the_endorsement_calendar(self):
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)
        for url in [reverse('flight_create'), reverse('flight_update', args=[self.flight.pk]), reverse('flight_list')]:
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertContains(page, 'vendor/flatpickr/flatpickr.min.js')
                self.assertContains(page, 'js/endorsement_calendar.js')
                self.assertNotContains(page, ').datepicker({')


    def test_signature_media_cache_version_is_a_query_not_part_of_the_filename(self):
        from profile.signature_forms import SignatureForm
        media = str(SignatureForm().media)
        self.assertIn('signature_strokes.js?v=responsive-4', media)
        self.assertNotIn('signature_strokes.js%3F', media)
