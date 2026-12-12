import json
import re
from django.core import mail
from django.test import Client
from django.utils import timezone
from endorsement.test_async_custody import SigningFixtures
from endorsement import test_catalog
from endorsement.catalog import CATALOG
from endorsement.catalog_api import catalog_response
from endorsement.models import Endorsement, EndorsementInvitation


class MobileEndorsementFormTests(SigningFixtures):
    data = test_catalog.CatalogTests.data
    url = '/api/mobile/endorsements/form/'

    def values(self,kind):
        response = self.api.get(self.url,{'kind':kind})
        self.assertEqual(response.status_code,200,response.data)
        schema = response.data
        fixture = self.data(kind)
        return schema, {'submission_id':schema['submission_id'],**{
            field['name']:fixture.get(field['name'],field['value']) for field in schema['fields']}}

    def post(self,kind,values,action='preview'):
        return self.api.post(self.url,{'kind':kind,'fields':values,'action':action},format='json')

    def test_every_available_training_form_has_valid_server_preview(self):
        for entry in catalog_response(self.user)['catalog']:
            with self.subTest(kind=entry['kind']):
                schema,values = self.values(entry['kind'])
                response = self.post(entry['kind'],values)
                self.assertEqual(response.status_code,200,response.data)
                self.assertTrue(response.data['valid'],response.data['errors'])
                self.assertIn('Pat Pilot',response.data['preview_body'])
                self.assertFalse(any(field['name'] in ('strokes','consent','flight_index','issuing_instructor') for field in schema['fields']))
        self.assertEqual(len(mail.outbox),0)
        self.assertFalse(EndorsementInvitation.objects.exists())

    def test_invitation_is_idempotent_and_only_instructor_link_can_sign(self):
        _,values = self.values('BFR')
        response = self.post('BFR',values,'invite')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(self.post('BFR',values,'invite').data,response.data)
        self.assertEqual(len(mail.outbox),1)
        self.assertEqual(EndorsementInvitation.objects.count(),1)
        self.assertFalse(Endorsement.objects.exists())
        path = re.search(r'http[^\s]+/training/sign/[^\s]+/',mail.outbox[0].body).group()
        result = Client().post('/'+path.split('/',3)[3],{'strokes':json.dumps([[[.1,.2],[.7,.5]]]),
            'stroke_aspect_ratio':3,'signed_at':timezone.now().isoformat(),'consent':'on'})
        self.assertEqual(result.status_code,302)
        item = Endorsement.objects.get()
        self.assertEqual(item.kind,'BFR')
        self.assertIsNone(item.flight_id)
        self.assertEqual(item.deliveries.count(),2)

    def test_invalid_requests_cannot_send_and_hidden_forms_stay_unavailable(self):
        _,values = self.values('IPC')
        invalid = self.post('IPC',{**values,'category':'invalid'},'invite')
        self.assertEqual(invalid.status_code,400)
        self.assertIn('category',invalid.data['errors'])
        self.assertEqual(self.post('IPC',{**values,'strokes':[]},'invite').status_code,400)
        self.assertEqual(self.post('IPC',{**values,'pilot_name':['invalid']},'invite').status_code,400)
        self.assertEqual(self.post(['IPC'],values,'invite').status_code,400)
        for kind in ['LES','unknown',*[key for key,row in CATALOG.items() if row.get('hidden_from_new')]]:
            self.assertEqual(self.api.get(self.url,{'kind':kind}).status_code,400)
        self.assertFalse(EndorsementInvitation.objects.exists())
        self.api.force_authenticate(None)
        self.assertIn(self.api.get(self.url,{'kind':'BFR'}).status_code,(401,403))

    def test_field_visibility_and_prefills_follow_selected_qualification(self):
        schema,values = self.values('A36')
        fields = {field['name']:field for field in schema['fields']}
        self.assertTrue(fields['detail_1']['hidden'])
        self.assertTrue(fields['aircraft_model']['hidden'])
        self.assertTrue(fields['completed_date']['max_today'])
        self.assertEqual(fields['instructor_date_type']['value'],'RE')
        names = [field['name'] for field in schema['fields']]
        self.assertLess(names.index('issuer_role'),names.index('instructor_date_type'))
        self.assertEqual(fields['pilot_name']['section'],'pilot')
        self.assertEqual(fields['issuer_role']['section'],'instructor')
        self.assertEqual(fields['completed_date']['section'],'training')
        self.assertIn('no-store',self.api.get(self.url,{'kind':'A36'})['Cache-Control'])
        ground = self.post('A36',{**values,'issuer_role':'ground_instructor','instructor_certificate':'7654321'})
        self.assertTrue(ground.data['valid'],ground.data['errors'])
        dates = {field['name']:field for field in ground.data['fields']}
        self.assertTrue(dates['instructor_end_date']['hidden'])
        solo,_ = self.values('A06')
        names = [field['name'] for field in solo['fields']]
        self.assertLess(names.index('aircraft_model'),names.index('authorization_days'))
        self.assertLess(names.index('authorization_days'),names.index('pilot_name'))

    def test_mobile_correction_edit_resend_and_sign(self):
        from endorsement.correction_requests import request_correction
        from endorsement.encryption import decrypt_payload
        from uuid import uuid4
        _,values = self.values('BFR')
        first = self.post('BFR',values,'invite')
        old = EndorsementInvitation.objects.get(pk=first.data['invitation_id'])
        old_data = old.encrypted_data
        from datetime import timedelta
        EndorsementInvitation.objects.filter(pk=old.pk).update(created_at=timezone.now()-timedelta(minutes=2))
        with self.captureOnCommitCallbacks(execute=True):
            correction = request_correction(None,old,'Correct the student name.')
        row = self.api.get('/api/mobile/endorsements/').data['invitations'][0]
        self.assertEqual(row['status'],'Correction Requested')
        self.assertEqual(row['correction_reason'],'Correct the student name.')
        self.assertTrue(row['can_edit']);self.assertFalse(row['can_resend'])
        response = self.api.get(self.url,{'kind':'BFR','edit_invitation_id':old.pk})
        self.assertEqual(response.status_code,200,response.data)
        fields = {field['name']:field['value'] for field in response.data['fields']}
        fields.update(submission_id=response.data['submission_id'],pilot_name='Corrected Student')
        body = {'kind':'BFR','edit_invitation_id':old.pk,'action':'preview','fields':fields}
        preview = self.api.post(self.url,body,format='json')
        self.assertTrue(preview.data['valid'],preview.data)
        self.assertIn('Corrected Student',preview.data['preview_body'])
        body['action']='invite'
        sent = self.api.post(self.url,body,format='json')
        self.assertEqual(sent.status_code,200,sent.data)
        self.assertEqual(self.api.post(self.url,body,format='json').data,sent.data)
        self.assertEqual(EndorsementInvitation.objects.count(),2)
        old.refresh_from_db();correction.refresh_from_db()
        self.assertTrue(old.revoked_at);self.assertTrue(correction.resolved_at)
        self.assertEqual(old.encrypted_data,old_data)
        from endorsement.test_delivery_support import resend_invitation
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError): resend_invitation(self.user,old,lambda path:'http://testserver'+path)
        rows = self.api.get('/api/mobile/endorsements/').data['invitations']
        self.assertEqual([row['id'] for row in rows],[sent.data['invitation_id']])
        self.assertEqual(rows[0]['status'],'Awaiting Instructor Signature')
        self.assertEqual(self.api.get(self.url,{'kind':'BFR','edit_invitation_id':old.pk}).status_code,400)
        message = mail.outbox[-1].body
        path = re.search(r'http[^\s]+/training/sign/[^\s]+/',message).group()
        result = Client().post('/'+path.split('/',3)[3],{'strokes':json.dumps([[[.1,.2],[.7,.5]]]),
            'stroke_aspect_ratio':3,'signed_at':timezone.now().isoformat(),'consent':'on'})
        self.assertEqual(result.status_code,302)
        signed = Endorsement.objects.get()
        self.assertIn('Corrected Student',signed.signed_data['body'])
        new_id=sent.data['invitation_id']
        self.assertEqual(self.api.get(self.url,{'kind':'BFR','edit_invitation_id':new_id}).status_code,400)

    def test_edit_context_is_owned_and_cannot_change_kind_or_issuing_identity(self):
        _,values=self.values('BFR')
        result=self.post('BFR',values,'invite');pk=result.data['invitation_id']
        self.assertEqual(self.api.get(self.url,{'kind':'IPC','edit_invitation_id':pk}).status_code,400)
        self.assertEqual(self.api.get(self.url,{'kind':'BFR','edit_invitation_id':'bad'}).status_code,400)
        bad=self.api.post(self.url,{'kind':'BFR','edit_invitation_id':pk,'action':'preview','fields':{'submission_id':'bad'}},format='json')
        self.assertEqual(bad.status_code,400)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(self.url,{'kind':'BFR','edit_invitation_id':pk}).status_code,404)
