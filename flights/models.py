
from django.db import models, transaction, router
from django.contrib.postgres.indexes import GinIndex
from django.db.models.fields.json import KeyTransform
from flights.airport_identifiers import ROUTABLE_CODE_KINDS, validate_identifiers
from django.db.models.functions import Lower, Coalesce
from decimal import Decimal
from django.urls import reverse

from django.contrib.auth.models import User

from picklefield.fields import PickledObjectField

from django.core.validators import MinValueValidator, MaxValueValidator, RegexValidator
from flights.duration import MAX_FLIGHT_DURATION, DURATION_LIMIT_MESSAGE, MIN_FLIGHT_DURATION, DURATION_MIN_MESSAGE
from flights.aircraft_classification import CATEGORY_CHOICES, CLASS_CHOICES
from flights.launch_methods import LAUNCH_CHOICES
from flights.remarks import validate_remarks
from flights.local_dates import validate_flight_date


BOOL_CHOICES = ((True, 'Yes'), (False, 'No', None, ''))

positive_validator = MinValueValidator(0, "Must be a positive number > 0.1")

route_match = r'((?:[A-Z]{3,4}\-?)+)'
route_validator = RegexValidator(
    route_match, "Must be UPPERCASE in a combination of ATA-ICAO")


def user_directory_path(instance, filename):
    # file will be uploaded to MEDIA_ROOT/user_<id>/<filename>
    return 'user_{0}/{1}'.format(instance.user.id, filename)

# FAA data from http://www.faa.gov/airports/airport_safety/airportdata_5010/menu/nfdcfacilitiesexport.cfm?Region=&District=&State=&County=&City=&Use=PU&Certification=


class MapData(models.Model):
    name = models.CharField(max_length=500, default='')
    city = models.CharField(db_index=True, max_length=500, default='')
    state = models.CharField(db_index=True, max_length=500, default='')
    country = models.CharField(db_index=True, max_length=500, default='')
    iata = models.CharField(db_index=True, max_length=4, default='')
    icao = models.CharField(db_index=True, max_length=4, default='')
    latitude = models.FloatField(null=True, blank=True, default=0)
    longitude = models.FloatField(null=True, blank=True, default=0)
    elevation = models.IntegerField(null=True, blank=True, default=0)

    identifiers = models.JSONField(default=dict, blank=True, validators=[validate_identifiers],
        help_text='Typed airport identifiers, grouped as ICAO, IATA, FAA, GPS, local, or legacy code lists.')

    ourairports_id = models.PositiveIntegerField(null=True, blank=True, unique=True, editable=False)
    ourairports_ident = models.CharField(max_length=40, blank=True, default='', editable=False)
    airport_type = models.CharField(max_length=30, blank=True, default='', editable=False)
    has_control_tower = models.BooleanField(null=True, blank=True, default=None, editable=False,
        verbose_name='Control Tower', help_text='Yes, No, or Unknown from airport reference data; does not establish operating hours or historical status.')
    control_tower_source = models.CharField(max_length=32, blank=True, default='', editable=False)
    control_tower_effective_date = models.DateField(null=True, blank=True, editable=False)
    control_tower_source_modified_at = models.DateTimeField(null=True, blank=True, editable=False)
    control_tower_checked_at = models.DateTimeField(null=True, blank=True, editable=False)

    def clean(self):
        super().clean()
        from django.core.exceptions import ValidationError
        try:
            validate_identifiers(self.identifiers)
        except ValidationError as error:
            raise ValidationError({'identifiers': error.messages})

    class Meta:
        ordering = ['city', 'state', 'country']
        verbose_name_plural = "Map Data"
        indexes = [
            models.Index(fields=['iata']),
            models.Index(fields=['icao']),
            *[GinIndex(KeyTransform(kind, 'identifiers'), name=f'mapdata_{kind}_codes_gin')
              for kind in ROUTABLE_CODE_KINDS],
        ]



class AircraftTotal(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    aircraft_type = models.CharField(max_length=15)
    total_time = models.DecimalField(
        decimal_places=1, max_digits=6, null=False, blank=True, default=0, verbose_name="Time")
    pilot_in_command = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="PIC")
    second_in_command = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="SIC")
    cross_country = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="XC")
    instructor = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="CFI")
    dual = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)
    solo = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)
    instrument = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="Inst")
    night = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)
    simulated_instrument = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="Sim Inst")
    simulator = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="Sim")
    landings_day = models.PositiveIntegerField(
        null=True, blank=True, default=0, verbose_name="Day Ldg")
    landings_night = models.PositiveIntegerField(
        null=True, blank=True, default=0, verbose_name="Night Ldg")
    last_flown = models.DateField(db_index=True, null=True, blank=True)
    last_30 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='30')
    last_60 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='60')
    last_90 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='90')
    last_180 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='6mo')
    last_yr = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='12mo')
    last_2yr = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='24')
    ytd = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='YDT')

    rolling_as_of = models.DateField(null=True, blank=True, editable=False, verbose_name='Rolling Totals As Of')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'aircraft_type'], name='stat_user_aircraft_unique')]
        verbose_name = 'Aircraft Total'
        verbose_name_plural = 'Aircraft Totals'
        ordering = ['user', '-last_flown']

    def __str__(self):
        title = str(self.aircraft_type)
        return title


