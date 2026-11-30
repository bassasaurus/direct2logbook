import uuid
from django.db import models
from signature_pad import SignaturePadField
from django.contrib.auth.models import User
from .encryption import encrypt_payload, decrypt_payload
from .strokes import validate_strokes
from .catalog import CHOICES


class Signature(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    # Compatibility field for records created before encrypted storage.
    signature = SignaturePadField(blank=True, null=True)
    encrypted_data = models.TextField(blank=True, default='', editable=False)

    def set_strokes(self, strokes, aspect_ratio=3):
        import math
        from django.core.exceptions import ValidationError
        if self.user_id is None:
            raise ValueError('A signature must belong to an account before encryption.')
        validate_strokes(strokes)
        if not math.isfinite(aspect_ratio) or not .5 <= aspect_ratio <= 10:
            raise ValidationError('Invalid signature proportions.')
        self.encrypted_data = encrypt_payload({'strokes': strokes, 'aspect_ratio': aspect_ratio}, self.user_id)
        self.signature = None

    @property
    def rendered_signature(self):
        if self.encrypted_data:
            data = decrypt_payload(self.encrypted_data, self.user_id)
            if 'strokes' in data:
                from .rendering import render_signature
                return render_signature(data['strokes'], data['aspect_ratio'])
            return data['image']
        return str(self.signature) if self.signature else None

    def save(self, *args, **kwargs):
        if hasattr(self, '_pending_strokes'):
            self.set_strokes(*self._pending_strokes)
            del self._pending_strokes
        # Legacy clients/admin can still submit PNG; never persist new plaintext images.
        if self.signature:
            self._meta.get_field('signature').clean(self.signature, self)
            self.encrypted_data = encrypt_payload({'image': str(self.signature)}, self.user_id)
            self.signature = None
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'signature', 'encrypted_data'}
        if self.encrypted_data and kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'signature', 'encrypted_data'}
        super().save(*args, **kwargs)


class Endorsement(models.Model):
    """A separately signed, immutable snapshot; the flight index is only a reference."""
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    flight = models.ForeignKey('flights.Flight', on_delete=models.SET_NULL, null=True, blank=True, related_name='endorsements')
    flight_index = models.PositiveBigIntegerField(null=True, blank=True)
    submission_id = models.UUIDField()
    kind = models.CharField(max_length=3, choices=CHOICES)
    completed_date = models.DateField()
    encrypted_data = models.TextField(editable=False)
    fingerprint = models.CharField(max_length=64, editable=False)
    request_fingerprint = models.CharField(max_length=64, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    supersedes = models.OneToOneField('self', null=True, blank=True, on_delete=models.RESTRICT, related_name='replacement')

    class Meta:
        ordering = ['-completed_date', '-pk']
        constraints = [models.UniqueConstraint(fields=['user', 'submission_id'], name='endorsement_user_submission_unique'),
                       models.CheckConstraint(condition=models.Q(kind__in=[key for key, _ in CHOICES]), name='endorsement_kind_valid'),
                       models.CheckConstraint(condition=models.Q(flight__isnull=True) | models.Q(flight_index__isnull=False, flight_index=models.F('flight_id')), name='endorsement_flight_index_matches')]

    def get_kind_display(self):
        from .catalog import display_label
        return display_label(self.kind)

    def save(self, *args, **kwargs):
        if self.pk:
            from django.core.exceptions import ValidationError
            raise ValidationError('Signed endorsements cannot be edited. Create a new endorsement instead.')
        super().save(*args, **kwargs)

    @property
    def signed_data(self):
        from .endorsements import digest
        from hmac import compare_digest
        from .encryption import SignatureDecryptionError
        payload = decrypt_payload(self.encrypted_data, self.user_id)['endorsement']
        if not compare_digest(digest(payload), self.fingerprint):
            raise SignatureDecryptionError('Endorsement integrity check failed.')
        return payload


class EndorsementInvalidation(models.Model):
    """An appended custody event; the original signed snapshot stays intact."""
    endorsement = models.OneToOneField(Endorsement, on_delete=models.CASCADE, related_name='invalidation')
    actor_id = models.PositiveBigIntegerField(editable=False, null=True, blank=True)
    source = models.CharField(max_length=16, default='manual', choices=[('manual', 'Record owner'), ('flight_change', 'Flight record changed'), ('instructor_void', 'Rescinded by instructor')])
    reason = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.pk:
            from django.core.exceptions import ValidationError
            raise ValidationError('Invalidation records cannot be edited.')
        super().save(*args, **kwargs)


class EndorsementDelivery(models.Model):
    endorsement = models.ForeignKey(Endorsement, on_delete=models.CASCADE, related_name='deliveries')
    recipient = models.CharField(max_length=10, choices=[('pilot', 'Pilot'), ('instructor', 'Instructor')])
    sent_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    last_attempt = models.DateTimeField(null=True, blank=True)
    failed = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['endorsement', 'recipient'], name='endorsement_recipient_unique')]


