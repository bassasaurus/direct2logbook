from datetime import timedelta
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings, RequestFactory
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from api.models import DeviceSession
from api.device_sessions import issue_device_session
from api.admin import DeviceSessionAdmin


@override_settings(SECURE_SSL_REDIRECT=False, ALLAUTH_TRUSTED_PROXY_COUNT=0)
class DeviceSessionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('device_pilot', password='valid-password')
        self.api = APIClient()
        self.device = {'device_model': 'Pixel 10', 'platform': 'android', 'os_version': '16', 'app_version': '0.21.1'}

    def sign_in(self):
        response = self.api.post('/api/token-auth/', {'username': self.user.username,
                  'password': 'valid-password', 'device': self.device}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_distinct_sessions_hash_only_and_logout_is_per_device(self):
        first, second = self.sign_in(), self.sign_in()
        self.assertNotEqual(first['token'], second['token'])
        self.assertFalse(Token.objects.filter(user=self.user).exists())
        record = DeviceSession.objects.get(pk=first['session_id'])
        self.assertEqual(record.device_model, 'Pixel 10')
        self.assertNotIn(first['token'], str(record.__dict__))
        self.api.credentials(HTTP_AUTHORIZATION='Token '+first['token'])
        self.assertEqual(self.api.get('/api/mobile/session/').status_code, 200)
        self.assertEqual(self.api.post('/api/mobile/logout/').status_code, 204)
        self.assertEqual(self.api.get('/api/mobile/session/').status_code, 401)
        self.api.credentials(HTTP_AUTHORIZATION='Token '+second['token'])
        self.assertEqual(self.api.get('/api/mobile/session/').status_code, 200)

    def test_legacy_token_can_upgrade_without_disrupting_other_legacy_clients(self):
        token = Token.objects.create(user=self.user)
        self.api.credentials(HTTP_AUTHORIZATION='Token '+token.key)
        self.assertEqual(self.api.post('/api/mobile/logout/').status_code, 409)
        response = self.api.post('/api/mobile/device-session/', self.device, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Token.objects.filter(pk=token.key).exists())
        self.api.credentials(HTTP_AUTHORIZATION='Token '+response.data['token'])
        self.assertEqual(self.api.get('/api/mobile/default-aircraft/').status_code, 200)
        self.assertEqual(self.api.get('/api/mobile/distance-preference/').status_code, 200)

    def test_expiry_revocation_and_last_seen(self):
        issued = issue_device_session(self.user, self.device)
        self.api.credentials(HTTP_AUTHORIZATION='Token '+issued['token'])
        DeviceSession.objects.filter(pk=issued['session_id']).update(last_seen_at=timezone.now()-timedelta(minutes=6))
        self.assertEqual(self.api.get('/api/mobile/session/').status_code, 200)
        record = DeviceSession.objects.get(pk=issued['session_id'])
        self.assertGreater(record.last_seen_at, timezone.now()-timedelta(minutes=1))
        DeviceSession.objects.filter(pk=record.pk).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.api.get('/api/mobile/session/').status_code, 401)

    def test_invalid_device_metadata_does_not_create_session(self):
        response = self.api.post('/api/token-auth/', {'username': self.user.username, 'password': 'valid-password',
                  'device': {**self.device,'device_model':'X'*101}}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(DeviceSession.objects.exists())

    def test_admin_device_diagnostics_and_superuser_revoke(self):
        issued = issue_device_session(self.user, self.device)
        model_admin = DeviceSessionAdmin(DeviceSession, admin.site)
        request = RequestFactory().get('/admin/')
        request.user = self.user
        self.assertFalse(model_admin.has_revoke_permission(request))
        self.user.is_superuser = True
        self.assertTrue(model_admin.has_revoke_permission(request))
        self.assertIn('device_model', model_admin.list_filter)
        self.assertIn('last_seen_at', model_admin.list_display)
        self.assertIn('token_digest', model_admin.exclude)

    def test_password_change_invalidates_device_credentials(self):
        issued = issue_device_session(self.user, self.device)
        self.user.set_password('replacement-password')
        self.user.save(update_fields=['password'])
        self.api.credentials(HTTP_AUTHORIZATION='Token '+issued['token'])
        self.assertEqual(self.api.get('/api/mobile/session/').status_code, 401)
        self.assertIsNotNone(DeviceSession.objects.get(pk=issued['session_id']).revoked_at)

    def test_metadata_refresh_keeps_same_device_session(self):
        issued = issue_device_session(self.user, self.device)
        self.api.credentials(HTTP_AUTHORIZATION='Token '+issued['token'])
        response = self.api.post('/api/mobile/device-session/', {**self.device, 'app_version': '0.22.0'}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('token', response.data)
        self.assertEqual(DeviceSession.objects.count(), 1)
        self.assertEqual(DeviceSession.objects.get().app_version, '0.22.0')

    def test_admin_lists_real_device_details_without_exposing_hashes(self):
        issued = issue_device_session(self.user, self.device)
        record = DeviceSession.objects.get(pk=issued['session_id'])
        staff = get_user_model().objects.create_superuser('device_admin', 'admin@example.test', 'admin-test-password')
        self.client.force_login(staff)
        response = self.client.get('/admin/api/devicesession/')
        self.assertContains(response, 'Pixel 10')
        self.assertContains(response, self.user.username)
        detail = self.client.get(f'/admin/api/devicesession/{record.pk}/change/')
        self.assertEqual(detail.status_code, 200)
        for secret in [issued['token'], record.token_digest, record.auth_hash]:
            self.assertNotContains(detail, secret)
