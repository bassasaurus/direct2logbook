from flights.instrument_categories import INSTRUMENT_CATEGORY_CHOICES
from django.db import models
from django.contrib.auth.models import User, Group
from django.utils import timezone
from datetime import date
from .reminder_integrity import reminder_conditions
from .encrypted_fields import EncryptedCharField, EncryptedDateField, EncryptedBooleanField, EncryptedJSONField


def user_directory_path(instance, filename):
    # file will be uploaded to MEDIA_ROOT/user_<id>/<filename>
    return 'user_{0}/{1}'.format(instance.user.id, filename)


class Profile(models.Model):
    class DistanceUnit(models.TextChoices):
        NM = 'nm', 'NM'
        MI = 'mi', 'mi'
        KM = 'km', 'km'

    user = models.OneToOneField(User, on_delete=models.CASCADE)
    encrypted_signature = models.TextField(blank=True, default='', editable=False)
    distance_unit = models.CharField(max_length=2, choices=DistanceUnit.choices, default=DistanceUnit.NM)
    from flights.operating_rules import FLIGHT_RULE_CHOICES
    default_operating_rule = models.CharField(max_length=3, choices=FLIGHT_RULE_CHOICES, blank=True, default='')
    setup_path = models.CharField(max_length=12, blank=True, default='', choices=[
        ('import', 'Import a Logbook'), ('balances', 'Enter Previous Aircraft Totals'),
        ('fresh', 'Start Fresh'), ('instructor', 'Use Instructor Tools'),
    ])
    setup_dismissed = models.BooleanField(default=False)
    setup_defaults_status = models.CharField(max_length=7, blank=True, default='', choices=[('saved', 'Saved'), ('skipped', 'Skipped')])
    company = models.CharField(max_length=50, default='', blank=True)
    student_pilot_certificate = models.BooleanField(default=False)
    sport_pilot_certificate = models.BooleanField(default=False)
    recreational_pilot_certificate = models.BooleanField(default=False)
    private_pilot_certificate = models.BooleanField(default=False)
    instrument_rating = models.BooleanField(default=False)
    commercial_pilot_certificate = models.BooleanField(default=False)
    atp_certificate = models.BooleanField(default=False)
    cfi_features_enabled = models.BooleanField(default=False)
    instructor_kind = models.CharField(max_length=20, default='flight_instructor', choices=[('flight_instructor', 'Flight Instructor'), ('ground_instructor', 'Ground Instructor')])
    instructor_date_type = models.CharField(max_length=4, choices=[('RE', 'Recent Experience'), ('Exp.', 'Certificate Expiration')], default='RE')
    instructor_end_date = models.DateField(null=True, blank=True)
    instructor_certificate_number = EncryptedCharField(max_length=40, blank=True, default='')
    pilot_certificate_number = EncryptedCharField(max_length=40, blank=True, default='')
    flight_instructor_certificate = models.BooleanField(default=False)
    instrument_instructor = models.BooleanField(default=False)
    multi_engine_instructor = models.BooleanField(default=False)
    ground_instructor = models.BooleanField(default=False)
    advanced_ground_instructor = models.BooleanField(default=False)
    flight_engineer = models.BooleanField(default=False)

    medical_issue_date = EncryptedDateField(default=date.today)
    first_class = EncryptedBooleanField(default=False)
    second_class = EncryptedBooleanField(default=False)
    third_class = EncryptedBooleanField(default=False)
    over_40 = EncryptedBooleanField(default=False)
    web_reminder_preferences = EncryptedJSONField(default=dict, blank=True, editable=False)
    medical_warning_dismissed_for = EncryptedDateField(null=True, blank=True, editable=False)

    free_access = models.BooleanField(default=False)
    # stripe api response fields
    customer_id = models.CharField(max_length=50, blank=True)
    subscription_id = models.CharField(max_length=50, blank=True)
    active = models.BooleanField(default=False)
    expired = models.BooleanField(default=False)
    monthly = models.BooleanField(default=False)
    yearly = models.BooleanField(default=False)
    canceled = models.BooleanField(default=False)
    trial = models.BooleanField(default=False)
    trial_expiring = models.BooleanField(default=False)
    today = timezone.now()
    end_date = models.DateField(default=None, null=True, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(
            condition=models.Q(flight_instructor_certificate=True) | models.Q(instrument_instructor=False, multi_engine_instructor=False),
            name='profile_instructor_ratings_require_cfi',
        ), models.CheckConstraint(
            condition=models.Q(ground_instructor=True) | models.Q(advanced_ground_instructor=False),
            name='profile_advanced_ground_requires_ground',
        )]

    def set_signature_strokes(self, strokes, aspect_ratio=3):
        import math
        from django.core.exceptions import ValidationError
        from endorsement.strokes import validate_strokes
        from endorsement.encryption import encrypt_payload
        if self.user_id is None:
            raise ValueError('A signature must belong to an account before encryption.')
        validate_strokes(strokes)
        if not math.isfinite(aspect_ratio) or not .5 <= aspect_ratio <= 10:
            raise ValidationError('Invalid signature proportions.')
        self.encrypted_signature = encrypt_payload({'strokes':strokes, 'aspect_ratio':aspect_ratio}, self.user_id)

    def set_signature_image(self, image):
        from signature_pad import SignaturePadField
        from endorsement.encryption import encrypt_payload
        if self.user_id is None:
            raise ValueError('A signature must belong to an account before encryption.')
        image = SignaturePadField().clean(image, self)
        self.encrypted_signature = encrypt_payload({'image':str(image)}, self.user_id)

    @property
    def rendered_signature(self):
        if not self.encrypted_signature:
            return None
        from endorsement.encryption import decrypt_payload
        from endorsement.rendering import render_signature
        data = decrypt_payload(self.encrypted_signature, self.user_id)
        return render_signature(data['strokes'], data['aspect_ratio']) if 'strokes' in data else data['image']

    def __str__(self):
        title = "{} {}".format(self.user, self.pk)
        return title


