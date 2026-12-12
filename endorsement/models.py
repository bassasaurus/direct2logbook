import uuid
from django.db import models, transaction, router
from django.contrib.auth.models import User
from .encryption import encrypt_payload, decrypt_payload
from .catalog import CHOICES


class Endorsement(models.Model):
    """A separately signed, immutable snapshot; the flight index is only a reference."""
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    encryption_owner_id = models.PositiveBigIntegerField(editable=False)
    student_linked = models.BooleanField(default=False,editable=False)
    instructor_linked = models.BooleanField(default=False,editable=False)
    student_user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='received_training_records', editable=False)
    instructor_user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='issued_training_records', editable=False)
    flight = models.ForeignKey('flights.Flight', on_delete=models.SET_NULL, null=True, blank=True, related_name='endorsements')
    flight_index = models.PositiveBigIntegerField(null=True, blank=True)
    lesson_number = models.PositiveBigIntegerField(null=True, blank=True, editable=False)
    flight_number = models.PositiveBigIntegerField(null=True, blank=True, editable=False)
    submission_id = models.UUIDField()
    kind = models.CharField(max_length=3, choices=CHOICES)
    completed_date = models.DateField()
    issuing_instructor = models.BooleanField(default=False, editable=False)
    encrypted_data = models.TextField(editable=False)
    fingerprint = models.CharField(max_length=64, editable=False)
    request_fingerprint = models.CharField(max_length=64, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    supersedes = models.OneToOneField('self', null=True, blank=True, on_delete=models.RESTRICT, related_name='replacement')

    class Meta:
        ordering = ['-completed_date', '-pk']
        constraints = [models.UniqueConstraint(fields=['user', 'lesson_number'], name='lesson_user_number_unique'),
                       models.CheckConstraint(condition=(models.Q(kind='LES', lesson_number__gte=1, lesson_number__isnull=False) | (~models.Q(kind='LES') & models.Q(lesson_number__isnull=True))), name='lesson_number_required'),
                       models.UniqueConstraint(fields=['user', 'submission_id'], name='endorsement_user_submission_unique'),
                       models.CheckConstraint(condition=models.Q(kind__in=[key for key, _ in CHOICES]), name='endorsement_kind_valid'),
                       models.CheckConstraint(condition=models.Q(flight__isnull=True) | models.Q(flight_index__isnull=False, flight_index=models.F('flight_id')), name='endorsement_flight_index_matches')]

    def get_kind_display(self):
        from .catalog import display_label
        return display_label(self.kind)

    @property
    def display_title(self):
        from .record_names import training_record_title
        return training_record_title(self.flight_number) if self.kind == 'LES' else self.get_kind_display()

    @property
    def is_test_endorsement(self):
        from .catalog import CATALOG
        return self.kind == 'A03' or CATALOG.get(self.kind, {}).get('group') in ('knowledge', 'practical')

    @property
    def reference_label(self):
        from .catalog import faa_designator
        from logbook.date_formats import display_date
        document = self.signed_data['document']
        return f"{faa_designator(self.kind)} {display_date(self.completed_date)} {document['pilot_name']}"

    def save(self, *args, **kwargs):
        if self.pk:
            from django.core.exceptions import ValidationError
            raise ValidationError('Signed endorsements cannot be edited. Create a new endorsement instead.')
        if not self.student_user_id and not self.issuing_instructor:
            self.student_user_id=self.user_id
        if not self.instructor_user_id and self.issuing_instructor:
            self.instructor_user_id=self.user_id
        self.student_linked=bool(self.student_user_id)
        self.instructor_linked=bool(self.instructor_user_id)
        if not self.encryption_owner_id:
            self.encryption_owner_id = self.user_id
        using = kwargs.get('using') or router.db_for_write(type(self), instance=self)
        with transaction.atomic(using=using):
            if self.kind == 'LES':
                from flights.indexes import reserve_numbers
                self.lesson_number = next(iter(reserve_numbers(self.user_id, lessons=True, using=using)))
            if self.flight_id:
                self.flight_number = self.flight.logbook_number
            super().save(*args, **kwargs)

    @property
    def signed_data(self):
        from .endorsements import digest
        from hmac import compare_digest
        from .encryption import SignatureDecryptionError
        payload = decrypt_payload(self.encrypted_data, self.encryption_owner_id)['endorsement']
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
    requested_copy = models.BooleanField(default=False,editable=False)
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
    student_linked = models.BooleanField(default=False,editable=False)
    instructor_linked = models.BooleanField(default=False,editable=False)
    student_user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='received_training_invitations', editable=False)
    instructor_user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='issued_training_invitations', editable=False)
    issuing_instructor = models.BooleanField(default=False, editable=False)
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
    def account_signing(self):
        return decrypt_payload(self.encrypted_data, self.user_id)['invitation'].get('_signing_method') == 'account'

    @property
    def endorsement_title(self):
        from .catalog import short_label
        draft = decrypt_payload(self.encrypted_data, self.user_id)['invitation']
        from .record_names import training_record_title
        return training_record_title(self.flight.logbook_number if self.flight_id else None) if draft['kind'] == 'LES' else short_label(draft['kind'])