class AllTotal(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    total = models.CharField(max_length=20, default='')
    total_time = models.DecimalField(
        decimal_places=1, max_digits=6, db_index=True, null=True, blank=True, default=0, verbose_name="Time")
    pilot_in_command = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="PIC")
    second_in_command = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="SIC")
    cross_country = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="XC")
    instructor = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="CFI")
    dual = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)
    solo = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)
    instrument = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="Inst")
    night = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)
    simulated_instrument = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="Sim Inst")
    simulator = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="Sim")
    landings_day = models.PositiveIntegerField(
        null=True, blank=True, default=0, verbose_name="Day Ldg")
    landings_night = models.PositiveIntegerField(
        null=True, blank=True, default=0, verbose_name="Night Ldg")
    landings_total = models.PositiveIntegerField(
        null=True, blank=True, default=0, verbose_name="Total Ldg")
    last_flown = models.DateField(null=True, blank=True)
    last_30 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='30')
    last_60 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='60')
    last_90 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='90')
    last_180 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='6mo')
    last_yr = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='12mo')
    last_2yr = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='24')
    ytd = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='YDT')

    rolling_as_of = models.DateField(null=True, blank=True, editable=False, verbose_name='Rolling Totals As Of')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'total'], name='total_user_category_unique')]
        verbose_name = 'All Total'
        verbose_name_plural = 'All Totals'
        ordering = ['user', '-total_time']

    def __str__(self):
        title = str(self.total) + ' ' + str(self.total_time)
        return title


class Power(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    role = models.CharField(db_index=True, max_length=5, default='')
    turbine = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)
    piston = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)
    electric = models.DecimalField(decimal_places=1, max_digits=6, null=True, blank=True, default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'role'], name='power_user_role_unique')]
        verbose_name_plural = "Power"
        ordering = ['user', '-role']

    def __str__(self):
        title = str(self.role)
        return title


class Regs(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    reg_type = models.CharField(db_index=True, max_length=5, default='')
    pilot_in_command = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="PIC")
    second_in_command = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="SIC")

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'reg_type'], name='regs_user_type_unique')]
        verbose_name_plural = "Regs"
        ordering = ['user']

    def __str__(self):
        title = str(self.reg_type)
        return title


class AircraftAttributeTotal(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    attribute = models.CharField(max_length=30, default='')
    total = models.DecimalField(
        decimal_places=1, max_digits=6, db_index=True, null=True, blank=True, default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'attribute'], name='aircraft_attribute_user_kind_unique')]
        ordering = ['user', '-total']

    def __str__(self):
        title = str(self.attribute) + ' ' + str(self.total)
        return title


class Weight(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    weight = models.CharField(max_length=20, default='')
    total = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'weight'], name='weight_user_category_unique')]
        verbose_name_plural = "Weight"
        ordering = ['user']

    def __str__(self):
        title = str(self.weight) + ' ' + str(self.total)
        return title


