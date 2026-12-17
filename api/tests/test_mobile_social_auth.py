from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase
from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from api.models import DeviceSession, MobileSocialChallenge


@override_settings(SECURE_SSL_REDIRECT=False, MOBILE_GOOGLE_CLIENT_ID='test-google.apps.googleusercontent.com',
                   MOBILE_APPLE_CLIENT_ID='com.direct2lobook.mobile')
class MobileSocialAuthTests(APITestCase):
    url = '/api/mobile/auth/provider/'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        self.keys = patch('api.mobile_social_auth.key_client', return_value=SimpleNamespace(
            get_signing_key_from_jwt=lambda token: SimpleNamespace(key=self.key.public_key())))
        self.keys.start(); self.addCleanup(self.keys.stop)
        for name in ('send_google_welcome', 'send_signup_admin_notification'):
            p = patch('accounts.signals.' + name + '.apply_async'); p.start(); self.addCleanup(p.stop)

    def challenge(self, provider='google'):
        response = self.client.post('/api/mobile/auth/challenge/', {'provider': provider}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def proof(self, challenge, **claims):
        provider = MobileSocialChallenge.objects.get(pk=challenge['challenge_id']).provider
        now = timezone.now()
        identity = {'sub': 'provider-user-1', 'iss': 'https://accounts.google.com' if provider == 'google' else 'https://appleid.apple.com',
            'aud': challenge['client_id'], 'nonce': challenge['nonce'], 'iat': now, 'exp': now + timedelta(minutes=5),
            'email': 'new-pilot@example.com', 'email_verified': True, 'given_name': 'New', 'family_name': 'Pilot', **claims}
        return {'challenge_id': challenge['challenge_id'], 'identity_token': jwt.encode(identity, self.key, algorithm='RS256'),
            'device': {'platform': 'android' if provider == 'google' else 'ios', 'device_model': 'TEST ONLY'}}

    def test_native_signup_requires_confirmation_and_shares_account_rules(self):
        from profile.access import has_logbook_access
        for provider in ('google', 'apple'):
            with self.subTest(provider=provider):
                challenge = self.challenge(provider)
                data = self.proof(challenge, sub=provider + '-new', email=provider + '@example.com')
                response = self.client.post(self.url, data, format='json')
                self.assertTrue(response.data['needs_signup'])
                self.assertFalse(get_user_model().objects.filter(email=provider + '@example.com').exists())
                response = self.client.post(self.url, {**data, 'first_name': 'Test', 'last_name': 'Pilot', 'accept_terms': True}, format='json')
                self.assertEqual(response.status_code, 200, response.data)
                self.assertTrue(response.data['token'].startswith('d2l_'))
                user = get_user_model().objects.get(pk=response.data['account_id'])
                self.assertFalse(user.has_usable_password())
                self.assertTrue(EmailAddress.objects.filter(user=user, verified=True).exists())
                self.assertTrue(SocialAccount.objects.filter(user=user, provider=provider).exists())
                self.assertTrue(has_logbook_access(user.profile))
                self.assertEqual(user.profile.setup_path, '')
                self.assertEqual(DeviceSession.objects.filter(user=user).count(), 1)
                self.assertFalse('identity_token' in response.data)

    def test_existing_identity_signs_in_without_duplicate_account_or_terms_prompt(self):
        user = get_user_model().objects.create_user(username='existing-native', email='existing@example.com')
        SocialAccount.objects.create(user=user, provider='google', uid='provider-user-1')
        response = self.client.post(self.url, self.proof(self.challenge()), format='json')
        self.assertEqual(response.data['account_id'], user.pk)
        self.assertEqual(SocialAccount.objects.filter(user=user).count(), 1)
        self.assertIsNotNone(get_user_model().objects.get(pk=user.pk).last_login)

    def test_existing_email_never_auto_links_even_when_provider_verified_it(self):
        owner = get_user_model().objects.create_user(username='email-owner', email='NEW-PILOT@example.com')
        response = self.client.post(self.url, {**self.proof(self.challenge()), 'first_name': 'Test', 'last_name': 'Pilot', 'accept_terms': True}, format='json')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'account_exists')
        self.assertFalse(SocialAccount.objects.filter(user=owner).exists())
        self.assertFalse(DeviceSession.objects.filter(user=owner).exists())

    def test_wrong_audience_issuer_nonce_expired_and_unsigned_tokens_fail_closed(self):
        for change in ({'aud': 'other-app'}, {'iss': 'https://evil.invalid'}, {'nonce': 'wrong'},
                       {'exp': timezone.now() - timedelta(minutes=1)}, {'email_verified': False}):
            with self.subTest(change=change):
                response = self.client.post(self.url, self.proof(self.challenge(), **change), format='json')
                self.assertIn(response.status_code, (400, 401, 403), response.data)
        data = self.proof(self.challenge())
        data['identity_token'] = jwt.encode({'sub': 'forged'}, key=None, algorithm='none')
        self.assertIn(self.client.post(self.url, data, format='json').status_code, (401, 403))
        self.assertFalse(SocialAccount.objects.exists())

    def test_challenge_and_proof_are_single_use_and_expire(self):
        user = get_user_model().objects.create_user(username='replay-native')
        SocialAccount.objects.create(user=user, provider='google', uid='provider-user-1')
        data = self.proof(self.challenge())
        self.assertEqual(self.client.post(self.url, data, format='json').status_code, 200)
        self.assertIn(self.client.post(self.url, data, format='json').status_code, (401, 403))
        self.assertEqual(DeviceSession.objects.filter(user=user).count(), 1)
        challenge = self.challenge()
        MobileSocialChallenge.objects.filter(pk=challenge['challenge_id']).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertIn(self.client.post(self.url, self.proof(challenge), format='json').status_code, (401, 403))

    def test_inactive_account_invalid_device_and_missing_signup_fields_issue_no_session(self):
        user = get_user_model().objects.create_user(username='inactive-native', is_active=False)
        SocialAccount.objects.create(user=user, provider='google', uid='provider-user-1')
        self.assertEqual(self.client.post(self.url, self.proof(self.challenge()), format='json').status_code, 403)
        data = self.proof(self.challenge(), sub='new-person')
        self.assertEqual(self.client.post(self.url, {**data, 'accept_terms': True}, format='json').status_code, 400)
        self.assertEqual(self.client.post(self.url, {**data, 'device': {'platform': 'evil'}}, format='json').status_code, 400)
        self.assertFalse(DeviceSession.objects.exists())

    @override_settings(MOBILE_GOOGLE_CLIENT_ID='')
    def test_unconfigured_google_does_not_guess_a_client_id(self):
        self.assertEqual(self.client.post('/api/mobile/auth/challenge/', {'provider': 'google'}, format='json').status_code, 503)

    def test_challenge_requests_have_shared_rate_limits_and_store_only_nonce_hash(self):
        challenge = self.challenge()
        record = MobileSocialChallenge.objects.get(pk=challenge['challenge_id'])
        self.assertNotEqual(record.nonce_digest, challenge['nonce'])
        self.assertEqual(len(record.nonce_digest), 64)
        for _ in range(19): self.challenge()
        self.assertEqual(self.client.post('/api/mobile/auth/challenge/', {'provider': 'google'}, format='json').status_code, 429)

    def test_authentication_diagnostics_never_include_provider_proofs(self):
        from logbook.monitoring import redact_signing_event
        event = {'request': {'url': 'https://direct2logbook.com/api/mobile/auth/provider/',
                  'data': {'identity_token': 'private-jwt', 'first_name': 'Private'}, 'headers': {'Authorization': 'private-token'}},
                 'exception': {'values': [{'stacktrace': {'frames': [{'vars': {'data': 'private-jwt'}}]}}]}}
        rendered = str(redact_signing_event(event))
        self.assertNotIn('private-jwt', rendered)
        self.assertNotIn('private-token', rendered)
        self.assertNotIn('Private', rendered)

    def test_bad_signature_and_extra_identity_fields_are_rejected(self):
        proof = self.proof(self.challenge())
        claims = jwt.decode(proof['identity_token'], options={'verify_signature': False})
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        proof['identity_token'] = jwt.encode(claims, other, algorithm='RS256')
        self.assertIn(self.client.post(self.url, proof, format='json').status_code, (401, 403))
        self.assertEqual(self.client.post(self.url, {**proof, 'email': 'forged@example.com'}, format='json').status_code, 400)
        self.assertFalse(DeviceSession.objects.exists())
