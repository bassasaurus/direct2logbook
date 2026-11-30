from django.contrib import admin

from operations.admin_utils import ReadOnlyRecordAdmin
from .models import BackgroundJobMonitor


@admin.register(BackgroundJobMonitor)
class BackgroundJobMonitorAdmin(ReadOnlyRecordAdmin):
    list_display = ('name', 'last_alerted_at')


from .models import ServiceHeartbeat, TaskExecution


@admin.register(ServiceHeartbeat)
class ServiceHeartbeatAdmin(ReadOnlyRecordAdmin):
    list_display = ('name','seen_at','healthy')

    @admin.display(boolean=True, description='Healthy')
    def healthy(self, obj):
        from datetime import timedelta
        from django.utils import timezone
        now = timezone.now()
        return now - timedelta(seconds=120) < obj.seen_at <= now + timedelta(seconds=5)


@admin.register(TaskExecution)
class TaskExecutionAdmin(ReadOnlyRecordAdmin):
    list_display = ('task_name','state','started_at','finished_at','duration','attempt','failure_type')
    list_filter = ('state','task_name')
    search_fields = ('task_id',)
    date_hierarchy = 'started_at'

    @admin.display(description='Duration')
    def duration(self, obj):
        from django.utils import timezone
        elapsed = (obj.finished_at or timezone.now()) - obj.started_at
        return f'{max(0, elapsed.total_seconds()):.1f}s'
