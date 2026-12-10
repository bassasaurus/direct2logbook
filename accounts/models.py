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
    hold_deletion = models.BooleanField(default=False, verbose_name='Hold Deletion', help_text='Block automatic deletion for this account. Notices continue. Clearing the hold restores cleanup against existing notice deadlines.')
    deletion_hold_reason = models.CharField(max_length=300, blank=True, verbose_name='Hold Reason (Optional)')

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


class AccountDeletionPolicy(models.Model):
    """One global control for automated account deletion, independent of notices."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    pause_automatic_deletions = models.BooleanField(
        default=False, verbose_name='Pause Automatic Deletions',
        help_text='Block all automatic account deletions. Notices and reminders continue. Unpausing restores cleanup against existing notice deadlines. Manual account deletion is unaffected.',
    )

    class Meta:
        verbose_name = 'Automatic Account Deletion Controls'
        verbose_name_plural = 'Automatic Account Deletion Controls'
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name='account_deletion_policy_singleton')]

    def __str__(self):
        return 'Automatic Account Deletion Controls'


class ReleasePhase(models.Model):
    """One product phase shared by web, iOS, and Android account access."""
    phase = models.CharField(max_length=8, choices=[('alpha', 'Alpha'), ('beta', 'Beta'), ('public', 'Public')], default='beta')
    public_started_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = 'Release Phase and Beta Access'
        verbose_name_plural = 'Release Phase and Beta Access'
        constraints = [models.CheckConstraint(condition=models.Q(pk=1), name='one_release_phase')]

    def clean(self):
        from django.core.exceptions import ValidationError
        previous = type(self).objects.filter(pk=1).first()
        if previous and previous.public_started_at and self.phase != 'public':
            raise ValidationError('Public launch has already started. The original 30-day grace period is preserved.')

    def save(self, *args, **kwargs):
        from django.db import transaction
        with transaction.atomic():
            self.pk = 1
            previous = type(self).objects.select_for_update().filter(pk=1).first()
            if previous and previous.public_started_at:
                self.public_started_at = previous.public_started_at
            self.full_clean()
            launched = self.phase == 'public' and not self.public_started_at
            if launched:
                self.public_started_at = timezone.now()
            super().save(*args, **kwargs)
            if launched:
                from .early_access import queue_launch_notices
                transaction.on_commit(queue_launch_notices)

    def __str__(self):
        return self.get_phase_display()


class EarlyAccessEnrollment(models.Model):
    user = models.OneToOneField('auth.User', on_delete=models.CASCADE, related_name='early_access_enrollment')
    phase = models.CharField(max_length=5, choices=[('alpha', 'Alpha'), ('beta', 'Beta')])
    enrolled_at = models.DateTimeField(default=timezone.now)
    launch_notice_sent_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f'{self.user} — {self.get_phase_display()}'
