from io import BytesIO
from unittest.mock import patch
import pdfplumber
from endorsement.test_async_custody import SigningFixtures
from endorsement.custody import invalidate_signed_record
from endorsement.endorsement_pdf import endorsement_pdf_filename


class MobileEndorsementPDFTests(SigningFixtures):
    def test_owned_pdf_uses_server_filename_and_private_response(self):
        item,_=self.sign('BFR')
        response=self.api.get(f'/api/mobile/endorsements/{item.pk}/pdf/', HTTP_ACCEPT='application/pdf, application/json')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response['Content-Type'],'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF-'))
        self.assertIn(endorsement_pdf_filename(item),response['Content-Disposition'])
        self.assertIn('no-store',response['Cache-Control'])
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(f'/api/mobile/endorsements/{item.pk}/pdf/').status_code,404)
        self.api.force_authenticate(None)
        self.assertIn(self.api.get(f'/api/mobile/endorsements/{item.pk}/pdf/').status_code,(401,403))

    def test_pdf_reflects_invalidation_without_changing_the_signed_record(self):
        item,_=self.sign('BFR');original=item.encrypted_data,item.fingerprint
        invalidate_signed_record(self.user,item,'Incorrect details')
        response=self.api.get(f'/api/mobile/endorsements/{item.pk}/pdf/', HTTP_ACCEPT='application/pdf, application/json')
        self.assertEqual(response.status_code,200)
        self.assertIn('Invalidated.pdf',response['Content-Disposition'])
        with pdfplumber.open(BytesIO(response.content)) as pdf:
            self.assertIn('INVALID',pdf.pages[0].extract_text())
        item.refresh_from_db();self.assertEqual((item.encrypted_data,item.fingerprint),original)

    def test_expiration_is_checked_again_at_download_time(self):
        item,_=self.sign('BFR')
        self.assertTrue(self.api.get('/api/mobile/endorsements/').data['endorsements'][0]['can_download_pdf'])
        with patch('endorsement.solo_rescission.status',return_value='expired'):
            row=self.api.get('/api/mobile/endorsements/').data['endorsements'][0]
            self.assertFalse(row['can_download_pdf'])
            response=self.api.get(f'/api/mobile/endorsements/{item.pk}/pdf/', HTTP_ACCEPT='application/pdf, application/json')
            self.assertEqual(response.status_code,403)
            self.assertIn('expired',response.data['detail'])
