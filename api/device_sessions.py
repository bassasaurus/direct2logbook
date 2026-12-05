"""Device-specific mobile sessions, compatible with existing DRF tokens."""
import hashlib
import secrets
from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from .models import DeviceSession


class DeviceMetadata(serializers.Serializer):
    device_model = serializers.CharField(max_length=100, default='Unknown')
    platform = serializers.ChoiceField(choices=['ios', 'android', 'unknown'], default='unknown')
    os_version = serializers.CharField(max_length=40, allow_blank=True, default='')
    app_version = serializers.CharField(max_length=40, allow_blank=True, default='')


def issue_device_session(user, data):
    metadata = DeviceMetadata(data=data)
    metadata.is_valid(raise_exception=True)
    token = 'd2l_' + secrets.token_urlsafe(32)
    now = timezone.now()
    record = DeviceSession.objects.create(user=user, token_digest=hashlib.sha256(token.encode()).hexdigest(),
        last_seen_at=now, auth_hash=user.get_session_auth_hash(), expires_at=now + timedelta(days=90), **metadata.validated_data)
    return {'token': token, 'account_id': user.pk, 'session_id': str(record.pk), 'expires_at': record.expires_at.isoformat()}


class DeviceSessionUpgradeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if isinstance(request.auth, DeviceSession):
            metadata = DeviceMetadata(data=request.data)
            metadata.is_valid(raise_exception=True)
            DeviceSession.objects.filter(pk=request.auth.pk, revoked_at__isnull=True).update(**metadata.validated_data)
            return Response({'session_id': str(request.auth.pk), 'account_id': request.user.pk,
                             'expires_at': request.auth.expires_at.isoformat()})
        return Response(issue_device_session(request.user, request.data))


class DeviceLogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not isinstance(request.auth, DeviceSession):
            # A shared legacy token cannot be revoked for just one device.
            return Response({'code': 'device_session_required', 'detail': 'Upgrade to a device session before logout.'}, status=409)
        from django.db import transaction
        from .models import MobilePushDevice
        with transaction.atomic():
            device = DeviceSession.objects.select_for_update().get(pk=request.auth.pk, user=request.user)
            device.revoked_at = timezone.now()
            device.save(update_fields=['revoked_at'])
            MobilePushDevice.objects.filter(session=device).delete()
        return Response(status=204)
