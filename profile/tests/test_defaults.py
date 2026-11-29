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
        response = self.client.get('/accounts/profile/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response,'<h5 id="defaults-heading">Defaults</h5>')
        self.assertContains(response,'B737')
        self.assertNotContains(response,'A320')

    def test_settings_updates_defaults_together(self):
        response = self.client.post('/accounts/profile/', self.data())
        self.assertRedirects(response,'/accounts/profile/',fetch_redirect_response=False)
        self.aircraft.refresh_from_db()
        self.user.profile.refresh_from_db()
        self.assertTrue(self.aircraft.is_default and self.aircraft.default_cross_country)
        self.assertEqual(self.aircraft.default_crew_role,'SIC')
        self.assertEqual(self.user.profile.default_operating_rule,'121')

    def test_invalid_choice_is_atomic_and_foreign_aircraft_cannot_be_default(self):
        for invalid in ({'aircraft':self.foreign.pk},{'operating_rule':'91/135'},{'default_pic':'on'}):
            response = self.client.post('/accounts/profile/', {**self.data(),**invalid})
            self.assertEqual(response.status_code,200)
            self.aircraft.refresh_from_db()
            self.user.profile.refresh_from_db()
            self.assertFalse(self.aircraft.is_default)
            self.assertEqual(self.user.profile.default_operating_rule,'')

    def test_selected_aircraft_receives_only_its_own_presets(self):
        second = Aircraft.objects.create(user=self.user, aircraft_type='C172', default_crew_role='PIC')
        self.client.post('/accounts/profile/', self.data())
        second.refresh_from_db()
        self.assertEqual(second.default_crew_role,'PIC')
        self.aircraft.refresh_from_db()
        self.assertEqual(self.aircraft.default_crew_role,'SIC')
        response = self.client.get('/accounts/profile/')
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
