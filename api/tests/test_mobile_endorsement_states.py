"""Django remains authoritative for native status flags and shareable PDF copies."""
import json
import re
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch
import pdfplumber
from django.core import mail
from django.test import Client
from django.utils import timezone
from endorsement.test_async_custody import SigningFixtures
from endorsement.test_catalog import CatalogTests
from endorsement.models import Endorsement
from endorsement.custody import invalidate_signed_record
from endorsement.solo_rescission import send_confirmation, confirm_rescission


class MobileEndorsementStateTests(SigningFixtures):
    data = CatalogTests.data

    def setUp(self):
        super().setUp()
        self.user.first_name='Indy';self.user.last_name='Instructor';self.user.save()
        profile=self.user.profile
        profile.cfi_features_enabled=True
        profile.instructor_certificate_number='7654321CFI'
        profile.instructor_end_date=timezone.localdate()+timedelta(days=365)
        profile.save()

    def signed_solo(self, issuing):
        url='/api/mobile/endorsements/form/'
        schema=self.api.get(url,{'kind':'A06','issuing_instructor':int(issuing)}).data
        fixture=self.data('A06',authorization_days=30,weather_limitations='TEST ONLY: visibility 5 SM')
        values={field['name']:fixture.get(field['name'],field['value']) for field in schema['fields']}
        values['submission_id']=schema['submission_id']
        if issuing: values['instructor_email']=self.user.email
        with patch('endorsement.invitations.invitation_limits_disabled',return_value=True):
            response=self.api.post(url,{'kind':'A06','issuing_instructor':issuing,'action':'invite','fields':values},format='json')
        self.assertEqual(response.status_code,200,response.data)
        path=re.search(r'http[^\s]+/training/sign/[^\s]+/',mail.outbox[-1].body).group().removeprefix('http://testserver')
        response=Client().post(path,{'strokes':json.dumps([[[.1,.2],[.7,.5]]]),'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'signing_timezone':'America/Chicago','consent':'on'})
        self.assertEqual(response.status_code,302)
        return Endorsement.objects.latest('pk')

    def row(self,item,issuing):
        url='/api/mobile/instructor/' if issuing else '/api/mobile/endorsements/'
        response=self.api.get(url)
        self.assertEqual(response.status_code,200,response.data)
        return next(row for row in response.data['endorsements'] if row['id']==item.pk)

    def pdf(self,item):
        return self.api.get(f'/api/mobile/endorsements/{item.pk}/pdf/',HTTP_ACCEPT='application/pdf, application/json')

    def test_expiry_uses_signing_zone_and_blocks_pdf_even_after_a_previous_success(self):
        for issuing in (False,True):
            with self.subTest(issuing=issuing):
                item=self.signed_solo(issuing);original=item.encrypted_data,item.fingerprint
                expires=item.lifecycle.expires_on
                # America/Chicago local date controls the transition, not the phone clock.
                with patch('endorsement.expiry.timezone.localdate',return_value=expires):
                    self.assertEqual(self.row(item,issuing)['status'],'signed')
                    self.assertEqual(self.pdf(item).status_code,200)
                with patch('endorsement.expiry.timezone.localdate',return_value=expires+timedelta(days=1)):
                    row=self.row(item,issuing)
                    self.assertEqual((row['status'],row['status_label']),('expired','Expired'))
                    self.assertFalse(row['can_open']);self.assertFalse(row['can_download_pdf'])
                    response=self.pdf(item)
                    self.assertEqual(response.status_code,403);self.assertIn('expired',response.data['detail'])
                    self.assertIn('no-store',response['Cache-Control'])
                item.refresh_from_db();self.assertEqual((item.encrypted_data,item.fingerprint),original)

    def test_invalid_and_rescinded_copies_keep_watermarks_and_immutable_signatures(self):
        for issuing in (False,True):
            for state,watermark,suffix in [('invalidated','INVALID','Invalidated.pdf'),('rescinded','VOID','VOID.pdf')]:
                with self.subTest(issuing=issuing,state=state):
                    item=self.signed_solo(issuing);original=item.encrypted_data,item.fingerprint
                    self.assertEqual(self.pdf(item).status_code,200)
                    if state=='invalidated':invalidate_signed_record(self.user,item,'TEST ONLY: correct aircraft')
                    else:confirm_rescission(send_confirmation(item,'TEST ONLY: withdraw solo authorization'))
                    item.refresh_from_db()
                    row=self.row(item,issuing)
                    self.assertEqual(row['status'],state)
                    self.assertEqual(row['status_label'],'Invalid' if state=='invalidated' else 'Rescinded')
                    self.assertTrue(row['can_open']);self.assertTrue(row['can_download_pdf'])
                    response=self.pdf(item)
                    self.assertEqual(response.status_code,200)
                    self.assertIn(suffix,response['Content-Disposition'])
                    with pdfplumber.open(BytesIO(response.content)) as pdf:
                        self.assertIn(watermark,pdf.pages[0].extract_text())
                    self.assertEqual((item.encrypted_data,item.fingerprint),original)
                    self.api.force_authenticate(self.other)
                    self.assertEqual(self.pdf(item).status_code,404)
                    self.api.force_authenticate(self.user)
