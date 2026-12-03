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


class AccountActivity(models.Model):
    """Reliable activity clock and delivered inactivity-warning deadline."""
    user = models.OneToOneField('auth.User', on_delete=models.CASCADE, related_name='account_activity')
    last_seen_at = models.DateTimeField(default=timezone.now, db_index=True)
    timezone_name = models.CharField(max_length=100, default='UTC')
    notice_sent_at = models.DateTimeField(null=True, blank=True)
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    final_notice_sent_at = models.DateTimeField(null=True, blank=True)
    delete_after = models.DateTimeField(null=True, blank=True, db_index=True)
    notice_email_digest = models.CharField(max_length=64, blank=True, editable=False)

    class Meta:
        verbose_name_plural = 'Account Activity'

    @property
    def deletion_status(self):
        if self.final_notice_sent_at and self.delete_after:
            from zoneinfo import ZoneInfo
            from flights.local_dates import valid_zone
            day = self.delete_after.astimezone(ZoneInfo(valid_zone(self.timezone_name)))
            return f'Final {day:%b %d, %Y}'
        if self.reminder_sent_at:
            return 'Reminder 7'
        if self.notice_sent_at:
            return 'Notified 30'
        return 'Not Scheduled'
