"""Native provider proofs, verified server-side before account/session creation."""
from datetime import timedelta
from functools import lru_cache
import hashlib
import secrets
import jwt
from allauth.account.adapter import get_adapter as account_adapter
from allauth.account.models import EmailAddress
from allauth.account.signals import user_signed_up
from allauth.socialaccount.adapter import get_adapter as social_adapter
from allauth.socialaccount.models import SocialAccount, SocialApp, SocialLogin
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.db import transaction, IntegrityError
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, Throttled
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from .device_sessions import DeviceMetadata, issue_device_session
from .models import LoginAttemptWindow, MobileSocialChallenge
from .token_auth import reserve_attempt


KEY_URLS = {'apple': 'https://appleid.apple.com/auth/keys', 'google': 'https://www.googleapis.com/oauth2/v3/certs'}
ISSUERS = {'apple': ['https://appleid.apple.com'], 'google': ['https://accounts.google.com', 'accounts.google.com']}


@lru_cache(maxsize=2)
def key_client(provider):
    return jwt.PyJWKClient(KEY_URLS[provider], cache_keys=True, lifespan=3600, timeout=10)


def audience(provider):
    if provider == 'apple':
        return settings.MOBILE_APPLE_CLIENT_ID
    configured = settings.MOBILE_GOOGLE_CLIENT_ID
    if configured:
        return configured
    apps = list(SocialApp.objects.filter(provider='google').values_list('client_id', flat=True)[:2])
    return apps[0] if len(apps) == 1 else ''


def verify_identity(provider, token, expected_audience):
    # No client-supplied issuer, key URL, audience, email or account ID is trusted.
    try:
        key = key_client(provider).get_signing_key_from_jwt(token).key
        return jwt.decode(token, key, algorithms=['RS256'], audience=expected_audience,
            issuer=ISSUERS[provider], leeway=30,
            options={'require': ['exp', 'iat', 'iss', 'sub', 'aud', 'nonce']})
    except (jwt.PyJWTError, ValueError, TypeError, OSError) as error:
        raise AuthenticationFailed('Could not verify this sign-in. Please try again.') from error


class ProofSerializer(serializers.Serializer):
    challenge_id = serializers.UUIDField()
    identity_token = serializers.CharField(max_length=16384, trim_whitespace=False, write_only=True)
    first_name = serializers.CharField(max_length=30, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=30, required=False, allow_blank=True)
    accept_terms = serializers.BooleanField(default=False)
    device = DeviceMetadata()


class PublicAuthView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def budget(self, request, kind):
        wait = reserve_attempt('mobile-social-' + kind, account_adapter().get_client_ip(request), 20, timezone.now())
        if wait:
            raise Throttled(wait=wait, detail='Too many attempts. Please try again shortly.')


@method_decorator(never_cache, name='dispatch')
class MobileSocialChallengeView(PublicAuthView):
    def post(self, request):
        self.budget(request, 'challenge')
        provider = request.data.get('provider') if isinstance(request.data, dict) else None
        if provider not in KEY_URLS or set(request.data) != {'provider'}:
            raise serializers.ValidationError('Choose Apple or Google.')
        client_id = audience(provider)
        if not client_id:
            return Response({'detail': 'This sign-in option is not configured yet.'}, status=503)
        now = timezone.now()
        stale = list(MobileSocialChallenge.objects.filter(expires_at__lt=now - timedelta(days=1)).values_list('pk', flat=True)[:100])
        MobileSocialChallenge.objects.filter(pk__in=stale).delete()
        nonce = secrets.token_hex(32)
        challenge = MobileSocialChallenge.objects.create(provider=provider, audience=client_id,
            nonce_digest=hashlib.sha256(nonce.encode()).hexdigest(), expires_at=now + timedelta(minutes=5))
        # Native SDKs send this exact nonce in their signed ID token.
        return Response({'challenge_id': str(challenge.pk), 'nonce': nonce, 'client_id': client_id})


