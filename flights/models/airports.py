"""Airport reference data."""
from django.db import models
from django.contrib.postgres.indexes import GinIndex
from django.db.models.fields.json import KeyTransform
from flights.airport_identifiers import ROUTABLE_CODE_KINDS, validate_identifiers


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
