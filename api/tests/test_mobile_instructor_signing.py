import json
from datetime import timedelta
from django.core import mail
from django.utils import timezone
from endorsement import test_catalog
from endorsement.test_async_custody import SigningFixtures
from endorsement.models import EndorsementInvitation,Endorsement


class MobileInstructorSigningTests(SigningFixtures):
    data=test_catalog.CatalogTests.data

    def setUp(self):
        super().setUp()
        self.user.profile.cfi_features_enabled=True
        self.user.profile.save(update_fields=['cfi_features_enabled'])

    def invitation(self,method='account',issuing=True):
        url='/api/mobile/endorsements/form/'
        response=self.api.get(url,{'kind':'A36','issuing_instructor':1 if issuing else 0})
        schema=response.data;fixture=self.data('A36')
        values={'submission_id':schema['submission_id'],**{field['name']:fixture.get(field['name'],field['value']) for field in schema['fields']}}
        if issuing:values['instructor_email']=self.user.email
        response=self.api.post(url,{'kind':'A36','fields':values,'action':'invite','issuing_instructor':issuing,'signing_method':method},format='json')
        return response

    def drawing(self):
        return {'strokes':[[[.1,.2],[.7,.5]]],'stroke_aspect_ratio':3,'signed_at':timezone.now().isoformat(),
            'signing_timezone':'America/Chicago','consent':True}

    def test_native_account_signature_is_immutable_audited_and_retry_safe(self):
        created=self.invitation();self.assertEqual(created.status_code,200,created.data)
        row=EndorsementInvitation.objects.get();self.assertTrue(row.account_signing)
        self.assertEqual(len(mail.outbox),0)
        path=f'/api/mobile/instructor/invitations/{row.pk}/sign/'
        review=self.api.get(path)
        self.assertEqual(review.status_code,200,review.data);self.assertFalse(review.data['signed'])
        self.assertIn('no-store',review['Cache-Control'])
        self.assertIn('Pat Pilot',review.data['body'])
        self.assertIn('consent',review.data)
        self.assertEqual(self.api.post(path,{**self.drawing(),'consent':False},format='json').status_code,400)
        self.assertEqual(self.api.post(path,{**self.drawing(),'pilot_name':'Tamper'},format='json').status_code,400)
        self.assertFalse(Endorsement.objects.exists())
        result=self.api.post(path,self.drawing(),format='json')
        self.assertEqual(result.status_code,200,result.data);self.assertTrue(result.data['signed'])
        item=Endorsement.objects.get();before=item.encrypted_data,item.fingerprint
        audit=item.signed_data['signing_audit']
        self.assertEqual(audit['method'],'authenticated_instructor_account')
        self.assertEqual(audit['account_user_id'],self.user.pk)
        self.assertTrue(audit['consent_accepted'])
        self.assertEqual(audit['signing_timezone'],'America/Chicago')
        self.assertIsNone(audit['invitation_sent_at'])
        self.assertEqual(item.deliveries.count(),2)
        self.assertTrue(self.api.get(path).data['signed'])
        self.assertTrue(self.api.post(path,self.drawing(),format='json').data['signed'])
        self.assertEqual(Endorsement.objects.count(),1)
        item.refresh_from_db();self.assertEqual((item.encrypted_data,item.fingerprint),before)

    def test_only_own_enabled_issuing_account_can_sign(self):
        created=self.invitation();row=EndorsementInvitation.objects.get();path=f'/api/mobile/instructor/invitations/{row.pk}/sign/'
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(path).status_code,403)
        self.other.profile.cfi_features_enabled=True;self.other.profile.save(update_fields=['cfi_features_enabled'])
        self.assertEqual(self.api.get(path).status_code,404)
        self.assertEqual(self.api.post(path,self.drawing(),format='json').status_code,404)
        self.api.force_authenticate(self.user)
        self.user.profile.cfi_features_enabled=False;self.user.profile.save(update_fields=['cfi_features_enabled'])
        self.assertEqual(self.api.get(path).status_code,403)
        self.assertFalse(Endorsement.objects.exists())

    def test_own_email_mode_request_can_be_signed_in_account_but_expired_drafts_cannot(self):
        response=self.invitation('email');self.assertEqual(response.status_code,200,response.data)
        row=EndorsementInvitation.objects.get()
        self.assertEqual(self.api.get(f'/api/mobile/instructor/invitations/{row.pk}/sign/').status_code,200)
        self.assertEqual(self.invitation('account',False).status_code,400)
        EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
        response=self.invitation();self.assertEqual(response.status_code,200,response.data)
        row=EndorsementInvitation.objects.get(pk=response.data['invitation_id'])
        EndorsementInvitation.objects.filter(pk=row.pk).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.api.post(f'/api/mobile/instructor/invitations/{row.pk}/sign/',self.drawing(),format='json').status_code,400)
        self.assertFalse(Endorsement.objects.exists())