class Aircraft(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    aircraft_type = models.CharField(db_index=True, max_length=15)
    is_default = models.BooleanField(default=False)
    default_crew_role = models.CharField(max_length=3, blank=True, default='',
        choices=[('PIC', 'PIC'), ('SIC', 'SIC')])
    default_cross_country = models.BooleanField(default=False)
    turbine = models.BooleanField(default=False)
    piston = models.BooleanField(default=False)
    electric = models.BooleanField(default=False)
    self_launch_capable = models.BooleanField(default=False)
    requires_type = models.BooleanField(default=False)
    tailwheel = models.BooleanField(default=False)
    # Retired UI choice; retain historical aircraft flags and summary reconciliation.
    simple = models.BooleanField(default=False)
    compleks = models.BooleanField(default=False, verbose_name='Complex')
    high_performance = models.BooleanField(default=False)

    aircraft_category = models.CharField(
        max_length=30, choices=CATEGORY_CHOICES, verbose_name="Aircraft Category", default='')
    aircraft_class = models.CharField(
        max_length=30, choices=CLASS_CHOICES, verbose_name="Aircraft Class", default='', blank=True)

    superr = models.BooleanField(default=False, verbose_name='Super')
    heavy = models.BooleanField(default=False, verbose_name='Heavy ≥300,000 lbs')
    large = models.BooleanField(
        default=False, verbose_name='Large >41,000 and <300,000 lbs')
    small = models.BooleanField(default=False, verbose_name='Small ≤41,000 lbs')
    # file will be uploaded to MEDIA_ROOT/aircraft
    image = models.FileField(upload_to='aircraft/',
                             default=None, null=True, blank=True)

    class Meta:
        ordering = ['user', 'aircraft_type']
        verbose_name_plural = "Aircraft"
        constraints = [
            models.CheckConstraint(condition=models.Q(default_crew_role__in=['', 'PIC', 'SIC']),
                                   name='aircraft_default_crew_role_valid'),
            models.UniqueConstraint(fields=['user'], condition=models.Q(is_default=True),
                                    name='one_default_aircraft_per_user'),
            models.UniqueConstraint(Lower('aircraft_type'), 'user', name='aircraft_user_type_ci_unique'),
            models.UniqueConstraint(fields=['user', 'id'], name='aircraft_owner_id_unique'),
            models.CheckConstraint(condition=~models.Q(aircraft_type__regex=r'^\s*$'),
                                   name='aircraft_type_nonempty'),
        ]

    def save(self, *args, **kwargs):
        using = kwargs.get('using') or router.db_for_write(type(self), instance=self)
        with transaction.atomic(using=using):
            return super().save(*args, **kwargs)

    def __str__(self):
        aircraft_type = str(self.aircraft_type)
        return aircraft_type

    @property
    def class_display(self):
        from flights.aircraft_classification import class_display
        return class_display(self.aircraft_category, self.aircraft_class)

    @property
    def engine_type_required(self):
        from flights.aircraft_characteristics import engine_required
        return engine_required(self.aircraft_category, self.aircraft_class)

    @property
    def class_required(self):
        from flights.aircraft_classification import class_required
        return class_required(self.aircraft_category)

    def can_delete(self):
        return not (
            TailNumber.objects.filter(aircraft=self).exists()
            or Flight.objects.filter(aircraft_type=self).exists()
            or Imported.objects.filter(aircraft_type=self).exists()
        )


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
        from .indexes import reserve_numbers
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
                from .indexes import reserve_numbers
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


class TailNumber(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    registration = models.CharField(db_index=True, max_length=10)
    aircraft = models.ForeignKey(
        'Aircraft', on_delete=models.CASCADE, default=None)
    # Deprecated compatibility snapshots: never used as preferences or flight classifications.
    # Keep until older mobile revision hashes and queued tail edits are retired.
    is_121 = models.BooleanField(null=True, blank=True)
    is_135 = models.BooleanField(null=True, blank=True)
    is_91 = models.BooleanField(null=True, blank=True)
    is_125 = models.BooleanField(default=False, blank=True)
    is_137 = models.BooleanField(default=False, blank=True)

    class Meta:
        verbose_name_plural = "Tailnumbers"
        ordering = ['user', 'aircraft', 'registration']
        constraints = [
            models.UniqueConstraint(Lower('registration'), 'user', name='tailnumber_user_reg_ci_unique'),
            models.UniqueConstraint(fields=['user', 'id'], name='tailnumber_owner_id_unique'),
            models.UniqueConstraint(fields=['id', 'aircraft'], name='tailnumber_id_aircraft_unique'),
            models.CheckConstraint(condition=~models.Q(registration__regex=r'^\s*$'),
                                   name='tailnumber_reg_nonempty'),
        ]

    def __str__(self):
        registration = str(self.registration)
        return registration

    @property
    def operating_rules_display(self):
        from flights.operating_rules import OPERATING_RULE_CHOICES
        return ' / '.join(label for field, label in OPERATING_RULE_CHOICES if getattr(self, field))

    def get_absolute_url(self):
        return reverse('tailnumber_detail', kwargs={'pk': self.pk})

    def can_delete(self):
        return not Flight.objects.filter(registration=self).exists()


class Approach(models.Model):

    from flights.approach_choices import ALL_APPROACH_CHOICES
    APPR_CHOICES = ALL_APPROACH_CHOICES

    flight_object = models.ForeignKey(
        'Flight', default=None, null=True, blank=True, verbose_name="Flight", on_delete=models.CASCADE)
    approach_type = models.CharField(
        max_length=15, choices=APPR_CHOICES, verbose_name="Approach Type")
    number = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1, "Use a positive whole number.")], verbose_name="Number")

    airport = models.CharField(max_length=10, blank=True, default='')
    runway = models.CharField(max_length=3, blank=True, default='')

    class Meta:
        verbose_name_plural = "Approaches"
        ordering = ['approach_type']
        constraints = [models.CheckConstraint(
            condition=models.Q(number__isnull=True) | models.Q(number__gte=1),
            name='approach_count_positive_or_unknown')]


    def save(self, *args, **kwargs):
        from flights.approach_locations import normalize_runway, route_airports
        from django.core.exceptions import ValidationError
        self.runway = normalize_runway(self.runway)
        self.airport = (self.airport or '').strip().upper()
        if self.airport and (not self.flight_object_id or self.airport not in route_airports(self.flight_object.route)):
            raise ValidationError({'airport': 'Choose an airport from the route.'})
        return super().save(*args, **kwargs)

    def __str__(self):
        return str(self.approach_type)