class EndorsementInvalidationDelivery(models.Model):
    """Durable, independently retryable warnings to the original signatories."""
    invalidation = models.ForeignKey(EndorsementInvalidation, on_delete=models.CASCADE, related_name='deliveries')
    recipient = models.CharField(max_length=10, choices=[('pilot', 'Pilot'), ('instructor', 'Instructor')])
    sent_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    last_attempt = models.DateTimeField(null=True, blank=True)
    failed = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['invalidation', 'recipient'], name='invalidation_recipient_unique')]


class InstructorEmailChallenge(models.Model):
    """Short-lived, single-use proof of mailbox access; never stores the code."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    submission_id = models.UUIDField()
    details_digest = models.CharField(max_length=64)
    code_hash = models.CharField(max_length=256)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)


class EndorsementInvitation(models.Model):
    flight = models.ForeignKey('flights.Flight', null=True, on_delete=models.SET_NULL, related_name='signing_invitations')
    last_sent_at = models.DateTimeField(null=True, blank=True)
    send_count = models.PositiveSmallIntegerField(default=1)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    submission_id = models.UUIDField(unique=True)
    token_digest = models.CharField(max_length=64, unique=True)
    encrypted_data = models.TextField(editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    endorsement = models.OneToOneField(Endorsement, null=True, blank=True, on_delete=models.SET_NULL)


    @property
    def endorsement_title(self):
        from .catalog import short_label
        draft = decrypt_payload(self.encrypted_data, self.user_id)['invitation']
        return short_label(draft['kind'])


class EndorsementTestingSettings(models.Model):
    """One per database; production testing does not need an environment restart."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    allow_endorsement_deletion = models.BooleanField(
        default=False, verbose_name='Allow Endorsement Deletion',
        help_text='Temporarily allow superusers to permanently delete test endorsements in Admin. Turn off when testing ends.')
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, editable=False)

    class Meta:
        verbose_name = 'Endorsement Testing'
        verbose_name_plural = 'Endorsement Testing'
        constraints = [models.CheckConstraint(condition=models.Q(pk=1), name='endorsement_testing_settings_singleton')]

    def __str__(self):
        return 'Endorsement Testing'


class EndorsementCorrectionRequest(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    endorsement = models.OneToOneField(Endorsement, null=True, blank=True, on_delete=models.CASCADE, related_name='correction_request')
    invitation = models.OneToOneField(EndorsementInvitation, null=True, blank=True, on_delete=models.CASCADE, related_name='correction_request')
    reason = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    notified_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    last_attempt = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=(models.Q(endorsement__isnull=False, invitation__isnull=True) | models.Q(endorsement__isnull=True, invitation__isnull=False)), name='correction_request_one_source')]


class EndorsementRescissionChallenge(models.Model):
    endorsement = models.ForeignKey(Endorsement, on_delete=models.CASCADE, related_name='rescission_challenges')
    token_digest = models.CharField(max_length=64, unique=True)
    reason = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)


class EndorsementLifecycle(models.Model):
    endorsement = models.OneToOneField(Endorsement, on_delete=models.CASCADE, primary_key=True, related_name='lifecycle')
    expires_on = models.DateField(null=True, blank=True, db_index=True)
    signing_timezone = models.CharField(max_length=100, default='UTC')
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    notified_at = models.DateTimeField(null=True, blank=True)
    last_attempt = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
