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
