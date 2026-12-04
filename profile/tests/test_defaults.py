from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from flights.models import Aircraft


@override_settings(SECURE_SSL_REDIRECT=False)
class DefaultsSettingsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('defaults-settings')
        self.other = get_user_model().objects.create_user('other-defaults')
        self.aircraft = Aircraft.objects.create(user=self.user, aircraft_type='B737')
        self.foreign = Aircraft.objects.create(user=self.other, aircraft_type='A320')
        self.client.force_login(self.user)

    def data(self):
        return {'section':'defaults','operating_rule':'121','aircraft':self.aircraft.pk,
                'default_sic':'on','default_cross_country':'on'}

    def test_settings_has_defaults_card_and_owned_aircraft(self):
        response = self.client.get('/accounts/settings/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response,'<h5 id="defaults-heading">Defaults</h5>')
        self.assertContains(response,'B737')
        self.assertNotContains(response,'A320')

    def test_settings_updates_defaults_together(self):
        response = self.client.post('/accounts/settings/', self.data())
        self.assertRedirects(response,'/accounts/settings/',fetch_redirect_response=False)
        self.aircraft.refresh_from_db()
        self.user.profile.refresh_from_db()
        self.assertTrue(self.aircraft.is_default and self.aircraft.default_cross_country)
        self.assertEqual(self.aircraft.default_crew_role,'SIC')
        self.assertEqual(self.user.profile.default_operating_rule,'121')

    def test_invalid_choice_is_atomic_and_foreign_aircraft_cannot_be_default(self):
        for invalid in ({'aircraft':self.foreign.pk},{'operating_rule':'91/135'},{'default_pic':'on'}):
            response = self.client.post('/accounts/settings/', {**self.data(),**invalid})
            self.assertEqual(response.status_code,400)
            self.aircraft.refresh_from_db()
            self.user.profile.refresh_from_db()
            self.assertFalse(self.aircraft.is_default)
            self.assertEqual(self.user.profile.default_operating_rule,'')

    def test_selected_aircraft_receives_only_its_own_presets(self):
        second = Aircraft.objects.create(user=self.user, aircraft_type='C172', default_crew_role='PIC')
        self.client.post('/accounts/settings/', self.data())
        second.refresh_from_db()
        self.assertEqual(second.default_crew_role,'PIC')
        self.aircraft.refresh_from_db()
        self.assertEqual(self.aircraft.default_crew_role,'SIC')
        response = self.client.get('/accounts/settings/')
        self.assertContains(response,'id="aircraft-default-selections"')
        self.assertNotContains(response, 'Aircraft Presets')

    def test_mobile_preferences_are_owned_and_validated(self):
        client = APIClient()
        self.assertIn(client.get('/api/mobile/flight-defaults/').status_code, (401,403))
        client.force_authenticate(self.user)
        for value in ('Part 91','91/135',None):
            response = client.patch('/api/mobile/flight-defaults/',{'operating_rule':value},format='json')
            self.assertEqual(response.status_code,400)
        response = client.patch('/api/mobile/flight-defaults/',{'operating_rule':'135'},format='json')
        self.assertEqual(response.status_code,200)
        self.other.profile.refresh_from_db()
        self.assertEqual(self.other.profile.default_operating_rule,'')

    def test_settings_are_separate_from_profile_and_require_login(self):
        settings = self.client.get('/accounts/settings/')
        self.assertNotContains(settings, 'id="appearance-heading"')
        self.assertNotContains(settings, 'data-appearance-choice')
        self.assertContains(settings, 'appearance-system', count=2)
        profile = self.client.get('/accounts/profile/')
        self.assertNotContains(profile, 'id="defaults-heading"')
        self.assertNotContains(profile, 'id="appearance-heading"')
        self.assertContains(profile, 'href="/accounts/settings/"')
        self.client.logout()
        self.assertEqual(self.client.get('/accounts/settings/').status_code, 302)

    def test_old_profile_defaults_submission_does_not_clear_certificates(self):
        self.user.profile.flight_instructor_certificate = True
        self.user.profile.save(update_fields=['flight_instructor_certificate'])
        response = self.client.post('/accounts/profile/', self.data())
        self.assertRedirects(response, '/accounts/settings/', fetch_redirect_response=False)
        self.user.profile.refresh_from_db()
        self.assertTrue(self.user.profile.flight_instructor_certificate)

    def test_cfi_feature_preference_controls_instructor_ui_without_removing_records(self):
        self.assertFalse(self.user.profile.cfi_features_enabled)
        page = self.client.get('/training/?tab=cfi')
        self.assertNotContains(page, 'id="training-cfi-tab"')
        self.assertEqual(page.context['active_training_tab'], 'endorsements')
        self.assertNotContains(self.client.get('/training/endorsements/add/?kind=A36'), 'type="checkbox" name="issuing_instructor"')
        response = self.client.post('/accounts/settings/', {'section':'cfi_features', 'cfi_features_enabled':'on','instructor_attestation':'on', 'instructor_certificate_number':'1234567CFI', 'user':self.other.pk})
        self.assertRedirects(response, '/accounts/settings/', fetch_redirect_response=False)
        self.user.profile.refresh_from_db(); self.other.profile.refresh_from_db()
        self.assertTrue(self.user.profile.cfi_features_enabled)
        self.assertEqual(self.user.profile.instructor_certificate_number, '1234567CFI')
        self.assertFalse(self.other.profile.cfi_features_enabled)
        self.assertRedirects(self.client.get('/training/?tab=cfi'), '/training/instructor/', fetch_redirect_response=False)
        self.assertContains(self.client.get('/training/instructor/'), 'id="given-endorsements-tab"')
        self.client.post('/accounts/settings/', {'section':'cfi_features'})
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.cfi_features_enabled)

    def test_instructor_certificate_format_and_ground_preference(self):
        from profile.forms import CfiFeaturesForm
        for value, expected in [('1234567CFI','1234567CFI'), (' 123456789 cfi ', '123456789CFI'), ('246744CFI','246744CFI')]:
            form = CfiFeaturesForm({'cfi_features_enabled':'on','instructor_attestation':'on','instructor_kind':'flight_instructor','instructor_certificate_number':value}, instance=self.user.profile)
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.cleaned_data['instructor_certificate_number'], expected)
        for value in ['1234567', '1234567890', '123ABC', '123CFICFI', '123-4567', '１２３４５６７']:
            form = CfiFeaturesForm({'cfi_features_enabled':'on','instructor_attestation':'on','instructor_kind':'flight_instructor','instructor_certificate_number':value}, instance=self.user.profile)
            self.assertFalse(form.is_valid(), value)
            self.assertIn('instructor_certificate_number', form.errors)
        response = self.client.post('/accounts/settings/', {'section':'cfi_features','cfi_features_enabled':'on','instructor_attestation':'on','instructor_kind':'ground_instructor','instructor_certificate_number':'1234567'})
        self.assertEqual(response.status_code, 302)
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.instructor_certificate_number, '1234567')
        self.assertEqual(self.user.profile.instructor_kind, 'ground_instructor')

    def test_missing_cfi_suffix_stays_invalid_until_corrected(self):
        from profile.forms import CfiFeaturesForm
        form = CfiFeaturesForm({'cfi_features_enabled':'on','instructor_attestation':'on','instructor_kind':'flight_instructor','instructor_certificate_number':'1234567'}, instance=self.user.profile)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['instructor_certificate_number'], ['Append CFI to Certificate Number'])
        form = CfiFeaturesForm({'cfi_features_enabled':'on','instructor_attestation':'on','instructor_kind':'flight_instructor','instructor_certificate_number':''}, instance=self.user.profile)
        self.assertFalse(form.is_valid())

    def test_disabling_instructor_features_hides_details_and_preserves_presets(self):
        profile = self.user.profile
        profile.cfi_features_enabled = True
        profile.instructor_certificate_number = '1234567CFI'
        profile.save(update_fields=['cfi_features_enabled', 'instructor_certificate_number'])
        response = self.client.post('/accounts/settings/', {'section': 'cfi_features'})
        self.assertEqual(response.status_code, 302)
        profile.refresh_from_db()
        self.assertFalse(profile.cfi_features_enabled)
        self.assertEqual(profile.instructor_certificate_number, '1234567CFI')
        self.assertContains(self.client.get('/accounts/settings/'), 'data-instructor-feature-fields hidden disabled')

    def test_enabling_instructor_features_requires_attestation(self):
        data = {'section':'cfi_features', 'cfi_features_enabled':'on', 'instructor_certificate_number':'1234567CFI'}
        response = self.client.post('/accounts/settings/', data)
        self.assertContains(response, 'Confirm the instructor attestation.', status_code=400)
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.cfi_features_enabled)
        data['instructor_attestation'] = 'on'
        self.assertEqual(self.client.post('/accounts/settings/', data).status_code, 302)
        self.user.profile.refresh_from_db()
        self.assertTrue(self.user.profile.cfi_features_enabled)
        data.pop('instructor_attestation')
        self.assertEqual(self.client.post('/accounts/settings/', data).status_code, 302)
        self.assertEqual(self.client.post('/accounts/settings/', {'section':'cfi_features'}).status_code, 302)
        self.assertContains(self.client.get('/accounts/settings/'), 'I confirm that I hold the appropriate instructor certificate')
