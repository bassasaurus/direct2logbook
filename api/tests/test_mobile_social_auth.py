from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase, APIClient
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

    def test_both_providers_create_one_account_with_usable_onboarding_session(self):
        from accounts.models import ReleasePhase
        from flights.models import Aircraft, AllTotal
        from profile.models import Profile
        ReleasePhase.objects.update_or_create(pk=1, defaults={'phase': 'beta'})
        for provider in ('google', 'apple'):
            with self.subTest(provider=provider):
                email = provider + '-onboarding@example.invalid'
                data = self.proof(self.challenge(provider), sub=provider + '-onboarding', email=email)
                preview = self.client.post(self.url, data, format='json')
                self.assertEqual(preview.status_code, 200, preview.data)
                self.assertTrue(preview.data['needs_signup'])
                self.assertFalse(get_user_model().objects.filter(email=email).exists())
                result = self.client.post(self.url, {**data, 'first_name': 'Test',
                    'last_name': 'Pilot', 'accept_terms': True}, format='json')
                self.assertEqual(result.status_code, 200, result.data)
                user = get_user_model().objects.get(pk=result.data['account_id'])
                self.assertEqual(Profile.objects.filter(user=user).count(), 1)
                self.assertEqual(AllTotal.objects.filter(user=user, total='All').count(), 1)
                self.assertEqual(EmailAddress.objects.filter(user=user, verified=True, primary=True).count(), 1)
                self.assertEqual(SocialAccount.objects.filter(user=user).count(), 1)
                device = APIClient()
                device.credentials(HTTP_AUTHORIZATION='Token ' + result.data['token'])
                progress = device.get('/api/mobile/onboarding/')
                self.assertEqual(progress.status_code, 200, progress.data)
                self.assertTrue(progress.data['visible'])
                self.assertEqual(progress.data['path'], '')
                chosen = device.post('/api/mobile/onboarding/', {'action': 'choose', 'path': 'fresh'}, format='json')
                self.assertEqual(chosen.status_code, 200, chosen.data)
                self.assertEqual([step['kind'] for step in chosen.data['steps']],
                    ['aircraft', 'registration', 'defaults', 'flight'])
                self.assertFalse(chosen.data['complete'])
                Aircraft.objects.create(user=user, aircraft_type='C172')
                self.assertEqual(device.patch('/api/mobile/flight-defaults/',
                    {'operating_rule': '91'}, format='json').status_code, 200)
                progress = device.get('/api/mobile/onboarding/').data
                self.assertTrue(next(s for s in progress['steps'] if s['kind'] == 'aircraft')['done'])
                self.assertTrue(next(s for s in progress['steps'] if s['kind'] == 'defaults')['done'])
                self.assertFalse(next(s for s in progress['steps'] if s['kind'] == 'flight')['done'])
                again = self.client.post(self.url, self.proof(self.challenge(provider),
                    sub=provider + '-onboarding', email=email), format='json')
                self.assertEqual(again.status_code, 200, again.data)
                self.assertEqual(again.data['account_id'], user.pk)
                self.assertEqual(get_user_model().objects.filter(email=email).count(), 1)
                self.assertEqual(SocialAccount.objects.filter(user=user).count(), 1)
                self.assertEqual(AllTotal.objects.filter(user=user).count(), 1)

    def test_returning_apple_relay_identity_can_omit_email_and_name(self):
        email = 'synthetic-relay@privaterelay.appleid.com'
        first = self.proof(self.challenge('apple'), email=email)
        created = self.client.post(self.url, {**first, 'first_name': 'Test',
            'last_name': 'Pilot', 'accept_terms': True}, format='json')
        self.assertEqual(created.status_code, 200, created.data)
        returning = self.proof(self.challenge('apple'))
        claims = jwt.decode(returning['identity_token'], options={'verify_signature': False})
        for field in ('email', 'email_verified', 'given_name', 'family_name'):
            claims.pop(field, None)
        returning['identity_token'] = jwt.encode(claims, self.key, algorithm='RS256')
        signed_in = self.client.post(self.url, returning, format='json')
        self.assertEqual(signed_in.status_code, 200, signed_in.data)
        self.assertEqual(signed_in.data['account_id'], created.data['account_id'])
        user = get_user_model().objects.get(pk=created.data['account_id'])
        self.assertEqual((user.email, user.first_name, user.last_name), (email, 'Test', 'Pilot'))
        self.assertEqual(SocialAccount.objects.count(), 1)
        self.assertEqual(DeviceSession.objects.filter(user=user).count(), 2)

    def test_expired_confirmation_and_lost_response_never_duplicate_signup(self):
        for provider in ('google', 'apple'):
            with self.subTest(provider=provider):
                email = provider + '-retry@example.invalid'
                challenge = self.challenge(provider)
                proof = self.proof(challenge, sub=provider + '-retry', email=email)
                self.assertTrue(self.client.post(self.url, proof, format='json').data['needs_signup'])
                MobileSocialChallenge.objects.filter(pk=challenge['challenge_id']).update(
                    expires_at=timezone.now() - timedelta(seconds=1))
                confirmed = {**proof, 'first_name': 'Test', 'last_name': 'Pilot', 'accept_terms': True}
                self.assertIn(self.client.post(self.url, confirmed, format='json').status_code, (401, 403))
                self.assertFalse(get_user_model().objects.filter(email=email).exists())
                confirmed.update(self.proof(self.challenge(provider), sub=provider + '-retry', email=email))
                created = self.client.post(self.url, confirmed, format='json')
                self.assertEqual(created.status_code, 200, created.data)
                self.assertIn(self.client.post(self.url, confirmed, format='json').status_code, (401, 403))
                signed_in = self.client.post(self.url, self.proof(self.challenge(provider),
                    sub=provider + '-retry', email=email), format='json')
                self.assertEqual(signed_in.status_code, 200, signed_in.data)
                self.assertEqual(signed_in.data['account_id'], created.data['account_id'])
                self.assertEqual(get_user_model().objects.filter(email=email).count(), 1)
                self.assertEqual(SocialAccount.objects.filter(provider=provider).count(), 1)

    def test_public_signup_queues_trial_and_notices_once_for_each_provider(self):
        from accounts.models import ReleasePhase, EarlyAccessEnrollment
        from payments.models import BillingProvisioning
        ReleasePhase.objects.get_or_create(pk=1)
        ReleasePhase.objects.filter(pk=1).update(phase='public', public_started_at=timezone.now())
        for provider in ('google', 'apple'):
            with self.subTest(provider=provider), \
                    patch('payments.signals.provision_trial_task.apply_async') as trial, \
                    patch('accounts.signals.send_google_welcome.apply_async') as welcome, \
                    patch('accounts.signals.send_signup_admin_notification.apply_async') as notice:
                proof = self.proof(self.challenge(provider), sub=provider + '-public',
                    email=provider + '-public@example.invalid')
                with self.captureOnCommitCallbacks(execute=True):
                    result = self.client.post(self.url, {**proof, 'first_name': 'Test',
                        'last_name': 'Pilot', 'accept_terms': True}, format='json')
                self.assertEqual(result.status_code, 200, result.data)
                user_id = result.data['account_id']
                self.assertFalse(EarlyAccessEnrollment.objects.filter(user_id=user_id).exists())
                self.assertEqual(BillingProvisioning.objects.filter(user_id=user_id).count(), 1)
                trial.assert_called_once_with(args=(user_id,), retry=False)
                welcome.assert_called_once()
                notice.assert_called_once()
                with self.captureOnCommitCallbacks(execute=True):
                    again = self.client.post(self.url, self.proof(self.challenge(provider),
                        sub=provider + '-public', email=provider + '-public@example.invalid'), format='json')
                self.assertEqual(again.status_code, 200, again.data)
                self.assertEqual(again.data['account_id'], user_id)
                trial.assert_called_once()
                welcome.assert_called_once()
                notice.assert_called_once()
