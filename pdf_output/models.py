import uuid

from django.conf import settings
from django.db import models


class PDFRequest(models.Model):
    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        UNCONFIRMED = 'unconfirmed', 'Submission unconfirmed'
        PROCESSING = 'processing', 'Processing'
        RETRYING = 'retrying', 'Retrying'
        SENDING = 'sending', 'Sending'
        SENT = 'sent', 'Sent'
        FAILED = 'failed', 'Failed'
        UNCERTAIN = 'delivery_uncertain', 'Delivery uncertain'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    task_id = models.CharField(max_length=255, unique=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.QUEUED)
    render_attempts = models.PositiveSmallIntegerField(default=0)
    sections = models.JSONField(null=True, blank=True)
    markers = models.JSONField(null=True, blank=True)
    layout = models.CharField(max_length=16, default='standard', choices=(('standard', 'Compact Logbook'), ('traditional', 'Traditional Two-Page Logbook')))
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(
            condition=models.Q(status__in=('queued', 'unconfirmed', 'processing', 'retrying', 'sending', 'sent', 'failed', 'delivery_uncertain')),
            name='pdf_request_status_valid'), models.CheckConstraint(condition=models.Q(layout__in=('standard', 'traditional')), name='pdf_request_layout_valid')]
        ordering = ['-created_at']


class LogbookMarkerPreferences(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    config = models.JSONField(default=dict, blank=True)

    def clean(self):
        super().clean()
        from .markers import validate_config
        self.config = validate_config(self.config, self.user)
