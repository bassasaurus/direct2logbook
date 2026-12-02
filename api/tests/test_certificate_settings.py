from django.contrib.auth import get_user_model
from django.db import connection
from django.test import override_settings
from rest_framework.test import APITestCase
from endorsement.endorsements import EndorsementForm


@override_settings(SECURE_SSL_REDIRECT=False)
class CertificateSettingsTests(APITestCase):
    url = '/api/mobile/certificate-settings/'
    instructor_url = '/api/mobile/instructor-settings/'
    modern = {'HTTP_X_INSTRUCTOR_SETTINGS_VERSION':'2'}

    def setUp(self):
        self.user = get_user_model().objects.create_user('certificate-owner')
        self.other = get_user_model().objects.create_user('certificate-other')

    def test_pilot_setting_is_owned_encrypted_and_prefills_existing_endorsement_forms(self):
        self.assertIn(self.client.get(self.url).status_code,(401,403))
        self.client.force_authenticate(self.user)
        response=self.client.patch(self.url,{'pilot_certificate_number':'  ab12345  '},format='json')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['pilot_certificate_number'],'AB12345')
        self.assertIn('no-store',response['Cache-Control'])
        with connection.cursor() as cursor:
            cursor.execute('SELECT pilot_certificate_number FROM profile_profile WHERE user_id=%s',[self.user.pk])
            self.assertTrue(cursor.fetchone()[0].startswith('enc:v1:'))
        self.other.profile.refresh_from_db();self.assertEqual(self.other.profile.pilot_certificate_number,'')
        user=get_user_model().objects.get(pk=self.user.pk)
        self.assertEqual(EndorsementForm(user=user,details_only=True)['pilot_certificate'].value(),'AB12345')
        instructor=EndorsementForm(user=user,details_only=True,initial={'issuing_instructor':True})
        self.assertEqual(instructor['pilot_certificate'].value(),'')
        self.client.force_authenticate(get_user_model().objects.get(pk=self.user.pk))
        self.assertEqual(self.client.get('/api/mobile/endorsements/catalog/').data['initial']['pilot_certificate'],'AB12345')
        self.assertEqual(self.client.patch(self.url,{'pilot_certificate_number':''},format='json').status_code,200)
        self.assertEqual(self.client.get(self.url).data['pilot_certificate_number'],'')

    def test_invalid_pilot_values_and_unrelated_fields_do_not_save(self):
        self.client.force_authenticate(self.user)
        for payload in [{},{'pilot_certificate_number':None},{'pilot_certificate_number':123},
                        {'pilot_certificate_number':'x'*41},{'pilot_certificate_number':'NEW','user':self.other.pk}]:
            self.assertEqual(self.client.patch(self.url,payload,format='json').status_code,400)
        self.user.profile.refresh_from_db();self.assertEqual(self.user.profile.pilot_certificate_number,'')

    def test_modern_instructor_enabling_requires_attestation_and_keeps_legacy_shape(self):
        self.client.force_authenticate(self.user)
        self.assertNotIn('attestation_required',self.client.get(self.instructor_url).data)
        data=self.client.get(self.instructor_url,**self.modern).data
        self.assertTrue(data['attestation_required'])
        self.assertIn('authorized to certify',data['attestation_text'])
        payload={'cfi_features_enabled':True,'instructor_certificate_number':'1234567cfi'}
        response=self.client.patch(self.instructor_url,payload,format='json',**self.modern)
        self.assertEqual(response.status_code,400);self.assertIn('instructor_attestation',response.data)
        self.user.profile.refresh_from_db();self.assertFalse(self.user.profile.cfi_features_enabled)
        response=self.client.patch(self.instructor_url,{**payload,'instructor_attestation':True},format='json',**self.modern)
        self.assertEqual(response.status_code,200,response.data)
        self.assertFalse(response.data['attestation_required'])
        self.assertEqual(response.data['instructor_certificate_number'],'1234567CFI')
        self.assertIn('no-store',response['Cache-Control'])
        self.assertEqual(self.client.patch(self.instructor_url,{'instructor_date_type':'Exp.'},format='json',**self.modern).status_code,200)
        self.other.profile.refresh_from_db();self.assertFalse(self.other.profile.cfi_features_enabled)

    def test_disabling_preserves_hidden_credentials_and_reenabling_requires_attestation(self):
        self.client.force_authenticate(self.user)
        self.client.patch(self.instructor_url,{'cfi_features_enabled':True,'instructor_certificate_number':'123CFI'},format='json')
        response=self.client.patch(self.instructor_url,{'cfi_features_enabled':False,'instructor_certificate_number':'invalid hidden draft'},format='json',**self.modern)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['instructor_certificate_number'],'123CFI')
        self.assertTrue(response.data['attestation_required'])
        self.assertEqual(self.client.patch(self.instructor_url,{'cfi_features_enabled':True},format='json',**self.modern).status_code,400)
        self.assertEqual(self.client.patch(self.instructor_url,{'instructor_attestation':'yes'},format='json',**self.modern).status_code,400)
