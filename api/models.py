import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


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


class MobilePushDevice(models.Model):
    """Opted-in endpoint bound to one revocable sign-in, never a client-supplied user."""
    session = models.OneToOneField(DeviceSession, on_delete=models.CASCADE, related_name='push_device')
    token_digest = models.CharField(max_length=64, unique=True, editable=False)
    encrypted_data = models.TextField(editable=False)
    updated_at = models.DateTimeField(auto_now=True)


class TrainingPushEvent(models.Model):
    """Durable, deduplicated event; record access is rechecked when opened or delivered."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    invitation = models.ForeignKey('signature.EndorsementInvitation', null=True, blank=True, on_delete=models.CASCADE)
    endorsement = models.ForeignKey('signature.Endorsement', null=True, blank=True, on_delete=models.CASCADE)
    event = models.CharField(max_length=12, choices=[('requested', 'Signature Requested'), ('initiated', 'Training Prepared'), ('signed', 'Training Signed')])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=(models.Q(invitation__isnull=False, endorsement__isnull=True, event__in=['requested', 'initiated']) |
                models.Q(invitation__isnull=True, endorsement__isnull=False, event='signed')), name='push_event_source'),
            models.UniqueConstraint(fields=['user', 'invitation', 'event'], name='push_invitation_recipient_unique'),
            models.UniqueConstraint(fields=['user', 'endorsement', 'event'], name='push_signed_recipient_unique'),
        ]


class TrainingPushDelivery(models.Model):
    event = models.ForeignKey(TrainingPushEvent, on_delete=models.CASCADE, related_name='deliveries')
    session = models.ForeignKey(DeviceSession, on_delete=models.CASCADE)
    status = models.CharField(max_length=12, default='pending', choices=[(x, x.title()) for x in ('pending', 'accepted', 'confirmed', 'skipped', 'failed')])
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now, db_index=True)
    ticket_id = models.CharField(max_length=100, blank=True)
    error_code = models.CharField(max_length=40, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['event', 'session'], name='push_event_session_unique')]


class MobileRelease(models.Model):
    channel = models.CharField(max_length=16, unique=True, choices=[
        ('testflight', 'iOS TestFlight'), ('app_store', 'iOS App Store'), ('google_play', 'Android Google Play'),
    ])
    version = models.CharField(max_length=24, help_text='Released version, for example 0.32.0.')
    build = models.PositiveBigIntegerField(help_text='Native build number / Android version code.')
    download_url = models.URLField(help_text='Official store or TestFlight invitation link accessible to these users.')
    available = models.BooleanField(default=False, help_text='Enable only after this build is available to ALL users on this channel. Leave disabled during review, processing, or staged rollout.')
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        from .mobile_releases import version_parts, validate_release_url
        from django.core.exceptions import ValidationError
        super().clean()
        try:
            version_parts(self.version)
        except ValueError as error:
            raise ValidationError({'version': str(error)}) from error
        if not self.build or self.build < 1:
            raise ValidationError({'build': 'Enter a positive native build number.'})
        try:
            validate_release_url(self.channel, self.download_url)
        except (ValueError, ValidationError) as error:
            raise ValidationError({'download_url': 'Use the official HTTPS download link for this channel.'}) from error

    def __str__(self):
        return f'{self.get_channel_display()} — {self.version} ({self.build})'


ANDROID_BETA_TRACKS = [('internal', 'Internal Testing'), ('closed', 'Closed Beta')]


class AndroidBetaTester(models.Model):
    email = models.EmailField()
    track = models.CharField(max_length=12, choices=ANDROID_BETA_TRACKS)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['email', 'track'], name='android_beta_tester_track_unique')]

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.email} — {self.get_track_display()}'


class AndroidBetaPublication(models.Model):
    """A confirmed Play publication, independent of the all-users update banner."""
    track = models.CharField(max_length=12, choices=ANDROID_BETA_TRACKS)
    version = models.CharField(max_length=24)
    build = models.PositiveBigIntegerField()
    download_url = models.URLField()
    published_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['track', 'build'], name='android_beta_publication_unique')]

    def clean(self):
        from .beta_emails import validate_publication
        validate_publication(self)

    def __str__(self):
        return f'{self.version} ({self.build}) — {self.get_track_display()}'


class AndroidBetaDelivery(models.Model):
    publication = models.ForeignKey(AndroidBetaPublication, on_delete=models.PROTECT)
    tester = models.ForeignKey(AndroidBetaTester, on_delete=models.PROTECT)
    recipient = models.EmailField(editable=False)
    status = models.CharField(max_length=12, default='pending', choices=[
        ('pending', 'Pending'), ('sending', 'Sending'), ('sent', 'Sent'),
        ('failed', 'Failed'), ('uncertain', 'Delivery Uncertain'), ('skipped', 'Skipped'),
    ])
    attempts = models.PositiveIntegerField(default=0)
    sent_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['publication', 'tester'], name='android_beta_delivery_unique')]


class AndroidUpdatePushDelivery(models.Model):
    publication = models.ForeignKey(AndroidBetaPublication, on_delete=models.PROTECT)
    session = models.ForeignKey(DeviceSession, on_delete=models.CASCADE)
    build = models.PositiveBigIntegerField(editable=False)
    status = models.CharField(max_length=12, default='pending', choices=[
        (value, value.title()) for value in ('pending', 'sending', 'accepted', 'confirmed', 'failed', 'uncertain', 'skipped')])
    attempts = models.PositiveSmallIntegerField(default=0)
    ticket_id = models.CharField(max_length=100, blank=True)
    token_digest = models.CharField(max_length=64, blank=True, editable=False)
    error_code = models.CharField(max_length=40, blank=True)
    next_attempt = models.DateTimeField(default=timezone.now, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['session', 'build'], name='android_update_push_device_build_unique')]


class MobileSocialChallenge(models.Model):
    """Short-lived, single-use native sign-in nonce. Never stores provider tokens."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.CharField(max_length=8, choices=[('apple', 'Apple'), ('google', 'Google')])
    audience = models.CharField(max_length=255)
    nonce_digest = models.CharField(max_length=64, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
    used_at = models.DateTimeField(null=True, blank=True)
