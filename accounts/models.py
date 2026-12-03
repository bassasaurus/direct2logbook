import uuid

from django.db import models
from django.utils import timezone


class AccountDeletionCleanup(models.Model):
    """Temporary external-resource pointers; removed after cleanup succeeds."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer_ids = models.JSONField(default=list)
    subscription_ids = models.JSONField(default=list)
    media_names = models.JSONField(default=list)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=100, blank=True)
    next_attempt_at = models.DateTimeField(default=timezone.now, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)


class SupportAccessSession(models.Model):
    """Administrator support audit; no credentials or raw session keys."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    administrator = models.ForeignKey('auth.User', null=True, on_delete=models.SET_NULL,
        related_name='support_sessions_started')
    target = models.ForeignKey('auth.User', null=True, on_delete=models.SET_NULL,
        related_name='support_sessions_received')
    reason = models.CharField(max_length=300)
    session_digest = models.CharField(max_length=40, editable=False)
    started_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=30, blank=True)

    class Meta:
        ordering = ['-started_at']
        verbose_name = 'Support Access Session'
