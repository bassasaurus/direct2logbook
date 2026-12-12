"""Aircraft and their registrations."""
from django.db import models, transaction, router
from django.contrib.auth.models import User
from django.db.models.functions import Lower
from django.urls import reverse
from flights.aircraft_classification import CATEGORY_CHOICES, CLASS_CHOICES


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
        from .flight import Flight
        from .previous_totals import Imported
        return not (
            TailNumber.objects.filter(aircraft=self).exists()
            or Flight.objects.filter(aircraft_type=self).exists()
            or Imported.objects.filter(aircraft_type=self).exists()
        )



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
        from .flight import Flight
        return not Flight.objects.filter(registration=self).exists()
