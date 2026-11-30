import base64
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from api.models import LoginAttemptWindow
from api.token_auth import reserve_attempt
from flights.models import Aircraft, TailNumber, Flight
from flights.tests.factories import with_part_91_default


@override_settings(SECURE_SSL_REDIRECT=False)
class SecurityHardeningTests(TestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user(
            username='security_pilot', password='valid-password', email='pilot@example.com'))
        self.token = Token.objects.create(user=self.user)
        self.api = APIClient()

    def test_users_are_read_only_and_owner_scoped(self):
        other = get_user_model().objects.create_user(username='other_security')
        self.api.credentials(HTTP_AUTHORIZATION='Token ' + self.token.key)
        self.assertEqual(self.api.get('/api/users/').status_code, 200)
        for method, url in [('post', '/api/users/'), ('patch', f'/api/users/{self.user.pk}/'),
                            ('put', f'/api/users/{self.user.pk}/'), ('delete', f'/api/users/{self.user.pk}/')]:
            self.assertEqual(getattr(self.api, method)(url, {'email': 'wrong@example.com'}).status_code, 405)
        self.assertEqual(self.api.get(f'/api/users/{other.pk}/').status_code, 404)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'pilot@example.com')

    def test_basic_auth_is_rejected_including_endpoint_overrides(self):
        value = base64.b64encode(b'security_pilot:valid-password').decode()
        self.api.credentials(HTTP_AUTHORIZATION='Basic ' + value)
        for url in ['/api/users/', '/api/aircraft/', '/api/mobile/default-aircraft/']:
            self.assertIn(self.api.get(url).status_code, [401, 403])
        self.assertIn(self.api.post('/api/aircraft/1/flight-defaults/', {}).status_code, [401, 403])

    def test_login_account_limit_shared_across_addresses_and_case(self):
        for n in range(5):
            response = self.api.post(reverse('api_token_auth'), {'username': 'SECURITY_PILOT', 'password': 'wrong'},
                                     REMOTE_ADDR=f'192.0.2.{n}')
            self.assertEqual(response.status_code, 400)
        response = self.api.post(reverse('api_token_auth'), {'username': self.user.username, 'password': 'valid-password'})
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response['Retry-After']), 0)
        self.assertNotIn(self.user.username, str(list(LoginAttemptWindow.objects.values())))
        LoginAttemptWindow.objects.update(started_at=timezone.now() - timedelta(minutes=6))
        self.assertEqual(self.api.post(reverse('api_token_auth'), {
            'username': self.user.username, 'password': 'valid-password'}).status_code, 200)

    def test_address_limit_cannot_be_bypassed_by_forwarded_header(self):
        for n in range(30):
            response = self.api.post(reverse('api_token_auth'), {'username': f'fake{n}', 'password': 'wrong'},
                                     HTTP_X_FORWARDED_FOR=f'192.0.2.{n}')
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.api.post(reverse('api_token_auth'), {'username': 'another', 'password': 'wrong'}).status_code, 429)

    @override_settings(ALLAUTH_TRUSTED_PROXY_COUNT=1)
    def test_unix_socket_uses_nginx_peer_not_spoofed_prefix(self):
        for n in range(30):
            response = self.api.post(reverse('api_token_auth'), {'username': f'fake{n}', 'password': 'wrong'},
                                     REMOTE_ADDR='', HTTP_X_FORWARDED_FOR=f'192.0.2.{n}, 198.51.100.10')
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.api.post(reverse('api_token_auth'), {'username': 'other', 'password': 'wrong'},
                         REMOTE_ADDR='', HTTP_X_FORWARDED_FOR='203.0.113.1, 198.51.100.10').status_code, 429)
        # A separate real peer must receive its own source-address budget.
        self.assertEqual(self.api.post(reverse('api_token_auth'), {'username': self.user.username, 'password': 'valid-password'},
                         REMOTE_ADDR='', HTTP_X_FORWARDED_FOR='198.51.100.11').status_code, 200)

    @override_settings(ALLAUTH_TRUSTED_PROXY_COUNT=1)
    def test_missing_proxy_identity_fails_closed(self):
        self.assertEqual(self.api.post(reverse('api_token_auth'), {'username': self.user.username,
                         'password': 'valid-password'}, REMOTE_ADDR='').status_code, 403)

    def test_malformed_login_body_is_validation_error(self):
        self.assertEqual(self.api.post(reverse('api_token_auth'), [], format='json').status_code, 400)

    def test_api_cannot_upload_aircraft_image(self):
        aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL')
        self.api.credentials(HTTP_AUTHORIZATION='Token ' + self.token.key)
        response = self.api.patch(f'/api/aircraft/{aircraft.pk}/',
            {'image': SimpleUploadedFile('attack.html', b'<script>bad()</script>', content_type='text/html')}, format='multipart')
        self.assertEqual(response.status_code, 200, response.data)
        aircraft.refresh_from_db()
        self.assertFalse(aircraft.image)

    def test_debug_error_route_removed(self):
        self.assertEqual(self.client.get('/sentry-debug/').status_code, 404)
        self.assertEqual(self.client.get('/api/login/').status_code, 404)

    def test_lapsed_owner_cannot_read_edit_or_delete_records(self):
        aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C172', aircraft_category='A', aircraft_class='SEL')
        tail = TailNumber.objects.create(user=self.user, aircraft=aircraft, registration='NSEC')
        flight = Flight.objects.create(user=self.user, aircraft_type=aircraft, registration=tail,
                                      date='2026-01-01', route='IAH-MEM', duration=1)
        self.user.profile.__class__.objects.filter(user=self.user).update(active=False, trial=False, free_access=False, expired=True)
        self.client.force_login(self.user)
        for kind, obj in [('flight', flight), ('aircraft', aircraft), ('tailnumber', tail)]:
            for action in ['detail', 'update', 'delete']:
                url = reverse(f'{kind}_{action}', args=[obj.pk])
                self.assertEqual(self.client.get(url).status_code, 302, url)
                self.assertEqual(self.client.post(url, {}).status_code, 302, url)
        self.assertTrue(Flight.objects.filter(pk=flight.pk).exists())
        self.user.profile.__class__.objects.filter(user=self.user).update(free_access=True)
        self.assertEqual(self.client.get(reverse('flight_update', args=[flight.pk])).status_code, 200)
        other = get_user_model().objects.create_user(username='not_owner')
        other.profile.__class__.objects.filter(user=other).update(free_access=True)
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('flight_detail', args=[flight.pk])).status_code, 302)


class ConcurrentLoginLimitTests(TransactionTestCase):
    def test_concurrent_attempts_share_one_budget(self):
        now = timezone.now()
        def attempt(_):
            close_old_connections()
            try:
                return reserve_attempt('test', 'one-account', 5, now)
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt, range(12)))
        self.assertEqual(results.count(None), 5)
        self.assertEqual(LoginAttemptWindow.objects.get().attempts, 5)
