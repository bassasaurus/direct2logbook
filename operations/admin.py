from django.contrib import admin

from operations.admin_utils import ReadOnlyRecordAdmin
from .models import BackgroundJobMonitor


@admin.register(BackgroundJobMonitor)
class BackgroundJobMonitorAdmin(ReadOnlyRecordAdmin):
    list_display = ('name', 'last_alerted_at')
