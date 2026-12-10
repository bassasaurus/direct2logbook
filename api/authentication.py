import hashlib
from datetime import timedelta
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from rest_framework.authentication import TokenAuthentication
from rest_framework.exceptions import AuthenticationFailed
from api.models import DeviceSession
from accounts.activity import record_activity


class DeviceTokenAuthentication(TokenAuthentication):
    def authenticate(self, request):
        result = super().authenticate(request)
        if result:
            from accounts.early_access import blocks_record_write
            if blocks_record_write(result[0], request.method, request.path):
                from rest_framework.exceptions import PermissionDenied
                raise PermissionDenied('Your beta access has ended. Subscribe to add or change records. Viewing and export remain available.')
        return result

    def authenticate_credentials(self, key):
        if not key.startswith('d2l_'):
            user, token = super().authenticate_credentials(key)
            record_activity(user)
            return user, token
        digest = hashlib.sha256(key.encode()).hexdigest()
        now = timezone.now()
        record = DeviceSession.objects.select_related('user').filter(token_digest=digest).first()
        if not record or record.revoked_at or record.expires_at <= now or not record.user.is_active:
            raise AuthenticationFailed('Session expired. Sign in again.')
        if not constant_time_compare(record.auth_hash, record.user.get_session_auth_hash()):
            DeviceSession.objects.filter(pk=record.pk).update(revoked_at=now)
            raise AuthenticationFailed('Session expired. Sign in again.')
        if record.last_seen_at < now - timedelta(minutes=5):
            updated = DeviceSession.objects.filter(pk=record.pk, revoked_at__isnull=True, expires_at__gt=now).update(last_seen_at=now)
            if not updated:
                raise AuthenticationFailed('Session expired. Sign in again.')
        record_activity(record.user)
        return record.user, record
