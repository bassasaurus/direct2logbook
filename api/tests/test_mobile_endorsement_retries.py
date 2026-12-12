"""Retry the same operation after failures without duplicating invitations or signatures."""
from unittest.mock import patch
from django.core import mail
from django.db import DatabaseError
from django.utils import timezone
from endorsement.test_async_custody import SigningFixtures
from endorsement.test_catalog import CatalogTests
from endorsement.models import Endorsement,EndorsementInvitation,EndorsementDelivery,EndorsementLifecycle


class MobileEndorsementRetryTests(SigningFixtures):
    data=CatalogTests.data
    url='/api/mobile/endorsements/form/'

    def setUp(self):
        super().setUp()
        self.user.profile.cfi_features_enabled=True
        self.user.profile.save(update_fields=['cfi_features_enabled'])

    def draft(self,method='email'):
        schema=self.api.get(self.url,{'kind':'A36','issuing_instructor':1}).data
        fixture=self.data('A36',instructor_email=self.user.email)
        values={field['name']:fixture.get(field['name'],field['value']) for field in schema['fields']}
        values['submission_id']=schema['submission_id']
        return {'kind':'A36','fields':values,'issuing_instructor':True,'signing_method':method,'action':'invite'}

    def drawing(self):
        return {'strokes':[[[.1,.2],[.7,.5]]],'stroke_aspect_ratio':3,'consent':True,
            'signed_at':timezone.now().isoformat(),'signing_timezone':'America/Chicago'}

    def test_failed_email_is_retryable_and_same_submission_sends_only_once(self):
        body=self.draft()
        with patch('endorsement.invitations.send_mail',side_effect=OSError('TEST ONLY: transport unavailable')):
            failed=self.api.post(self.url,body,format='json')
        self.assertEqual(failed.status_code,200,failed.data)
        row=EndorsementInvitation.objects.get()
        delivery=row.email_deliveries.get()
        self.assertTrue(delivery.failed)
        self.assertIsNone(row.last_sent_at)
        self.assertFalse(Endorsement.objects.exists())
        from endorsement.tasks import deliver_invitation
        deliver_invitation(delivery.pk)
        first=self.api.post(self.url,body,format='json')
        self.assertEqual(first.status_code,200,first.data)
        row=EndorsementInvitation.objects.get();identity=row.pk,row.token_digest,row.encrypted_data
        # Repeated sends model a reply that never arrived at the phone.
        for _ in range(3):
            self.assertEqual(self.api.post(self.url,body,format='json').data,first.data)
        row.refresh_from_db()
        self.assertEqual((row.pk,row.token_digest,row.encrypted_data),identity)
        self.assertEqual(row.send_count,1);self.assertEqual(len(mail.outbox),1)
        self.assertEqual(EndorsementInvitation.objects.count(),1)
        changed={**body,'fields':{**body['fields'],'pilot_name':'Changed after uncertain send'}}
        self.assertEqual(self.api.post(self.url,changed,format='json').status_code,400)
        self.assertEqual(len(mail.outbox),1)

    def test_signing_failure_rolls_back_everything_then_retry_signs_once(self):
        sent=self.api.post(self.url,self.draft('account'),format='json')
        self.assertEqual(sent.status_code,200,sent.data)
        row=EndorsementInvitation.objects.get();path=f'/api/mobile/instructor/invitations/{row.pk}/sign/'
        self.api.raise_request_exception=False
        with patch('endorsement.models.EndorsementLifecycle.objects.create',side_effect=DatabaseError('TEST ONLY: interrupted transaction')):
            failed=self.api.post(path,self.drawing(),format='json')
        self.api.raise_request_exception=True
        self.assertEqual(failed.status_code,503)
        row.refresh_from_db();self.assertIsNone(row.consumed_at);self.assertIsNone(row.endorsement_id)
        self.assertFalse(Endorsement.objects.exists());self.assertFalse(EndorsementDelivery.objects.exists())
        result=self.api.post(path,self.drawing(),format='json')
        self.assertEqual(result.status_code,200,result.data)
        self.assertTrue(result.data['signed'])
        self.assertEqual(Endorsement.objects.count(),1);self.assertEqual(EndorsementLifecycle.objects.count(),1)
        self.assertEqual(EndorsementDelivery.objects.count(),2)

    def test_lost_account_signing_response_recovers_existing_receipt_without_resigning(self):
        body=self.draft('account')
        sent=self.api.post(self.url,body,format='json')
        self.assertEqual(sent.status_code,200,sent.data)
        self.assertEqual(self.api.post(self.url,body,format='json').data,sent.data)
        row=EndorsementInvitation.objects.get();path=f'/api/mobile/instructor/invitations/{row.pk}/sign/'
        result=self.api.post(path,self.drawing(),format='json')
        self.assertEqual(result.status_code,200,result.data)
        original=Endorsement.objects.get();identity=original.pk,original.encrypted_data,original.fingerprint
        self.assertEqual(self.api.get(path).data,result.data)
        for _ in range(3):
            # The app may generate a later client timestamp on each retry.
            self.assertEqual(self.api.post(path,self.drawing(),format='json').data,result.data)
        row.refresh_from_db();original.refresh_from_db()
        self.assertEqual((original.pk,original.encrypted_data,original.fingerprint),identity)
        self.assertEqual(row.endorsement_id,original.pk);self.assertTrue(row.consumed_at)
        self.assertEqual(EndorsementInvitation.objects.count(),1);self.assertEqual(Endorsement.objects.count(),1)
        self.assertEqual(EndorsementLifecycle.objects.count(),1);self.assertEqual(EndorsementDelivery.objects.count(),2)
        self.assertEqual(len(mail.outbox),0)
