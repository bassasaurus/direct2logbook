from django.db import models
from signature_pad import SignaturePadField
from django.contrib.auth.models import User
from .encryption import encrypt_payload, decrypt_payload
from .strokes import validate_strokes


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
    flight = models.ForeignKey('flights.Flight', on_delete=models.SET_NULL, null=True, related_name='endorsements')
    flight_index = models.PositiveBigIntegerField()
    submission_id = models.UUIDField()
    kind = models.CharField(max_length=3, choices=[('BFR', 'Flight Review (BFR)'), ('IPC', 'IPC')])
    completed_date = models.DateField()
    encrypted_data = models.TextField(editable=False)
    fingerprint = models.CharField(max_length=64, editable=False)
    request_fingerprint = models.CharField(max_length=64, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-completed_date', '-pk']
        constraints = [models.UniqueConstraint(fields=['user', 'submission_id'], name='endorsement_user_submission_unique'),
                       models.CheckConstraint(condition=models.Q(kind__in=['BFR', 'IPC']), name='endorsement_kind_valid')]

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


class EndorsementDelivery(models.Model):
    endorsement = models.ForeignKey(Endorsement, on_delete=models.CASCADE, related_name='deliveries')
    recipient = models.CharField(max_length=10, choices=[('pilot', 'Pilot'), ('instructor', 'Instructor')])
    sent_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    last_attempt = models.DateTimeField(null=True, blank=True)
    failed = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['endorsement', 'recipient'], name='endorsement_recipient_unique')]
