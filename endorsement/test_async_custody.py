import json
from unittest.mock import patch
from django.db import DatabaseError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from . import test_signing_security as signing_fixtures
from .models import Endorsement, EndorsementDelivery, EndorsementInvalidation
from profile.models import Reminder


@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    ENDORSEMENT_PUBLIC_BASE_URL='', SIGNATURE_ENCRYPTION_KEYS=[signing_fixtures.KEY], SIGNATURE_ENCRYPTION_KEY_FILE='')
class SigningFixtures(TestCase):
    setUp = signing_fixtures.SigningSecurityTests.setUp
    payload = signing_fixtures.SigningSecurityTests.payload
    invite = signing_fixtures.SigningSecurityTests.invite
    sign = signing_fixtures.SigningSecurityTests.sign
    sign_form = signing_fixtures.SigningSecurityTests.sign_form


class AsyncSigningTests(SigningFixtures):
    def request_data(self):
        return {'strokes':json.dumps([[[.1,.2],[.7,.5]]]),'stroke_aspect_ratio':3,
                'signed_at':timezone.now().isoformat(),'consent':'on'}

    def test_async_post_is_idempotent_and_receipt_recovers_a_lost_response(self):
        _,path,_=self.invite();client=Client();data=self.request_data()
        self.assertFalse(client.get(path,HTTP_ACCEPT='application/json').json()['signed'])
        with self.captureOnCommitCallbacks(execute=True):
            response=client.post(path,data,HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code,200);self.assertTrue(response.json()['signed'])
        item=Endorsement.objects.get();fingerprint=item.fingerprint
        self.assertTrue(client.get(path,HTTP_ACCEPT='application/json').json()['signed'])
        self.assertTrue(client.post(path,data,HTTP_ACCEPT='application/json').json()['signed'])
        self.assertEqual(Endorsement.objects.count(),1)
        self.assertEqual(EndorsementDelivery.objects.count(),2)
        self.queue.assert_called_once_with(item.pk)
        item.refresh_from_db();self.assertEqual(item.fingerprint,fingerprint)

    def test_plain_form_redirects_to_get_confirmation_and_invalid_json_does_not_sign(self):
        _,path,_=self.invite();client=Client()
        invalid=client.post(path,{},HTTP_ACCEPT='application/json')
        self.assertEqual(invalid.status_code,422);self.assertFalse(invalid.json()['signed'])
        self.assertFalse(Endorsement.objects.exists())
        response=client.post(path,self.request_data())
        self.assertRedirects(response,path)
        self.assertContains(client.get(path),'Endorsement Signed')
        self.assertEqual(Endorsement.objects.count(),1)


class CustodyTests(SigningFixtures):
    def test_instructor_link_shows_the_invalidation_after_signing(self):
        _,path,_=self.invite()
        data={'strokes':json.dumps([[[.1,.2],[.7,.5]]]),'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'consent':'on'}
        self.assertEqual(Client().post(path,data).status_code,302)
        item=Endorsement.objects.get()
        self.client.post(reverse('endorsement_invalidate',args=[item.pk]),{'reason':'Incorrect training details'})
        self.assertContains(Client().get(path),'Endorsement Invalidated')
        self.assertContains(Client().get(path),'Incorrect training details')

    def test_invalidation_keeps_signed_hash_and_requires_owned_confirmed_reason(self):
        item,_=self.sign('BFR');original=item.encrypted_data;fingerprint=item.fingerprint
        url=reverse('endorsement_invalidate',args=[item.pk])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code,404)
        self.assertEqual(self.client.post(url,{'reason':'Bad record'}).status_code,404)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(url),'Invalidate Endorsement')
        self.assertFalse(EndorsementInvalidation.objects.exists())
        self.assertEqual(self.client.post(url,{'reason':'   '}).status_code,200)
        self.assertFalse(EndorsementInvalidation.objects.exists())
        self.assertEqual(self.client.post(url,{'reason':'Wrong completion date'}).status_code,302)
        event=EndorsementInvalidation.objects.get();self.assertEqual(event.actor_id,self.user.pk)
        item.refresh_from_db();self.assertEqual(item.encrypted_data,original);self.assertEqual(item.fingerprint,fingerprint)
        self.assertFalse(Reminder.objects.filter(user=self.user,kind=Reminder.Kind.FLIGHT_REVIEW).exists())
        self.client.post(url,{'reason':'Changed reason'})
        event.refresh_from_db();self.assertEqual(event.reason,'Wrong completion date')
        with self.assertRaises(DatabaseError),transaction.atomic():
            EndorsementInvalidation.objects.filter(pk=event.pk).update(reason='tampered')
        audit=self.client.get(reverse('endorsement_audit',args=[item.pk])).json()
        self.assertEqual(audit['invalidation']['reason'],'Wrong completion date')
        self.assertContains(self.client.get(reverse('endorsement_detail',args=[item.pk])),'Invalidated')
        from .endorsement_pdf import endorsement_pdf
        self.assertIn(b'INVALIDATED',endorsement_pdf(item))
        self.api.force_authenticate(self.user)
        self.assertEqual(self.api.get('/api/mobile/endorsements/').data['endorsements'][0]['invalidation']['reason'],'Wrong completion date')
        page=self.client.get(reverse('endorsement_correct',args=[item.pk]))
        self.assertEqual(page.context['form']['supersedes'].value(),item.pk)
        from .endorsements import EndorsementForm
        data=self.payload();data.update(supersedes=item.pk,correction_reason='Correct completion date')
        correction,_=self.sign_form(EndorsementForm(data,flight=self.flight,user=self.user),data)
        self.assertEqual(correction.supersedes_id,item.pk)
        self.assertEqual(Endorsement.objects.count(),2)
        self.assertEqual(EndorsementInvalidation.objects.count(),1)
        self.assertEqual(Reminder.objects.get(user=self.user,kind=Reminder.Kind.FLIGHT_REVIEW).last_qualifying_date,self.day)