class Holding(models.Model):

    flight_object = models.ForeignKey(
        'Flight', default=None, null=True, blank=True, verbose_name="Flight", on_delete=models.CASCADE)
    hold = models.BooleanField(blank=True, default=False)



class Imported(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    aircraft_type = models.ForeignKey(Aircraft, on_delete=models.CASCADE)
    balance_through = models.DateField(null=True, blank=True, verbose_name='Totals Through')
    is_121 = models.BooleanField(null=True, blank=True)
    is_135 = models.BooleanField(null=True, blank=True)
    is_91 = models.BooleanField(null=True, blank=True)
    is_125 = models.BooleanField(default=False, blank=True)
    is_137 = models.BooleanField(default=False, blank=True)
    total_time = models.DecimalField(
        decimal_places=1, max_digits=6, db_index=True, null=True, blank=False, default=0, verbose_name="Total Time")
    pilot_in_command = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="PIC")
    second_in_command = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="SIC")
    cross_country = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="XC")
    instructor = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="CFI")
    dual = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)
    solo = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)
    instrument = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="Inst")
    night = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0)
    simulated_instrument = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="Sim Inst")
    simulator = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, default=0, verbose_name="Sim")
    landings_day = models.PositiveIntegerField(
        null=True, blank=True, default=0, verbose_name="Day Ldg")
    landings_night = models.PositiveIntegerField(
        null=True, blank=True, default=0, verbose_name="Night Ldg")
    landings_total = models.PositiveIntegerField(
        null=True, blank=True, default=0, verbose_name="Total Ldg")
    last_flown = models.DateField(null=True, blank=True)
    last_30 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='30')
    last_60 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='60')
    last_90 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='90')
    last_180 = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='6mo')
    last_yr = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='12mo')
    last_2yr = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='24')
    ytd = models.DecimalField(
        decimal_places=1, max_digits=6, null=True, blank=True, verbose_name='YTD')

    class Meta:
        verbose_name = 'Previous Aircraft Totals'
        verbose_name_plural = 'Previous Aircraft Totals'
        constraints = [models.CheckConstraint(condition=(
                (models.Q(total_time__gte=0) | models.Q(total_time__isnull=True))
                & (models.Q(pilot_in_command__gte=0) | models.Q(pilot_in_command__isnull=True))
                & (models.Q(second_in_command__gte=0) | models.Q(second_in_command__isnull=True))
                & (models.Q(cross_country__gte=0) | models.Q(cross_country__isnull=True))
                & (models.Q(instructor__gte=0) | models.Q(instructor__isnull=True))
                & (models.Q(dual__gte=0) | models.Q(dual__isnull=True))
                & (models.Q(solo__gte=0) | models.Q(solo__isnull=True))
                & (models.Q(instrument__gte=0) | models.Q(instrument__isnull=True))
                & (models.Q(night__gte=0) | models.Q(night__isnull=True))
                & (models.Q(simulated_instrument__gte=0) | models.Q(simulated_instrument__isnull=True))
                & (models.Q(simulator__gte=0) | models.Q(simulator__isnull=True))
        ), name='imported_hours_nonnegative'),
            models.CheckConstraint(condition=models.Q(balance_through__isnull=True) | models.Q(total_time__isnull=False),
                name='starting_balance_total_required'),
            models.CheckConstraint(condition=models.Q(balance_through__isnull=True) | models.Q(total_time__gte=
                Coalesce('pilot_in_command', models.Value(Decimal('0.0'))) + Coalesce('second_in_command', models.Value(Decimal('0.0')))),
                name='starting_balance_crew_within_total'),
        ]

    def __str__(self):
        title = str(self.aircraft_type)
        return title

    def clean(self):
        super().clean()
        from .starting_balances import validate_balance
        validate_balance(self)

    def save(self, *args, **kwargs):
        using = kwargs.get('using') or router.db_for_write(type(self), instance=self)
        with transaction.atomic(using=using):
            return super().save(*args, **kwargs)
