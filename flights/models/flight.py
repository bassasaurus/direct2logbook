"""Flight records and per-account numbering."""
from django.db import models, transaction, router
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator, MaxValueValidator
from django.urls import reverse
from picklefield.fields import PickledObjectField
from flights.duration import MAX_FLIGHT_DURATION, DURATION_LIMIT_MESSAGE, MIN_FLIGHT_DURATION, DURATION_MIN_MESSAGE
from flights.launch_methods import LAUNCH_CHOICES
from flights.remarks import validate_remarks
from flights.local_dates import validate_flight_date
from .fields import positive_validator


class LogbookSequence(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True)
    last_flight_number = models.PositiveBigIntegerField(default=0)
    last_lesson_number = models.PositiveBigIntegerField(default=0)



class FlightQuerySet(models.QuerySet):
    def bulk_create(self, objs, *args, **kwargs):
        with transaction.atomic(using=self.db):
            return self._bulk_create_numbered(list(objs), *args, **kwargs)

    def _bulk_create_numbered(self, objs, *args, **kwargs):
        # Batch writers use the same account defaults as manual/API creation.
        from profile.models import Profile
        objs = list(objs)
        owners = {obj.user_id for obj in objs if not obj.simulator and not obj.operating_rule and obj.legacy_operating_rules is None}
        defaults = dict(Profile.objects.using(self.db).filter(user_id__in=owners).values_list('user_id', 'default_operating_rule')) if owners else {}
        for obj in objs:
            validate_flight_date(obj.date)
            if obj.simulator:
                obj.operating_rule, obj.legacy_operating_rules = '', None
            elif not obj.operating_rule and obj.legacy_operating_rules is None:
                obj.operating_rule = defaults.get(obj.user_id, '')
        from flights.indexes import reserve_numbers
        from collections import defaultdict
        groups = defaultdict(list)
        for obj in objs:
            groups[obj.user_id].append(obj)
        for owner in sorted(groups):
            for obj, number in zip(groups[owner], reserve_numbers(owner, len(groups[owner]), using=self.db)):
                obj.logbook_number = number
        return super().bulk_create(objs, *args, **kwargs)