@method_decorator(never_cache, name='dispatch')
class MobileSocialSignInView(PublicAuthView):
    def post(self, request):
        self.budget(request, 'proof')
        if not isinstance(request.data, dict) or set(request.data) - set(ProofSerializer().fields):
            raise serializers.ValidationError('Supply provider proof and signup details only.')
        try:
            return self.authenticate(request)
        except IntegrityError as error:
            raise AuthenticationFailed('Account changed during sign-in. Please start again.') from error

    def authenticate(self, request):
        form = ProofSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        challenge = MobileSocialChallenge.objects.filter(pk=data['challenge_id']).first()
        if not challenge or challenge.used_at or challenge.expires_at <= timezone.now():
            raise AuthenticationFailed('Sign-in expired. Please start again.')
        claims = verify_identity(challenge.provider, data['identity_token'], challenge.audience)
        if (not isinstance(claims.get('nonce'), str) or not constant_time_compare(
                hashlib.sha256(claims['nonce'].encode()).hexdigest(), challenge.nonce_digest)):
            raise AuthenticationFailed('Sign-in could not be verified. Please start again.')
        subject = claims.get('sub')
        if not isinstance(subject, str) or not subject or len(subject) > 191:
            raise AuthenticationFailed('Invalid provider identity.')
        # Serialize the same identity across devices and email collisions across providers.
        identity_key = salted_hmac('mobile-social-identity', challenge.provider + ':' + subject).hexdigest()
        with transaction.atomic():
            LoginAttemptWindow.objects.select_for_update().get_or_create(key=identity_key,
                defaults={'started_at': timezone.now()})
            locked = MobileSocialChallenge.objects.select_for_update().get(pk=challenge.pk)
            if locked.used_at or locked.expires_at <= timezone.now():
                raise AuthenticationFailed('Sign-in expired. Please start again.')
            linked = SocialAccount.objects.select_related('user').filter(provider=challenge.provider, uid=subject).first()
            if linked:
                user = linked.user
                if not user.is_active:
                    raise PermissionDenied('This account is unavailable.')
            else:
                email = claims.get('email', '')
                if claims.get('email_verified') not in (True, 'true'):
                    raise serializers.ValidationError('A verified provider email is required.')
                email = serializers.EmailField(max_length=254).run_validation(email).lower()
                email_key = salted_hmac('mobile-social-email', email).hexdigest()
                LoginAttemptWindow.objects.select_for_update().get_or_create(key=email_key,
                    defaults={'started_at': timezone.now()})
                if (get_user_model().objects.filter(email__iexact=email).exists()
                        or EmailAddress.objects.filter(email__iexact=email).exists()):
                    return Response({'code': 'account_exists', 'detail': 'An account already uses this email. Sign in with your existing method and connect this provider on the website.'}, status=409)
                if not data['accept_terms']:
                    return Response({'needs_signup': True, 'email': email,
                        'first_name': str(claims.get('given_name', data.get('first_name', '')))[:30],
                        'last_name': str(claims.get('family_name', data.get('last_name', '')))[:30]})
                if not data.get('first_name') or not data.get('last_name'):
                    raise serializers.ValidationError('Enter your first and last name.')
                raw = request._request
                login = SocialLogin(user=get_user_model()(email=email, first_name=data['first_name'], last_name=data['last_name']),
                    account=SocialAccount(provider=challenge.provider, uid=subject, extra_data={}),
                    email_addresses=[EmailAddress(email=email, primary=True, verified=True)])
                if not account_adapter(raw).is_open_for_signup(raw) or not social_adapter(raw).is_open_for_signup(raw, login):
                    raise PermissionDenied('Account creation is not available.')
                social_adapter(raw).save_user(raw, login)
                user = login.user
                user_signed_up.send(sender=type(user), request=raw, user=user, sociallogin=login)
            locked.used_at = timezone.now()
            locked.save(update_fields=['used_at'])
            result = issue_device_session(user, data['device'])
            update_last_login(type(user), user)
        return Response(result)