class Reminder(models.Model):
    class Kind(models.TextChoices):
        EXPIRATION = 'expiration', 'Expiration date'
        FLIGHT_REVIEW = 'flight_review', 'Flight Review'
        INSTRUCTOR_RENEWAL = 'instructor_renewal', 'Flight Instructor Renewal'
        IPC = 'ipc', 'Instrument Currency Review (IPC)'
        FLIGHT_TIME = 'flight_time', 'Total flight time'
        TIME_IN_TYPE = 'time_in_type', 'Time in Type'
        CREW_IN_TYPE = 'crew_in_type', 'Crew Position in Type'
        COMPANY_TIME = 'company_time', 'Time at Company'
        FLIGHT_CONDITION = 'flight_condition', 'Flight Conditions'
        CATEGORY_CLASS = 'category_class', 'Category / Class Time'

    class CompletionType(models.TextChoices):
        FLIGHT_REVIEW = 'flight_review', 'Flight Review'
        PROFICIENCY_CHECK = 'proficiency_check', 'Qualifying Pilot Proficiency Check'
        PRACTICAL_TEST = 'practical_test', 'Pilot Practical Test'
        CFI_PRACTICAL_TEST = 'cfi_practical_test', 'Flight Instructor Practical Test'
        WINGS = 'wings', 'Completed WINGS Phase'

    class CrewPosition(models.TextChoices):
        PIC = 'pilot_in_command', 'PIC'
        SIC = 'second_in_command', 'SIC'
        SOLO = 'solo', 'Solo'
        DUAL = 'dual', 'Dual'

    class FlightCondition(models.TextChoices):
        PIC = 'pilot_in_command', 'PIC'
        SIC = 'second_in_command', 'SIC'
        SOLO = 'solo', 'Solo'
        DUAL = 'dual', 'Dual Received'
        CFI = 'instructor', 'CFI'
        SIM = 'simulator', 'Sim'
        XC = 'cross_country', 'Cross-Country (XC)'
        NIGHT = 'night', 'Night'
        ACTUAL = 'instrument', 'Actual Instrument'
        SIMULATED = 'simulated_instrument', 'Simulated Instrument'

    from flights.aircraft_classification import CLASSIFICATION_CHOICES
    classification = models.CharField(max_length=8, choices=CLASSIFICATION_CHOICES, blank=True, default='')
    condition = models.CharField(max_length=20, choices=FlightCondition.choices, blank=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    title = models.CharField(max_length=80)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    ipc_category = models.CharField(max_length=2, choices=INSTRUMENT_CATEGORY_CHOICES, blank=True, default='')
    ipc_completed_date = models.DateField(blank=True, null=True)
    instructor_period_start = models.DateField(blank=True, null=True)
    last_qualifying_date = models.DateField(blank=True, null=True)
    completion_type = models.CharField(max_length=24, choices=CompletionType.choices, blank=True)
    due_date = models.DateField(blank=True, null=True)
    target_hours = models.DecimalField(max_digits=6, decimal_places=1, blank=True, null=True)
    aircraft = models.ForeignKey('flights.Aircraft', on_delete=models.CASCADE, blank=True, null=True)
    crew_position = models.CharField(max_length=17, choices=CrewPosition.choices, blank=True)
    company = models.CharField(max_length=50, blank=True)
    company_start_date = models.DateField(blank=True, null=True)
    company_end_date = models.DateField(blank=True, null=True)
    dismissed_key = models.CharField(max_length=48, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=condition, name=name)
                       for name, condition in reminder_conditions()] + [
            models.UniqueConstraint(fields=['user'], condition=models.Q(kind='flight_review'),
                                    name='reminder_user_flight_review_unique'),
        ]

    @property
    def is_dated(self):
        return self.kind in (self.Kind.EXPIRATION, self.Kind.FLIGHT_REVIEW, self.Kind.INSTRUCTOR_RENEWAL, self.Kind.IPC)

    def save(self, *args, **kwargs):
        if self.kind == self.Kind.IPC and self.ipc_completed_date:
            from home.flight_reviews import calendar_month_due_date
            self.due_date = calendar_month_due_date(self.ipc_completed_date, 6)
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'due_date'}
        if self.kind == self.Kind.INSTRUCTOR_RENEWAL and self.instructor_period_start:
            from home.flight_reviews import flight_review_due_date
            self.due_date = flight_review_due_date(self.instructor_period_start)
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'due_date'}
        if self.kind == self.Kind.FLIGHT_REVIEW and self.last_qualifying_date:
            from home.flight_reviews import flight_review_due_date
            self.due_date = flight_review_due_date(self.last_qualifying_date)
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'due_date'}
        return super().save(*args, **kwargs)

    def milestone_progress_label(self, current_hours):
        difference = current_hours - self.target_hours
        delta = f'{difference:+.1f}'.rstrip('0').rstrip('.') if difference else '0'
        return f'{self.milestone_label(current_hours)} | {delta}'

    def milestone_label(self, current_hours=None):
        if self.target_hours is None:
            return 'Set target hours'
        hours = f'{self.target_hours:.1f}'
        if current_hours is not None:
            target = hours.rstrip('0').rstrip('.')
            hours = f'{current_hours:.1f}/{target}'
        if self.kind == self.Kind.FLIGHT_TIME:
            if current_hours is not None:
                return f'Total {hours}'
            return f'{hours} total flight hours'
        if self.kind == self.Kind.FLIGHT_CONDITION:
            return f'{self.get_condition_display()} {hours}'
        if self.kind == self.Kind.COMPANY_TIME:
            if current_hours is not None:
                return f'{self.company} {hours}'
            return f'{hours} hours at {self.company}'
        if self.kind == self.Kind.CATEGORY_CLASS:
            return f'{self.get_classification_display()} {hours}'
        if not self.aircraft_id:
            return 'Select an aircraft type'
        position = f' {self.get_crew_position_display()}' if self.kind == self.Kind.CREW_IN_TYPE else ''
        if current_hours is not None:
            return f'{self.aircraft.aircraft_type}{position} {hours}'
        return f'{hours}{position} hours in {self.aircraft.aircraft_type}'
