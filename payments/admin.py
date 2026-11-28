from django.contrib import admin

# Register your models here.

from operations.admin_utils import ReadOnlyRecordAdmin
from .models import BillingProvisioning, StripeWebhookEvent, StripeWebhookFailure


@admin.register(BillingProvisioning)
class BillingProvisioningAdmin(ReadOnlyRecordAdmin):
    list_display = ('user', 'status', 'attempts', 'updated_at')


@admin.register(StripeWebhookEvent)
class StripeWebhookEventAdmin(ReadOnlyRecordAdmin):
    list_display = ('event_id', 'event_type', 'outcome', 'processed_at')


@admin.register(StripeWebhookFailure)
class StripeWebhookFailureAdmin(ReadOnlyRecordAdmin):
    list_display = ('event_id', 'event_type', 'attempts', 'last_failed_at')
