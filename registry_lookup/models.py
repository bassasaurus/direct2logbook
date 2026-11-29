from django.db import models


class AircraftRegistryEntry(models.Model):
    """Public reference data, independent of account-owned Aircraft records."""
    registration = models.CharField(max_length=6, db_index=True)
    manufacturer = models.CharField(max_length=120, blank=True)
    model = models.CharField(max_length=80, blank=True)
    model_code = models.CharField(max_length=7, blank=True)
    icao_designator = models.CharField(max_length=4, blank=True, db_index=True)
    serial_number = models.CharField(max_length=30, blank=True)
    status = models.CharField(max_length=12, choices=(('current', 'Current'), ('deregistered', 'Deregistered')))
    status_code = models.CharField(max_length=3, blank=True)
    certificate_issued_on = models.DateField(null=True, blank=True)
    deregistered_on = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=20, choices=(('faa', 'FAA'), ('openairdocs', 'FAA via OpenAirDocs')))
    source_updated_at = models.DateTimeField()
    downloaded_at = models.DateTimeField(db_index=True)
    snapshot_digest = models.CharField(max_length=64)

    class Meta:
        ordering = ['registration', 'status', 'model']
        constraints = [models.CheckConstraint(condition=models.Q(status__in=['current', 'deregistered']), name='registry_status_valid')]

    def __str__(self):
        return f'{self.registration} — {self.manufacturer} {self.model}'


class AircraftTypeDesignator(models.Model):
    """Complete FAA Appendix A catalog backing the combined registry lookup."""
    designator = models.CharField(max_length=4, primary_key=True)
    references = models.JSONField(default=list)
    source_url = models.URLField(max_length=500)
    source_order = models.CharField(max_length=32)
    source_effective_on = models.DateField()
    snapshot_digest = models.CharField(max_length=64)
    downloaded_at = models.DateTimeField()

    class Meta:
        ordering = ['designator']

    def __str__(self):
        return self.designator
