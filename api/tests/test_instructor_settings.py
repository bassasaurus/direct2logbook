from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase


@override_settings(SECURE_SSL_REDIRECT=False)
class InstructorSettingsTests(APITestCase):
    url = '/api/mobile/instructor-settings/'

    def setUp(self):
        self.user = get_user_model().objects.create_user('instructor-settings')
        self.other = get_user_model().objects.create_user('other-instructor-settings')

    def test_authentication_and_account_ownership(self):
        self.assertIn(self.client.get(self.url).status_code, (401, 403))
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(self.url).data, {'cfi_features_enabled':False,
            'instructor_kind':'flight_instructor','instructor_certificate_number':'', 'instructor_date_type':'RE', 'instructor_end_date':None})
        response = self.client.patch(self.url, {'cfi_features_enabled':True,
            'instructor_kind':'flight_instructor','instructor_certificate_number':'1234567CFI'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(self.client.get(self.url).data['cfi_features_enabled'])
        self.other.profile.refresh_from_db()
        self.assertFalse(self.other.profile.cfi_features_enabled)
        self.assertEqual(self.other.profile.instructor_certificate_number, '')

    def test_partial_updates_validate_atomically_and_never_append_cfi(self):
        self.client.force_authenticate(self.user)
        for payload in ({'cfi_features_enabled':True},
                        {'cfi_features_enabled':True,'instructor_certificate_number':'1234567'},
                        {'instructor_certificate_number':'1234567890CFI'},
                        {'instructor_kind':'not-an-instructor'},
                        {'user':self.other.pk}, {'free_access':True},
                        {'cfi_features_enabled':'false'}, {'instructor_certificate_number':1234567}, []):
            response = self.client.patch(self.url, payload, format='json')
            self.assertEqual(response.status_code, 400, response.data)
            self.user.profile.refresh_from_db()
            self.assertFalse(self.user.profile.cfi_features_enabled)
            self.assertEqual(self.user.profile.instructor_certificate_number,'')
        error = self.client.patch(self.url, {'instructor_certificate_number':'1234567'}, format='json')
        self.assertEqual(str(error.data['instructor_certificate_number'][0]), 'Append CFI to Certificate Number')

    def test_ground_instructor_preferences_are_shared_with_web(self):
        self.client.force_authenticate(self.user)
        payload = {'cfi_features_enabled':True,'instructor_kind':'ground_instructor','instructor_certificate_number':'1234567'}
        self.assertEqual(self.client.patch(self.url,payload,format='json').status_code, 200)
        self.client.force_login(get_user_model().objects.get(pk=self.user.pk))
        page = self.client.get('/accounts/settings/')
        self.assertEqual(page.context['cfi_features_form']['instructor_certificate_number'].value(),'1234567')
        self.assertEqual(self.client.patch(self.url,{'cfi_features_enabled':False},format='json').status_code, 200)
        data = self.client.get(self.url).data
        self.assertFalse(data['cfi_features_enabled'])
        self.assertEqual(data['instructor_certificate_number'],'1234567')

    def test_instructor_month_and_date_type_are_shared_and_end_at_month_end(self):
        from datetime import date
        self.client.force_authenticate(self.user)
        response = self.client.patch(self.url, {'instructor_date_type':'Exp.', 'instructor_end_date':'2028-02'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['instructor_end_date'], date(2028,2,29))
        self.assertEqual(response.data['instructor_date_type'],'Exp.')
        self.assertEqual(self.client.patch(self.url, {'instructor_date_type':'other'}, format='json').status_code,400)
        self.assertEqual(self.client.patch(self.url, {'instructor_end_date':'2028-13'}, format='json').status_code,400)