class EndorsementInvitationDelivery(models.Model):
    """Encrypted signing email, committed with its request and retried independently."""
    invitation = models.ForeignKey(EndorsementInvitation, on_delete=models.CASCADE, related_name='email_deliveries')
    token_digest = models.CharField(max_length=64, editable=False)
    encrypted_data = models.TextField(editable=False)
    resent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    sent_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    last_attempt = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    failed = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['invitation', 'token_digest'], name='invitation_delivery_token_unique'),
            models.UniqueConstraint(fields=['invitation'],
                condition=models.Q(sent_at__isnull=True, cancelled_at__isnull=True),
                name='invitation_one_pending_delivery'),
        ]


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


class InstructorTestResult(models.Model):
    class Outcome(models.TextChoices):
        PENDING = 'pending', 'Pending'
        PASSED = 'passed', 'Passed'
        FAILED = 'failed', 'Failed'
        DISCONTINUED = 'discontinued', 'Discontinued'

    endorsement = models.OneToOneField(Endorsement, on_delete=models.CASCADE, related_name='test_result')
    outcome = models.CharField(max_length=12, choices=Outcome.choices, default=Outcome.PENDING)
    test_date = models.DateField(null=True, blank=True)
    first_attempt = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(outcome='pending') | models.Q(test_date__isnull=False), name='instructor_test_result_date_required')]


class InstructorTestResultEvent(models.Model):
    record = models.ForeignKey(InstructorTestResult, on_delete=models.CASCADE, related_name='history')
    outcome = models.CharField(max_length=12, choices=InstructorTestResult.Outcome.choices)
    test_date = models.DateField(null=True, blank=True)
    first_attempt = models.BooleanField(default=False)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-recorded_at', '-pk']


from .certificate_requirements import PROGRESS_CATEGORIES, MANUAL_CHOICES
from flights.aircraft_classification import CLASS_CHOICES


class CertificateRequirementCompletion(models.Model):
    """Pilot-confirmed progress; separate from signed endorsements and flight data."""
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    aircraft_category = models.CharField(max_length=30, choices=PROGRESS_CATEGORIES)
    aircraft_class = models.CharField(max_length=30, choices=CLASS_CHOICES, blank=True, default='')
    pathway = models.CharField(max_length=20, choices=(('standard', 'Standard'), ('experienced', 'Prior Heavier-Than-Air Experience'), ('heated', 'Airborne Heater'), ('gas', 'Gas Balloon')), blank=True, default='')
    requirement = models.CharField(max_length=80, choices=MANUAL_CHOICES)
    completed_on = models.DateField()
    recorded_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','aircraft_category','aircraft_class','pathway','requirement'], name='certificate_requirement_scope_unique')]
        verbose_name = 'Certificate Requirement Completion'
        verbose_name_plural = 'Certificate Requirement Completions'


class GroundTrainingRecord(models.Model):
    """Ground hours only; subjects and identities live in the encrypted signed snapshot."""
    endorsement = models.OneToOneField(Endorsement, primary_key=True, on_delete=models.CASCADE,
        related_name='ground_training_record', limit_choices_to={'kind': 'GND'})
    duration = models.DecimalField(max_digits=4, decimal_places=1)

    class Meta:
        verbose_name = 'Ground Training Record'
        verbose_name_plural = 'Ground Training Records'
        constraints = [models.CheckConstraint(condition=models.Q(duration__gt=0, duration__lte=60),
            name='ground_training_duration_valid')]

    def save(self, *args, **kwargs):
        from django.core.exceptions import ValidationError
        if not self._state.adding:
            raise ValidationError('Signed ground training cannot be edited. Create a replacement.')
        if self.endorsement.kind != 'GND' or self.endorsement.flight_id:
            raise ValidationError('Use a separate signed ground training record.')
        if str(self.duration) != self.endorsement.signed_data['document']['details']['detail_2']:
            from decimal import Decimal
            if Decimal(str(self.duration)) != Decimal(self.endorsement.signed_data['document']['details']['detail_2']):
                raise ValidationError('Duration must match the signed ground training.')
        super().save(*args, **kwargs)


class TrainingNotification(models.Model):
    """Durable student notices; recipient addresses remain in encrypted source documents."""
    invitation = models.ForeignKey(EndorsementInvitation,null=True,blank=True,on_delete=models.CASCADE,related_name='student_notifications')
    endorsement = models.ForeignKey(Endorsement,null=True,blank=True,on_delete=models.CASCADE,related_name='student_notifications')
    event = models.CharField(max_length=12,choices=[('initiated','Initiated'),('signed','Signed')])
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True,blank=True)
    last_attempt = models.DateTimeField(null=True,blank=True)
    attempts = models.PositiveIntegerField(default=0)
    failed = models.BooleanField(default=False)

    class Meta:
        constraints=[
            models.CheckConstraint(condition=(models.Q(event='initiated',invitation__isnull=False,endorsement__isnull=True)|models.Q(event='signed',invitation__isnull=True,endorsement__isnull=False)),name='training_notice_source'),
            models.UniqueConstraint(fields=['invitation','event'],name='training_invitation_notice_unique'),
            models.UniqueConstraint(fields=['endorsement','event'],name='training_signed_notice_unique')]


class TrainingParticipantReconciliation(models.Model):
    """Durable request to link training after email ownership is verified."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True)
    requested_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)
    last_attempt = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
