from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase
from flights.models import Aircraft
from csv_app.models import CSVImportBatch


@override_settings(SECURE_SSL_REDIRECT=False)
class MobileOnboardingTests(APITestCase):
    url = '/api/mobile/onboarding/'

    def setUp(self):
        self.owner = get_user_model().objects.create_user(username='mobile-setup-owner')
        self.other = get_user_model().objects.create_user(username='mobile-setup-other')
        self.client.force_authenticate(self.owner)

    def test_requires_authentication_and_rejects_unknown_changes(self):
        for data in ({'action': 'choose', 'path': 'unknown'}, {'action': 'other'},
                     {'action': 'dismiss', 'user': self.other.pk}, []):
            self.assertEqual(self.client.post(self.url, data, format='json').status_code, 400)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(self.url).status_code, (401, 403))

    def test_choices_and_dismissal_are_shared_with_web_and_owner_only(self):
        for path in ('fresh', 'import', 'balances', 'instructor'):
            response = self.client.post(self.url, {'action': 'choose', 'path': path}, format='json')
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data['path'], path)
            self.assertNotIn('mobile', [step['kind'] for step in response.data['steps']])
        self.other.profile.refresh_from_db()
        self.assertEqual(self.other.profile.setup_path, '')
        self.client.post(self.url, {'action': 'dismiss'}, format='json')
        self.owner.profile.refresh_from_db()
        self.assertTrue(self.owner.profile.setup_dismissed)
        self.assertFalse(self.client.get(self.url).data['visible'])
        self.assertTrue(self.client.get(self.url + '?show=1').data['visible'])
        self.client.post(self.url, {'action': 'restore'}, format='json')
        self.assertTrue(self.client.get(self.url).data['visible'])

    def test_existing_users_are_not_forced_through_setup(self):
        Aircraft.objects.create(user=self.owner, aircraft_type='C172')
        self.assertFalse(self.client.get(self.url).data['visible'])
        self.assertTrue(self.client.get(self.url + '?show=1').data['visible'])

    def test_import_completion_and_aircraft_are_derived_from_owners_records(self):
        self.client.post(self.url, {'action': 'choose', 'path': 'import'}, format='json')
        CSVImportBatch.objects.create(user=self.other, content='test', row_count=1, source_digest='a'*64, status='completed')
        self.assertFalse(self.client.get(self.url).data['complete'])
        CSVImportBatch.objects.create(user=self.owner, content='test', row_count=1, source_digest='b'*64, status='completed')
        self.assertTrue(self.client.get(self.url).data['complete'])
        self.client.post(self.url, {'action': 'choose', 'path': 'fresh'}, format='json')
        Aircraft.objects.create(user=self.other, aircraft_type='C172')
        self.assertFalse(self.client.get(self.url).data['steps'][0]['done'])
        Aircraft.objects.create(user=self.owner, aircraft_type='B737')
        self.assertTrue(self.client.get(self.url).data['steps'][0]['done'])

    def test_defaults_save_and_skip_complete_the_shared_optional_step(self):
        self.client.post(self.url, {'action': 'choose', 'path': 'fresh'}, format='json')
        self.assertEqual(self.client.patch('/api/mobile/flight-defaults/', {'operating_rule': '91'}, format='json').status_code, 200)
        defaults = next(step for step in self.client.get(self.url).data['steps'] if step['kind'] == 'defaults')
        self.assertTrue(defaults['done'])
        response = self.client.post(self.url, {'action': 'skip_defaults'}, format='json')
        self.assertTrue(next(step for step in response.data['steps'] if step['kind'] == 'defaults')['skipped'])

    def test_aircraft_default_save_completes_defaults_without_an_operating_rule(self):
        import uuid
        from api.revisions import aircraft_revision
        aircraft = Aircraft.objects.create(user=self.owner, aircraft_type='C172')
        self.client.post(self.url, {'action': 'choose', 'path': 'fresh'}, format='json')
        response = self.client.post('/api/mobile/default-aircraft/', {
            'operation_id': str(uuid.uuid4()), 'action': 'create', 'data': {'aircraft_type': 'C172'},
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.owner.profile.refresh_from_db()
        self.assertEqual(self.owner.profile.setup_defaults_status, 'saved')
        self.owner.profile.setup_defaults_status = ''
        self.owner.profile.save(update_fields=['setup_defaults_status'])
        aircraft.refresh_from_db()
        response = self.client.post(f'/api/aircraft/{aircraft.pk}/flight-defaults/', {
            'base_revision': aircraft_revision(aircraft), 'default_crew_role': 'PIC', 'default_cross_country': True,
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.owner.profile.refresh_from_db()
        self.assertEqual(self.owner.profile.setup_defaults_status, 'saved')

    def test_impersonated_support_cannot_modify_setup(self):
        self.owner.is_impersonate = True
        self.assertEqual(self.client.post(self.url, {'action': 'dismiss'}, format='json').status_code, 403)
        self.owner.profile.refresh_from_db()
        self.assertFalse(self.owner.profile.setup_dismissed)
