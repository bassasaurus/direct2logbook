"""Calculated aircraft and account summaries."""
from django.db import models
from django.contrib.auth.models import User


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
