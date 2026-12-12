from datetime import timedelta
import json
import re
from django.core import mail
from django.test import Client
from django.utils import timezone
from endorsement.models import Endorsement, EndorsementInvitation
from endorsement.test_async_custody import SigningFixtures
from endorsement import test_lesson_custody
from endorsement.correction_requests import request_correction


class MobileLessonTests(SigningFixtures):
    lesson = test_lesson_custody.LessonCustodyTests.lesson

    def url(self, form=False, flight=None):
        return f'/api/mobile/flights/{flight or self.flight.pk}/{"lesson-form" if form else "lessons"}/'

    def fields(self, context=None):
        response=self.api.get(self.url(True),context or {})
        self.assertEqual(response.status_code,200,response.data)
        schema=response.data
        values={field['name']:field['value'] for field in schema['fields']}
        values.update(submission_id=schema['submission_id'],pilot_name='Pat Pilot',pilot_email='pilot@example.test',
            detail_1='Slow flight and stalls',instructor_name='Indy Instructor',instructor_certificate='7654321CFI',
            instructor_email='instructor@example.test',instructor_date_type='RE',
            instructor_end_date=(self.day+timedelta(days=400)).isoformat(),issuer_role='flight_instructor')
        return values

    def send(self, values, action='invite', context=None):
        return self.api.post(self.url(True),{'action':action,'context':context or {},'fields':values},format='json')

    def test_schema_preview_validation_and_idempotent_invitation(self):
        values=self.fields()
        preview=self.send(values,'preview')
        self.assertEqual(preview.status_code,200,preview.data)
        self.assertTrue(preview.data['valid'],preview.data['errors'])
        self.assertIn('Slow flight and stalls',preview.data['preview_body'])
        self.assertEqual(len(mail.outbox),0)
        first=self.send(values);self.assertEqual(first.status_code,200,first.data)
        self.assertEqual(self.send(values).data,first.data)
        self.assertEqual(EndorsementInvitation.objects.count(),1)
        self.assertEqual(len(mail.outbox),1);self.assertFalse(Endorsement.objects.exists())
        snapshot=self.api.get(self.url()).data
        self.assertFalse(snapshot['can_add'])
        self.assertEqual(snapshot['invitations'][0]['status'],'Awaiting Instructor Signature')
        path=re.search(r'http[^\s]+/training/sign/[^\s]+/',mail.outbox[0].body).group()
        response=Client().post('/'+path.split('/',3)[3],{'strokes':json.dumps([[[.1,.2],[.7,.5]]]),
            'stroke_aspect_ratio':3,'signed_at':timezone.now().isoformat(),'consent':'on'})
        self.assertEqual(response.status_code,302)
        signed=self.api.get(self.url()).data
        self.assertEqual(signed['lessons'][0]['status'],'Signed')
        self.assertEqual(signed['lessons'][0]['lesson_number'],1)
        self.assertEqual(signed['invitations'],[])
        self.assertFalse(Endorsement.objects.get().deliveries.exists())
        self.assertEqual(len(mail.outbox),1)

    def test_invalid_and_overlong_details_never_send_or_sign(self):
        values=self.fields()
        for patch in [{'detail_1':''},{'detail_1':'x'*2001},{'instructor_certificate':'1234567'}, {'instructor_email':'bad'}]:
            response=self.send({**values,**patch})
            self.assertEqual(response.status_code,400,response.data)
            self.assertFalse(response.data['valid'])
        self.assertFalse(EndorsementInvitation.objects.exists());self.assertEqual(len(mail.outbox),0)
        self.assertEqual(self.send({**values,'kind':'IPC'}).status_code,400)
        self.assertEqual(self.send({**values,'strokes':[[[1,1]]]}).status_code,400)

    def test_offline_generated_submission_retries_one_student_request_without_instructor_credentials(self):
        from uuid import uuid4
        values = self.fields()
        values['submission_id'] = str(uuid4())
        for name in ('instructor_name', 'instructor_certificate', 'issuer_role',
                     'instructor_date_type', 'instructor_end_date'):
            values.pop(name, None)
        preview = self.send(values, 'preview')
        self.assertTrue(preview.data['valid'], preview.data['errors'])
        self.assertEqual(len(mail.outbox), 0)
        response = self.send(values)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.send(values).data, response.data)
        self.assertEqual(EndorsementInvitation.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertFalse(Endorsement.objects.exists())

    def test_offline_lesson_still_requires_current_server_validation(self):
        from uuid import uuid4
        values = self.fields()
        values.update(submission_id=str(uuid4()), detail_1='x' * 2001)
        response = self.send(values)
        self.assertEqual(response.status_code, 400)
        self.assertIn('detail_1', response.data['errors'])
        self.assertFalse(EndorsementInvitation.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_signed_replacement_preserves_original_until_new_signature(self):
        original=self.lesson();before=original.encrypted_data,original.fingerprint
        EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
        context={'replace_id':original.pk};values=self.fields(context)
        values['detail_1']='Corrected lesson details'
        response=self.send(values,context=context)
        self.assertEqual(response.status_code,200,response.data)
        original.refresh_from_db();self.assertEqual((original.encrypted_data,original.fingerprint),before)
        self.flight.refresh_from_db();self.assertTrue(self.flight.has_signed_lesson)
        self.assertFalse(hasattr(original,'invalidation'))
        self.assertEqual(Endorsement.objects.count(),1)
        path=re.search(r'http[^\s]+/training/sign/[^\s]+/',mail.outbox[-1].body).group()
        self.assertEqual(Client().post('/'+path.split('/',3)[3],{'strokes':json.dumps([[[.1,.2],[.7,.5]]]),
            'stroke_aspect_ratio':3,'signed_at':timezone.now().isoformat(),'consent':'on'}).status_code,302)
        records=self.api.get(self.url()).data['lessons']
        self.assertEqual([row['is_current'] for row in records],[True,False])
        self.assertEqual([row['status'] for row in records],['Signed','Previous Version'])
        grouped=self.api.get(self.url()).data['lesson_groups']
        self.assertEqual(len(grouped),1)
        self.assertEqual(grouped[0]['id'],records[0]['id'])
        self.assertEqual([row['id'] for row in grouped[0]['previous_lessons']],[original.pk])
        listed=self.api.get('/api/mobile/lessons/').data['lessons']
        self.assertEqual([row['id'] for row in listed],[records[0]['id']])
        self.assertEqual([row['id'] for row in listed[0]['previous_lessons']],[original.pk])
        original.refresh_from_db();self.assertEqual((original.encrypted_data,original.fingerprint),before)

    def test_unsigned_correction_revokes_old_link_and_resolves_request(self):
        values=self.fields();self.assertEqual(self.send(values).status_code,200)
        old=EndorsementInvitation.objects.get()
        changes=request_correction(None,old,'Please correct the lesson text.')
        EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
        snapshot=self.api.get(self.url()).data
        self.assertEqual(snapshot['invitations'][0]['status'],'Correction Requested')
        context={'edit_invitation_id':old.pk};edited=self.fields(context);edited['detail_1']='Corrected text'
        self.assertNotEqual(edited['submission_id'],str(old.submission_id))
        response=self.send(edited,context=context);self.assertEqual(response.status_code,200,response.data)
        changes.refresh_from_db();self.assertIsNotNone(changes.resolved_at)
        old.refresh_from_db();self.assertIsNotNone(old.revoked_at)
        self.assertEqual(EndorsementInvitation.objects.count(),2)
        self.assertEqual(self.send(edited,context=context).data,response.data)
        self.assertEqual(EndorsementInvitation.objects.count(),2)

    def test_owner_only_no_cache_and_server_controlled_correlation(self):
        values=self.fields();values.update(aircraft_model='WRONG',completed_date='2099-01-01')
        preview=self.send(values,'preview')
        self.assertTrue(preview.data['valid'],preview.data['errors'])
        self.assertNotIn('WRONG',preview.data['preview_body'])
        self.assertIn('no-store',self.api.get(self.url())['Cache-Control'])
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(self.url()).status_code,404)
        self.assertEqual(self.api.get(self.url(True)).status_code,404)
        self.assertEqual(self.send(values).status_code,404)
        self.api.force_authenticate(None)
        self.assertIn(self.api.get(self.url()).status_code,(401,403))

    def test_expired_invitation_can_be_resent_without_creating_a_signed_record(self):
        values=self.fields();self.send(values)
        invitation=EndorsementInvitation.objects.get()
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(
            expires_at=timezone.now()-timedelta(hours=1),last_sent_at=timezone.now()-timedelta(minutes=2))
        self.assertEqual(self.api.get(self.url()).data['invitations'][0]['status'],'Expired')
        response=self.api.post(f'/api/mobile/endorsements/invitations/{invitation.pk}/resend/',{},format='json')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(self.api.get(self.url()).data['invitations'][0]['status'],'Awaiting Instructor Signature')
        self.assertFalse(Endorsement.objects.exists())
        self.assertEqual(len(mail.outbox),2)

    def test_pending_replacement_edit_retains_original_and_requires_fresh_signature(self):
        from endorsement.encryption import decrypt_payload
        original=self.lesson();before=original.encrypted_data,original.fingerprint
        EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
        context={'replace_id':original.pk};values=self.fields(context)
        values['detail_1']='Replacement draft'
        sent=self.send(values,context=context)
        self.assertEqual(sent.status_code,200,sent.data)
        old=EndorsementInvitation.objects.get(pk=sent.data['invitation_id'])
        EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
        edit={'edit_invitation_id':old.pk};changed=self.fields(edit)
        changed['detail_1']='Corrected replacement draft'
        edited=self.send(changed,context=edit)
        self.assertEqual(edited.status_code,200,edited.data)
        self.assertEqual(self.send(changed,context=edit).data,edited.data)
        old.refresh_from_db();self.assertTrue(old.revoked_at)
        new=EndorsementInvitation.objects.get(pk=edited.data['invitation_id'])
        draft=decrypt_payload(new.encrypted_data,self.user.pk)['invitation']
        self.assertEqual(draft['supersedes'],original.pk)
        original.refresh_from_db();self.flight.refresh_from_db()
        self.assertEqual((original.encrypted_data,original.fingerprint),before)
        self.assertTrue(self.flight.has_signed_lesson)
        self.assertFalse(hasattr(original,'invalidation'))
        self.assertEqual(Endorsement.objects.count(),1)
        path=re.search(r'http[^\s]+/training/sign/[^\s]+/',mail.outbox[-1].body).group()
        signed=Client().post('/'+path.split('/',3)[3],{'strokes':json.dumps([[[.1,.2],[.7,.5]]]),
            'stroke_aspect_ratio':3,'signed_at':timezone.now().isoformat(),'consent':'on'})
        self.assertEqual(signed.status_code,302)
        replacement=Endorsement.objects.get(supersedes=original)
        self.assertIn('Corrected replacement draft',replacement.signed_data['body'])
        self.assertEqual(self.api.get(self.url()).data['lesson_groups'][0]['previous_lessons'][0]['id'],original.pk)

    def test_lesson_request_checks_dual_before_snapshot_and_retry_does_not_change_it(self):
        self.flight.dual = False
        self.flight.second_in_command = True
        self.flight.pilot_in_command = False
        self.flight.save(update_fields=['dual', 'second_in_command', 'pilot_in_command'])
        values = self.fields()
        first = self.send(values)
        self.assertEqual(first.status_code, 200, first.data)
        self.flight.refresh_from_db()
        self.assertTrue(self.flight.dual)
        self.assertFalse(self.flight.second_in_command)
        from endorsement.encryption import decrypt_payload
        invitation = EndorsementInvitation.objects.get()
        snapshot = decrypt_payload(invitation.encrypted_data, self.user.pk)['invitation']['_flight_snapshot']
        self.assertEqual(snapshot['dual'], 'True')
        self.assertEqual(self.send(values).data, first.data)
        self.assertEqual(EndorsementInvitation.objects.count(), 1)

    def test_failed_lesson_outbox_rolls_back_dual_conversion(self):
        from unittest.mock import patch
        self.flight.dual = False
        self.flight.save(update_fields=['dual'])
        values = self.fields()
        with patch('endorsement.invitations.schedule_invitation_email', side_effect=OSError('TEST ONLY offline')):
            response = self.send(values)
        self.assertEqual(response.status_code, 503)
        self.flight.refresh_from_db()
        self.assertFalse(self.flight.dual)
        self.assertFalse(EndorsementInvitation.objects.exists())

    def test_lesson_transport_outage_keeps_dual_and_one_retryable_request(self):
        from unittest.mock import patch
        self.flight.dual = False
        self.flight.save(update_fields=['dual'])
        values = self.fields()
        with patch('endorsement.invitations.send_mail', side_effect=OSError('TEST ONLY offline')):
            response = self.send(values)
        self.assertEqual(response.status_code, 200, response.data)
        self.flight.refresh_from_db()
        self.assertTrue(self.flight.dual)
        invitation = EndorsementInvitation.objects.get()
        delivery = invitation.email_deliveries.get()
        self.assertTrue(delivery.failed)
        self.assertIsNone(delivery.sent_at)
        self.assertEqual(self.send(values).data, response.data)
        self.assertEqual(EndorsementInvitation.objects.count(), 1)
        self.assertEqual(invitation.email_deliveries.count(), 1)

    def issuing_fields(self):
        profile=self.user.profile
        profile.cfi_features_enabled=True
        profile.instructor_certificate_number='7654321CFI'
        profile.instructor_end_date=self.day+timedelta(days=400)
        profile.save()
        values=self.fields({'issuing_instructor':True})
        values['instructor_email']=self.user.email
        return values

    def test_instructor_flight_lesson_can_sign_on_device_and_returns_to_lessons_given(self):
        from django.urls import reverse
        values=self.issuing_fields()
        response=self.api.post(self.url(True),{'action':'invite','context':{'issuing_instructor':True},
            'signing_method':'account','fields':values},format='json')
        self.assertEqual(response.status_code,200,response.data)
        row=EndorsementInvitation.objects.get(pk=response.data['invitation_id'])
        self.assertTrue(row.account_signing)
        self.assertEqual(len(mail.outbox),0)
        pending=self.api.get(self.url()).data['invitations'][0]
        self.assertTrue(pending['issuing'])
        self.assertEqual(pending['signing_method'],'account')
        self.assertTrue(pending['can_sign_here'])
        self.assertFalse(pending['can_resend'])
        path=f'/api/mobile/instructor/invitations/{row.pk}/sign/'
        self.assertEqual(self.api.get(path).data['kind'],'LES')
        signature={'strokes':[[[.1,.2],[.7,.5]]],'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'consent':True}
        signed=self.api.post(path,signature,format='json')
        self.assertEqual(signed.status_code,200,signed.data)
        self.assertTrue(signed.data['signed'])
        repeated=self.api.post(path,signature,format='json')
        self.assertEqual(repeated.data['endorsement']['id'],signed.data['endorsement']['id'])
        self.assertEqual(len(self.api.get('/api/mobile/instructor/',{'section':'lessons'}).data['lessons']),1)
        self.assertEqual(self.api.get('/api/mobile/lessons/').data['lessons'],[])
        self.client.force_login(self.user)
        receipt=self.client.get(reverse('endorsement_sign_here',args=[row.pk]),HTTP_ACCEPT='application/json')
        self.assertEqual(receipt.json()['redirect_url'],reverse('instructor_records')+'?instructor_section=lessons')

    def test_edit_device_signing_lesson_keeps_instructor_context_and_signing_method(self):
        values=self.issuing_fields()
        original=self.api.post(self.url(True),{'action':'invite','context':{'issuing_instructor':True},
            'signing_method':'account','fields':values},format='json')
        self.assertEqual(original.status_code,200,original.data)
        EndorsementInvitation.objects.filter(pk=original.data['invitation_id']).update(created_at=timezone.now()-timedelta(minutes=2))
        context={'edit_invitation_id':original.data['invitation_id']}
        schema=self.api.get(self.url(True),context).data
        self.assertTrue(schema['issuing_instructor'])
        edited={field['name']:field['value'] for field in schema['fields']}
        edited.update(submission_id=schema['submission_id'],detail_1='Corrected TEST ONLY lesson details')
        context['issuing_instructor']=True
        response=self.api.post(self.url(True),{'action':'invite','context':context,
            'signing_method':'account','fields':edited},format='json')
        self.assertEqual(response.status_code,200,response.data)
        new=EndorsementInvitation.objects.get(pk=response.data['invitation_id'])
        self.assertTrue(new.account_signing)
        self.assertTrue(new.issuing_instructor)
        old=EndorsementInvitation.objects.get(pk=original.data['invitation_id'])
        self.assertIsNotNone(old.revoked_at)
        self.assertEqual(len(mail.outbox),0)

    def test_instructor_flight_lesson_email_appears_under_lessons_given_pending(self):
        values=self.issuing_fields()
        response=self.api.post(self.url(True),{'action':'invite','context':{'issuing_instructor':True},
            'signing_method':'email','fields':values},format='json')
        self.assertEqual(response.status_code,200,response.data)
        row=EndorsementInvitation.objects.get(pk=response.data['invitation_id'])
        self.assertFalse(row.account_signing)
        self.assertEqual(len(mail.outbox),1)
        pending=self.api.get('/api/mobile/instructor/',{'section':'lessons'}).data['invitations']
        self.assertEqual([r['id'] for r in pending],[row.pk])
        self.assertEqual(self.api.get('/api/mobile/lessons/').data['invitations'],[])

    def test_student_lesson_cannot_use_instructor_account_signing(self):
        values=self.fields()
        result=self.api.post(self.url(True),{'action':'invite','context':{},'signing_method':'account','fields':values},format='json')
        self.assertEqual(result.status_code,400)
        self.assertFalse(EndorsementInvitation.objects.exists())
