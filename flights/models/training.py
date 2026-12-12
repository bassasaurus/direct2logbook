"""Approaches and holding attached to flight records."""
from django.db import models
from django.core.validators import MinValueValidator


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