class Flight(models.Model):
    logbook_number = models.PositiveBigIntegerField(editable=False)
    objects = FlightQuerySet.as_manager()
    from flights.operating_rules import FLIGHT_RULE_CHOICES
    operating_rule = models.CharField(max_length=3, choices=FLIGHT_RULE_CHOICES, blank=True, default='')
    # A migration-only snapshot keeps historical ambiguous/unclassified totals intact.
    legacy_operating_rules = models.JSONField(null=True, blank=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    date = models.DateField(db_index=True, validators=[validate_flight_date])
    aircraft_type = models.ForeignKey(
        'Aircraft', default=None, on_delete=models.CASCADE)
    registration = models.ForeignKey(
        'TailNumber', default=None, null=True, blank=True, on_delete=models.CASCADE)
    route = models.CharField(max_length=50, blank=True)
    launch_method = models.CharField(max_length=8, blank=True, default='', choices=LAUNCH_CHOICES)
    duration = models.DecimalField(
        decimal_places=1, max_digits=3, validators=[MinValueValidator(MIN_FLIGHT_DURATION, DURATION_MIN_MESSAGE), MaxValueValidator(MAX_FLIGHT_DURATION, DURATION_LIMIT_MESSAGE)])
    landings_day = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="Day Ldg")
    landings_night = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="Night Ldg")
    night = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True,
                              validators=[positive_validator])
    instrument = models.DecimalField(
        max_digits=6, decimal_places=1, null=True, blank=True, verbose_name="Inst", validators=[positive_validator])
    cross_country = models.BooleanField(
        default=False, blank=True, verbose_name="XCountry")
    second_in_command = models.BooleanField(
        default=False, blank=True, verbose_name="SIC")
    pilot_in_command = models.BooleanField(
        default=False, blank=True, verbose_name="PIC")
    simulated_instrument = models.DecimalField(
        max_digits=6, decimal_places=1, null=True, blank=True, verbose_name="Sim Inst", validators=[positive_validator])
    instructor = models.BooleanField(
        default=False, blank=True, verbose_name="CFI")
    dual = models.BooleanField(default=False, blank=True)
    remarks = models.CharField(max_length=500, null=True, blank=True, validators=[validate_remarks])
    simulator = models.BooleanField(
        null=True, blank=True, verbose_name="Sim")
    class DeviceType(models.TextChoices):
        FFS = 'FFS', 'FFS — Full Flight Simulator'
        FTD = 'FTD', 'FTD — Flight Training Device'
        ATD = 'ATD', 'ATD — Aviation Training Device'

    device_type = models.CharField(max_length=3, choices=DeviceType.choices, blank=True, default='')
    training_program = models.CharField(max_length=3, blank=True, default='',
        choices=[('', 'Not specified'), ('121', 'Part 121'), ('141', 'Part 141'), ('142', 'Part 142')])
    device_id = models.CharField(max_length=100, blank=True, default='', verbose_name='Device ID')
    atd_type = models.CharField(max_length=4, blank=True, default='', choices=[('BATD', 'BATD'), ('AATD', 'AATD')])
    instrument_credit_eligible = models.BooleanField(default=False)
    legacy_device_metadata = models.BooleanField(default=False, editable=False)
    solo = models.BooleanField(default=False, blank=True)
    hold = models.BooleanField(
        default=False, blank=True, verbose_name="Hold")
    intercepting_tracking = models.BooleanField(default=False, blank=True, verbose_name="Intercepting and Tracking")
    night_full_stop_count = models.PositiveIntegerField(null=True, blank=True, default=None, verbose_name='Night Full Stops')
    night_landings_full_stop = models.BooleanField(null=True, blank=True, default=None)
    route_airport_choices = models.JSONField(default=dict, blank=True, editable=False)
    route_data = PickledObjectField(null=True, blank=True)
    map_error = models.CharField(max_length=100, null=True, blank=True)
    duplicate_error = models.CharField(max_length=100, null=True, blank=True)
    app_markers = models.JSONField(default=str, blank=True)
    app_polylines = models.JSONField(default=str, blank=True)

    def clean(self):
        super().clean()
        if self.legacy_device_metadata and (not self.simulator or self.device_type or self.device_id or self.atd_type or self.instrument_credit_eligible):
            self.legacy_device_metadata = False
        from django.core.exceptions import ValidationError
        from flights.launch_methods import validate_launch_method
        errors = validate_launch_method({}, self)
        from flights.operating_rules import prepare_flight_rule
        from flights.record_validation import flight_rule_errors
        values = {'simulator': self.simulator}
        if self.operating_rule:
            values['operating_rule'] = self.operating_rule
        prepare_flight_rule(values, self, self.user if self.user_id else None)
        self.operating_rule = values.get('operating_rule', self.operating_rule)
        errors.update(flight_rule_errors(values, self))
        from flights.simulator_validation import validate_simulator_entry
        device = {name: getattr(self, name) for name in ('simulator', 'device_type', 'device_id',
            'atd_type', 'instrument_credit_eligible', 'dual', 'duration', 'simulated_instrument')}
        errors.update(validate_simulator_entry(device,
            require_device=not self.legacy_device_metadata or bool(self.device_type or self.device_id or self.atd_type),
            aircraft_category=self.aircraft_type.aircraft_category if self.aircraft_type_id else None))
        if errors:
            raise ValidationError(errors)

    class Meta:
        ordering = ['-date', 'pk']
        indexes = [
            models.Index(fields=['route', 'date', 'duration']),
        ]
        constraints = [
            models.UniqueConstraint(fields=['user', 'logbook_number'], name='flight_user_number_unique'),
            models.CheckConstraint(condition=models.Q(logbook_number__gte=1), name='flight_number_positive'),
            models.CheckConstraint(condition=(
                (models.Q(simulator=True, simulator__isnull=False) & (
                    models.Q(legacy_device_metadata=True, device_type='', device_id='', atd_type='', instrument_credit_eligible=False)
                    | (models.Q(legacy_device_metadata=False, device_type__in=['FFS','FTD','ATD'], registration__isnull=True)
                       & ~models.Q(device_id__regex=r'^\s*$')
                       & (models.Q(device_type='ATD', atd_type__in=['BATD','AATD'])
                          | models.Q(device_type__in=['FFS','FTD'], atd_type='')))))
                | (~models.Q(simulator=True, simulator__isnull=False) & models.Q(
                    legacy_device_metadata=False, device_type='', device_id='', atd_type='', instrument_credit_eligible=False))),
                name='flight_device_metadata_complete'),
            models.CheckConstraint(condition=(models.Q(instrument_credit_eligible=False) | models.Q(
                simulator=True, simulator__isnull=False, dual=True, simulated_instrument__isnull=False,
                simulated_instrument__gt=0, legacy_device_metadata=False)), name='flight_device_credit_complete'),
            models.CheckConstraint(condition=~models.Q(simulator=True, simulator__isnull=False) | models.Q(cross_country=False),
                name='flight_device_no_xc'),
            models.CheckConstraint(condition=(models.Q(simulator=True, simulator__isnull=False) | models.Q(instrument__isnull=True) | models.Q(simulated_instrument__isnull=True) | models.Q(duration__gte=models.F('instrument') + models.F('simulated_instrument'))), name='flight_aircraft_instrument_total_valid'),
            models.CheckConstraint(condition=models.Q(instrument__isnull=True) | models.Q(instrument__lte=models.F('duration')), name='flight_actual_instrument_within_duration'),
            models.CheckConstraint(condition=models.Q(simulated_instrument__isnull=True) | models.Q(simulated_instrument__lte=models.F('duration')), name='flight_sim_instrument_within_duration'),
            models.CheckConstraint(condition=models.Q(duration__isnull=False, duration__gte=MIN_FLIGHT_DURATION, duration__lte=MAX_FLIGHT_DURATION), name='flight_duration_valid'),
            models.CheckConstraint(condition=models.Q(operating_rule__in=['', '91', '121', '125', '135', '137']), name='flight_operating_rule_valid'),
            models.CheckConstraint(condition=(models.Q(simulator=True, simulator__isnull=False, operating_rule='') | (~models.Q(simulator=True, simulator__isnull=False) & (~models.Q(operating_rule='') | models.Q(legacy_operating_rules__isnull=False)))), name='flight_operating_rule_required'),
            models.CheckConstraint(condition=models.Q(night_full_stop_count__isnull=True) | models.Q(night_full_stop_count=0) | (models.Q(landings_night__isnull=False, night__isnull=False, night__gt=0, night_full_stop_count__lte=models.F('landings_night'))), name='flight_night_full_stops_valid'),
            models.CheckConstraint(condition=models.Q(simulator=True, simulator__isnull=False) | ~models.Q(route__regex=r'^\s*$'), name='flight_route_nonempty'),
            models.CheckConstraint(condition=models.Q(simulator=True, simulator__isnull=False) | models.Q(registration__isnull=False), name='flight_registration_required'),
            models.CheckConstraint(condition=models.Q(training_program__in=['', '121', '141', '142']), name='flight_training_program_valid'),
            models.CheckConstraint(condition=models.Q(training_program='') | models.Q(simulator=True, simulator__isnull=False), name='flight_training_program_sim_only'),
            models.CheckConstraint(condition=models.Q(device_type__in=['', 'FFS', 'FTD', 'ATD']), name='flight_device_type_valid'),
            models.CheckConstraint(condition=models.Q(launch_method__in=['', 'AEROTOW', 'GROUND', 'SELF']), name='flight_launch_method_valid'),
            models.CheckConstraint(condition=(
                (models.Q(duration__gte=0) | models.Q(duration__isnull=True))
                & (models.Q(night__gte=0) | models.Q(night__isnull=True))
                & (models.Q(instrument__gte=0) | models.Q(instrument__isnull=True))
                & (models.Q(simulated_instrument__gte=0) | models.Q(simulated_instrument__isnull=True))
            ), name='flight_hours_nonnegative'),
        ]

    def save(self, *args, **kwargs):
        using = kwargs.get('using') or router.db_for_write(type(self), instance=self)
        with transaction.atomic(using=using):
            if self._state.adding or self.pk is None:
                from flights.indexes import reserve_numbers
                self.logbook_number = next(iter(reserve_numbers(self.user_id, using=using)))
            return self._save_record(*args, **kwargs)

    @property
    def has_signed_lesson(self):
        if hasattr(self, '_signed_lesson'):
            return self._signed_lesson
        return self.endorsements.filter(kind='LES', invalidation__isnull=True, replacement__isnull=True).exists()

    @property
    def lesson_required(self):
        return bool(self.dual and not self.has_signed_lesson)

    @has_signed_lesson.setter
    def has_signed_lesson(self, value):
        # The list view supplies an Exists annotation without per-row queries.
        self._signed_lesson = value

    def _save_record(self, *args, **kwargs):
        if kwargs.get('update_fields') is None or 'date' in kwargs['update_fields']:
            from django.core.exceptions import ValidationError
            try:
                validate_flight_date(self.date)
            except ValidationError as error:
                raise ValidationError({'date': error.messages}) from error
        if self.legacy_device_metadata and (not self.simulator or self.device_type or self.device_id or self.atd_type or self.instrument_credit_eligible):
            self.legacy_device_metadata = False
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'legacy_device_metadata'}
        from flights.operating_rules import prepare_flight_rule
        previous_rule, previous_legacy = self.operating_rule, self.legacy_operating_rules
        values = {'simulator': self.simulator}
        if self.operating_rule:
            values['operating_rule'] = self.operating_rule
        prepare_flight_rule(values, self, self.user if self.user_id else None)
        self.operating_rule = values.get('operating_rule', self.operating_rule)
        if self.operating_rule or self.simulator:
            self.legacy_operating_rules = None
        if kwargs.get('update_fields') is not None and (previous_rule != self.operating_rule or previous_legacy != self.legacy_operating_rules):
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'operating_rule', 'legacy_operating_rules'}
        from flights.route_normalization import normalize_route
        if kwargs.get('update_fields') is None or 'remarks' in kwargs['update_fields']:
            from django.core.exceptions import ValidationError
            try:
                validate_remarks(self.remarks)
            except ValidationError as exc:
                raise ValidationError({'remarks': exc.messages}) from exc
        if kwargs.get('update_fields') is None or 'route' in kwargs['update_fields']:
            original_route = self.route
            self.route = normalize_route(self.route)
            if self.route != original_route and isinstance(self.route_airport_choices, dict) and self.route_airport_choices.get('route') == original_route:
                self.route_airport_choices = {**self.route_airport_choices, 'route': self.route}
                if kwargs.get('update_fields') is not None:
                    kwargs['update_fields'] = set(kwargs['update_fields']) | {'route_airport_choices'}
        if not isinstance(self.route_airport_choices, dict):
            self.route_airport_choices = {}
        if self.route_airport_choices and self.route_airport_choices.get('route') != self.route:
            self.route_airport_choices = {}
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'route_airport_choices'}
        return super().save(*args, **kwargs)

    @property
    def distance_nm(self):
        from flights.mileage import route_distance_nm
        return route_distance_nm(self)

    @property
    def validation_errors(self):
        from flights.error_checks import flight_error_messages
        return flight_error_messages(self)

    @property
    def has_errors(self):
        return bool(self.validation_errors)

    def get_absolute_url(self):
        return reverse('flight_detail', kwargs={'pk': self.pk})

    def __str__(self):
        from logbook.date_formats import display_date
        return "{} | {}".format(display_date(self.date), self.route)
