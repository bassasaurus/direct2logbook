"""Aircraft totals brought forward from earlier records."""
from decimal import Decimal
from django.db import models, transaction, router
from django.contrib.auth.models import User
from django.db.models.functions import Coalesce
from .aircraft import Aircraft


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
        from flights.starting_balances import validate_balance
        validate_balance(self)

    def save(self, *args, **kwargs):
        using = kwargs.get('using') or router.db_for_write(type(self), instance=self)
        with transaction.atomic(using=using):
            return super().save(*args, **kwargs)
