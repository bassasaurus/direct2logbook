import uuid

from django.conf import settings
from django.db import models


class MobileSyncReceipt(models.Model):
    """A durable acknowledgement, committed in the same transaction as its write."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    operation_id = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    response = models.JSONField(null=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['user', 'operation_id'], name='mobile_sync_user_operation_unique',
        )]


class LoginAttemptWindow(models.Model):
    """Shared login-attempt budget; identifiers are keyed hashes, not personal data."""
    key = models.CharField(max_length=64, primary_key=True)
    started_at = models.DateTimeField(db_index=True)
    attempts = models.PositiveIntegerField(default=0)


class DeviceSession(models.Model):
    """One revocable mobile sign-in; only a digest of its random bearer is stored."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='device_sessions')
    token_digest = models.CharField(max_length=64, unique=True, editable=False)
    auth_hash = models.CharField(max_length=64, editable=False)
    device_model = models.CharField(max_length=100, default='Unknown')
    platform = models.CharField(max_length=12, choices=[('ios', 'iOS'), ('android', 'Android'), ('unknown', 'Unknown')], default='unknown')
    os_version = models.CharField(max_length=40, blank=True)
    app_version = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-last_seen_at']
