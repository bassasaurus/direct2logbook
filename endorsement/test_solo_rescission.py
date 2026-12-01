import json,re
from datetime import timedelta
from urllib.parse import urlsplit
from unittest.mock import patch
from django.test import Client,override_settings
from django.core import mail
from django.urls import reverse
from django.utils import timezone
from .test_async_custody import SigningFixtures
from .models import Endorsement,EndorsementInvalidation,EndorsementInvalidationDelivery,EndorsementRescissionChallenge,EndorsementLifecycle
from .solo_rescission import rescission_path
from .tasks import deliver_lesson_invalidation_warnings,check_endorsement_expiry


class SoloRescissionTests(SigningFixtures):
    def solo(self):
        _,path,_=self.invite(kind='A06',issuer_role='flight_instructor',authorization_days=90,weather_limitations='TEST ONLY - instructor-defined limitations')
        response=Client().post(path,{'strokes':json.dumps([[[.1,.2],[.7,.5]]]),'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'consent':'on'})
        self.assertEqual(response.status_code,302)
        return Endorsement.objects.latest('pk')

    def confirmation(self,item):
        mail.outbox.clear()
        response=Client().post(rescission_path(item),{'reason':'TEST ONLY: solo limitations review'})
        self.assertContains(response,'Nothing has been withdrawn yet')
        self.assertEqual(mail.outbox[-1].to,['instructor@example.test'])
        return urlsplit(re.search(r'https?://[^\s]+/training/solo/confirm/[^\s]+/',mail.outbox[-1].body).group()).path

    def test_fresh_original_instructor_email_and_explicit_confirmation_are_required(self):
        item=self.solo();frozen=item.encrypted_data,item.fingerprint
        path=self.confirmation(item)
        self.assertFalse(EndorsementInvalidation.objects.exists())
        confirmation_page = Client().get(path)
        self.assertEqual(confirmation_page.status_code,200)
        self.assertContains(confirmation_page, 'site-page-width')
        self.assertEqual(Client().post(path,{}).status_code,200)
        self.assertFalse(EndorsementInvalidation.objects.exists())
        with patch('endorsement.tasks.queue_invalidation_warnings') as queue,self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(Client().post(path,{'confirm':'on'}).status_code,302)
        queue.assert_called_once()
        event=EndorsementInvalidation.objects.get(endorsement=item)
        self.assertEqual(event.source,'instructor_void');self.assertIsNone(event.actor_id)
        self.assertEqual(event.deliveries.count(),2)
        self.assertEqual(Client().post(path,{'confirm':'on'}).status_code,200)
        self.assertEqual(EndorsementInvalidation.objects.count(),1)
        item.refresh_from_db();self.assertEqual((item.encrypted_data,item.fingerprint),frozen)
        mail.outbox.clear();deliver_lesson_invalidation_warnings();deliver_lesson_invalidation_warnings()
        self.assertEqual(len(mail.outbox),2)
        self.assertEqual({m.to[0] for m in mail.outbox},{'pilot@example.test','instructor@example.test'})
        self.assertTrue(all('VOID' in m.subject for m in mail.outbox))
        self.assertTrue(all(len(m.attachments) == 1 for m in mail.outbox))
        self.assertTrue(all(m.attachments[0].filename.endswith(' - VOID.pdf') for m in mail.outbox))
        self.client.force_login(self.user)
        page=self.client.get(reverse('training'))
        self.assertContains(page,'VOID - Rescinded');self.assertContains(page,'class="text-danger"')
        self.assertContains(page, 'class="endorsement-rescinded"')
        states = self.client.get(reverse('endorsement_status'), {'id':item.pk}).json()
        self.assertEqual(states['endorsements'], [{'id':item.pk, 'state':'rescinded'}])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('endorsement_status'), {'id':item.pk}).json()['endorsements'], [])

    def test_request_action_says_notify_student_but_still_requires_confirmation(self):
        item = self.solo()
        response = Client().get(rescission_path(item))
        self.assertContains(response, '>Notify Student</button>')
        self.assertContains(response, 'site-page-width')
        self.assertNotContains(response, 'Email Instructor to Confirm')
        self.confirmation(item)
        self.assertFalse(EndorsementInvalidation.objects.filter(endorsement=item).exists())

    def test_expired_list_row_has_no_clickable_links(self):
        item = self.solo()
        self.client.force_login(self.user)
        with patch('endorsement.solo_rescission.timezone.localdate', return_value=item.lifecycle.expires_on + timedelta(days=1)):
            response = self.client.get(reverse('training'))
            detail = self.client.get(reverse('endorsement_detail', args=[item.pk]))
        self.assertNotContains(detail, 'Download / Print PDF')
        self.assertContains(response, 'class="endorsement-expired"')
        row = response.content.decode().split('class="endorsement-expired">', 1)[1].split('</tr>', 1)[0]
        self.assertIn('Expired', row)
        self.assertIn('aria-disabled="true"', row)
        self.assertNotIn('<a', row)
        EndorsementLifecycle.objects.filter(endorsement=item).update(expires_at=timezone.now()-timedelta(seconds=1))
        states = self.client.get(reverse('endorsement_status'), {'id':item.pk}).json()
        self.assertEqual(states['endorsements'], [{'id':item.pk, 'state':'expired'}])

    def test_rescission_link_has_no_arbitrary_one_year_cutoff(self):
        from django.core import signing
        from .solo_rescission import SALT, load_rescission
        item = self.solo()
        with patch('django.core.signing.time.time', return_value=(timezone.now()-timedelta(days=400)).timestamp()):
            token = signing.dumps({'id':item.pk, 'fingerprint':item.fingerprint}, salt=SALT)
        self.assertEqual(load_rescission(token).pk, item.pk)

    def test_authorization_expiry_ends_both_request_and_confirmation(self):
        from .solo_rescission import send_confirmation, confirm_rescission
        from django.core.exceptions import ValidationError
        item = self.solo()
        link = rescission_path(item)
        self.confirmation(item)
        challenge = item.rescission_challenges.get()
        with patch('endorsement.expiry.timezone.localdate', return_value=item.lifecycle.expires_on):
            self.assertEqual(Client().get(link).status_code, 200)
        with patch('endorsement.expiry.timezone.localdate', return_value=item.lifecycle.expires_on+timedelta(days=1)):
            self.assertEqual(Client().get(link).status_code, 404)
            with self.assertRaisesMessage(ValidationError, 'authorization has expired'):
                send_confirmation(item, 'Test request')
            with self.assertRaisesMessage(ValidationError, 'authorization has expired'):
                confirm_rescission(challenge)
        self.assertFalse(EndorsementInvalidation.objects.exists())

    def test_non_solo_knowledge_and_check_records_cannot_be_rescinded(self):
        item,_=self.sign('BFR')
        self.assertEqual(Client().get(rescission_path(item)).status_code,404)
        item.kind='A03'
        from django.core import signing
        from .solo_rescission import SALT
        forged=signing.dumps({'id':item.pk,'fingerprint':item.fingerprint},salt=SALT)
        self.assertEqual(Client().post(reverse('instructor_solo_rescission',args=[forged]),{'reason':'Bad'}).status_code,404)
        self.assertFalse(EndorsementRescissionChallenge.objects.exists())

    def test_expired_confirmation_tampering_and_missing_csrf_cannot_void(self):
        item=self.solo();path=self.confirmation(item)
        self.assertEqual(Client(enforce_csrf_checks=True).post(path,{'confirm':'on'}).status_code,403)
        self.assertEqual(Client().get(path.replace('/confirm/','/confirm/x',1)).status_code,404)
        EndorsementRescissionChallenge.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(Client().post(path,{'confirm':'on'}).status_code,404)
        self.assertFalse(EndorsementInvalidation.objects.exists())

    def test_expiry_notifies_pilot_once_and_not_on_expiry_day(self):
        item=self.solo();lifecycle=item.lifecycle;expiry=lifecycle.expires_on
        mail.outbox.clear()
        with patch('endorsement.tasks.timezone.now',return_value=lifecycle.expires_at-timedelta(seconds=1)):check_endorsement_expiry(item.pk)
        self.assertEqual(len(mail.outbox),0)
        with patch('endorsement.tasks.timezone.now',return_value=item.lifecycle.expires_at):
            check_endorsement_expiry(item.pk);check_endorsement_expiry(item.pk)
        self.assertEqual(len(mail.outbox),1);self.assertEqual(mail.outbox[0].to,['pilot@example.test'])
        lifecycle.refresh_from_db();self.assertIsNotNone(lifecycle.notified_at)

    def test_expiry_email_failure_retries_and_void_records_do_not_send_expiry_email(self):
        item=self.solo();expiry=item.lifecycle.expires_on
        mail.outbox.clear()
        with patch('endorsement.tasks.timezone.now',return_value=item.lifecycle.expires_at):
            with patch('endorsement.tasks.EmailMessage.send',side_effect=RuntimeError('Mail down')):check_endorsement_expiry(item.pk)
            item.lifecycle.refresh_from_db();self.assertIsNone(item.lifecycle.notified_at)
            check_endorsement_expiry(item.pk)
        self.assertEqual(len(mail.outbox),1)
        item.lifecycle.refresh_from_db();self.assertEqual(item.lifecycle.attempts,2)
        EndorsementLifecycle.objects.filter(endorsement=item).update(notified_at=None)
        EndorsementInvalidation.objects.create(endorsement=item,source='instructor_void',actor_id=None,reason='TEST ONLY')
        mail.outbox.clear()
        with patch('endorsement.tasks.timezone.now',return_value=item.lifecycle.expires_at):
            check_endorsement_expiry(item.pk)
        self.assertEqual(len(mail.outbox),0)

    @override_settings(DEBUG=False,LOCAL_RESTORE_MODE=True,LOCAL_ENDORSEMENT_DISABLE_INVITATION_LIMITS=True)
    def test_testing_limit_bypass_cannot_apply_in_production(self):
        from .invitations import invitation_limits_disabled
        self.assertFalse(invitation_limits_disabled())

    def test_email_actions_are_named_and_rescind_is_only_offered_after_solo_signing(self):
        from .tasks import deliver_endorsement
        item=self.solo()
        invitation_message=mail.outbox[0]
        invitation_html=invitation_message.alternatives[0][0]
        self.assertIn('>Sign Now</a>',invitation_html)
        self.assertIn('>Request Changes</a>',invitation_html)
        self.assertNotIn('>Rescind</a>',invitation_html)
        mail.outbox.clear();deliver_endorsement(item.pk)
        instructor=next(m for m in mail.outbox if m.to==['instructor@example.test'])
        html=instructor.alternatives[0][0]
        self.assertIn('>Rescind</a>',html)
        self.assertIn('The Rescind link remains available throughout this solo authorization.', html)
        self.assertIn('The Rescind link remains available throughout this solo authorization.', next(m.body for m in mail.outbox if m.to == ['instructor@example.test']))
        self.assertIn('>Request Changes</a>',html)
        self.assertNotIn('>Sign Now</a>',html)

    @override_settings(DEBUG=True,LOCAL_RESTORE_MODE=True,LOCAL_ENDORSEMENT_DISABLE_INVITATION_LIMITS=True)
    def test_testing_limit_bypass_is_local_only(self):
        from .invitations import invitation_limits_disabled
        self.assertTrue(invitation_limits_disabled())
        with override_settings(LOCAL_RESTORE_MODE=False):self.assertFalse(invitation_limits_disabled())
