"""Every catalog form must survive the real preview/invite/public-sign/save/PDF path.

All accounts, signatures, email, queues, and records here are disposable test data.
A render-only form test cannot catch invitation serialization or signing failures.
"""
import json
import re
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.core import mail
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from . import test_catalog as fixtures
from .catalog import CATALOG, field_specs, presentation
from .endorsements import EndorsementForm
from .models import Endorsement, EndorsementInvitation


@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   ENDORSEMENT_PUBLIC_BASE_URL='', SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()],
                   SIGNATURE_ENCRYPTION_KEY_FILE='')
class CatalogSaveTests(TestCase):
    setUp=fixtures.CatalogTests.setUp
    payload=fixtures.CatalogTests.payload
    data=fixtures.CatalogTests.data
    form=fixtures.CatalogTests.form

    def _save(self,kind, historical=False):
        data=self.data(kind)
        flight=self.flight if kind=='LES' else None
        form=EndorsementForm(data,user=self.user,flight=flight,details_only=True,origin=None if historical else 'ground' if kind=='GND' else 'flight' if flight else 'training')
        self.assertTrue(form.is_valid(),form.errors)
        expected=form.cleaned_data['expected_body']
        self.client.force_login(self.user)
        if historical:
            # Recreate an invitation issued before the form was archived.
            from .test_delivery_support import send_invitation
            send_invitation(self.user,form,lambda path:'http://testserver'+path)
            invitation=EndorsementInvitation.objects.get(user=self.user)
        else:
            page=self.client.get((reverse('endorsement_create',args=[flight.pk]) if flight else reverse('endorsement_new'))+'?kind='+kind)
            self.assertEqual(page.status_code,200)
            # Fields may move under JavaScript, but must actually exist in the form.
            for field in field_specs(kind):
                self.assertContains(page,'name="'+field['name']+'"')
            if kind != 'GND':
                mobile_catalog=self.api.get('/api/mobile/endorsements/catalog/'+(f'?flight_id={flight.pk}' if flight else '')).data
                row=next(row for row in mobile_catalog['catalog'] if row['kind']==kind)
                self.assertEqual(row['fields'],field_specs(kind))
                self.assertEqual(row['date_label'],form.fields['completed_date'].label)
                self.assertEqual(row['pilot_certificate_label'],form.fields['pilot_certificate'].label)
                preview=self.api.post('/api/mobile/endorsements/catalog/',{**data,**({'origin_flight_id':flight.pk} if flight else {})},format='json')
                self.assertEqual(preview.status_code,200,preview.data)
                self.assertTrue(preview.data['valid'],preview.data)
                self.assertEqual(preview.data['body'],expected)
            response=self.client.post(reverse('endorsement_create',args=[flight.pk]) if flight else reverse('endorsement_new'),data)
            self.assertEqual(response.status_code,302,getattr(response,'context',None))
            invitation=EndorsementInvitation.objects.get(user=self.user)
            self.assertEqual(Endorsement.objects.count(),0)
            if kind == 'GND':
                retry=self.client.post(reverse('endorsement_new'),data)
                self.assertEqual(retry.status_code,302)
                self.assertEqual(EndorsementInvitation.objects.count(),1)
            else:
                # Retry from the mobile entry point must resolve to the same invitation.
                retry=self.api.post(f'/api/mobile/flights/{flight.pk}/endorsements/invite/' if flight else '/api/mobile/endorsements/invite/',data,format='json')
                self.assertEqual(retry.status_code,200,retry.data)
                self.assertEqual(retry.data['invitation_id'],invitation.pk)
                self.assertEqual(EndorsementInvitation.objects.count(),1)
        token=re.search(r'/training/sign/([A-Za-z0-9_-]+)/',mail.outbox[-1].body).group(1)
        path=reverse('endorsement_sign_invitation',args=[token])
        instructor=Client()
        review=instructor.get(path)
        self.assertEqual(review.status_code,200)
        if review.context.get('needs_instructor_details'):
            # Requested endorsements collect credentials from the recipient,
            # then freeze the completed wording for a separate signature review.
            credentials={field.name:data.get(field.name,'') for field in review.context['instructor_detail_fields']}
            completed=instructor.post(path,credentials)
            self.assertEqual(completed.status_code,302,completed.context)
            review=instructor.get(path)
            self.assertEqual(review.status_code,200)
            self.assertFalse(review.context.get('needs_instructor_details'))
        self.assertEqual(review.context['body'],expected)
        signature={'strokes':json.dumps([[[.1,.2],[.3,.4],[.7,.2]]]),'stroke_aspect_ratio':'3',
                   'signed_at':timezone.now().isoformat(),'consent':'on'}
        with self.captureOnCommitCallbacks(execute=True):
            signed=instructor.post(path,signature,HTTP_ACCEPT='application/json')
        self.assertEqual(signed.status_code,200,signed.content)
        self.assertTrue(signed.json()['signed'])
        item=Endorsement.objects.get(user=self.user)
        self.assertEqual(item.kind,kind)
        self.assertEqual(item.signed_data['body'],expected)
        self.assertEqual(item.signed_data['document'],form.document())
        self.assertNotIn('Pat Pilot',item.encrypted_data)
        self.assertEqual(item.deliveries.count(),0 if kind in ('LES', 'GND') else 2)
        if kind in ('LES', 'GND'):
            self.queue.assert_not_called()
        else:
            self.queue.assert_called_once_with(item.pk)
        frozen=(item.encrypted_data,item.fingerprint)
        replay=instructor.post(path,signature,HTTP_ACCEPT='application/json')
        self.assertEqual(replay.status_code,200)
        self.assertTrue(replay.json()['signed'])
        self.assertEqual(Endorsement.objects.count(),1)
        item.refresh_from_db()
        self.assertEqual((item.encrypted_data,item.fingerprint),frozen)
        pdf=self.client.get(reverse('endorsement_pdf',args=[item.pk]))
        self.assertEqual(pdf.status_code,200)
        self.assertTrue(pdf.content.startswith(b'%PDF'))
        self.assertEqual(self.client.get(reverse('endorsement_detail',args=[item.pk])).status_code,200)
        # Optional local artifacts are synthetic, prominently marked sample PDFs.
        import os
        if os.environ.get('ENDORSEMENT_AUDIT_ARTIFACT_DIR') and kind in ('A46','A63','A84','A87'):
            from pathlib import Path
            from .endorsement_pdf import endorsement_pdf
            item.is_sample=True
            folder=Path(os.environ['ENDORSEMENT_AUDIT_ARTIFACT_DIR']);folder.mkdir(parents=True,exist_ok=True)
            (folder/(kind+'.pdf')).write_bytes(endorsement_pdf(item))

    def _assert_historical_access(self,kind):
        self._save(kind,historical=True)
        item=Endorsement.objects.get()
        self.client.post(reverse('endorsement_correct',args=[item.pk]), {'reason':'Correct recorded details'})
        correction=self.client.get(reverse('endorsement_correct',args=[item.pk]))
        self.assertEqual(correction.status_code,200)
        self.assertIn(kind,[row['kind'] for row in correction.context['catalog']['catalog']])
        for name,value in item.signed_data['document'].get('details',{}).items():
            self.assertEqual(correction.context['form'].initial[name],value)
        mobile=self.api.get('/api/mobile/endorsements/')
        self.assertIn(kind,[row['kind'] for row in mobile.data['endorsements']])
        data=self.data(kind,supersedes=item.pk,correction_reason='Correct recorded details')
        preview=self.api.post('/api/mobile/endorsements/catalog/',data,format='json')
        self.assertTrue(preview.data['valid'],preview.data)
        data['supersedes']=item.pk+1000
        preview=self.api.post('/api/mobile/endorsements/catalog/',data,format='json')
        self.assertFalse(preview.data['valid'])
        self.assertIn('supersedes',preview.data['errors'])

    def _assert_unavailable_for_new(self,kind):
        from .catalog import catalog_groups, serialized_catalog
        self.assertNotIn(kind,[row['kind'] for group in catalog_groups('training') for row in group['entries']])
        self.assertNotIn(kind,[row['kind'] for row in serialized_catalog('training')])
        mobile=self.api.get('/api/mobile/endorsements/catalog/')
        self.assertNotIn(kind,[row['kind'] for row in mobile.data['catalog']])
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('endorsement_new')+'?kind='+kind).status_code,404)
        self.assertEqual(self.client.post(reverse('endorsement_new'),self.data(kind)).status_code,404)
        preview=self.api.post('/api/mobile/endorsements/catalog/',self.data(kind),format='json')
        self.assertFalse(preview.data['valid'])
        self.assertIn('kind',preview.data['errors'])
        invite=self.api.post('/api/mobile/endorsements/invite/',self.data(kind),format='json')
        self.assertEqual(invite.status_code,400)
        self.assertEqual(EndorsementInvitation.objects.count(),0)


# Separate test cases isolate email rate limits and make failures identify their form.
for _kind in CATALOG:
    if CATALOG[_kind].get('hidden_from_new'):
        continue
    def save_case(self,kind=_kind):
        self._save(kind)
    setattr(CatalogSaveTests,'test_save_'+_kind,save_case)


# Archived forms retain their definitions and original signing/history paths.
for _kind in ('A21','A56','A63','A67','A90','A87'):
    def historical_case(self,kind=_kind):
        self._assert_historical_access(kind)
    def unavailable_case(self,kind=_kind):
        self._assert_unavailable_for_new(kind)
    setattr(CatalogSaveTests,'test_historical_'+_kind,historical_case)
    setattr(CatalogSaveTests,'test_unavailable_for_new_'+_kind,unavailable_case)
