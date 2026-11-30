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
        return now - timedelta(minutes=15) < obj.seen_at <= now + timedelta(seconds=5)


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


from django.urls import path, reverse
from django.template.response import TemplateResponse
from django.http import Http404
from django.utils.html import format_html
from .models import CronJob, CronJobRun
from .cron_monitoring import job_status
from .maintenance import JOB_BY_NAME


@admin.register(CronJob)
class CronJobAdmin(ReadOnlyRecordAdmin):
    list_display = ('job_title', 'purpose', 'name', 'status', 'schedule', 'last_success', 'next_run', 'last_duration', 'diagnostics')
    list_filter = ('enabled',)
    search_fields = ('name',)

    def get_readonly_fields(self, request, obj=None):
        return ('job_title', 'purpose') + super().get_readonly_fields(request, obj)

    @admin.display(description='Job')
    def job_title(self, obj):
        return str(obj)

    @admin.display(description='Purpose')
    def purpose(self, obj):
        job = JOB_BY_NAME.get(obj.name)
        return job.purpose if job else 'No description available for this command.'

    def get_urls(self):
        return [path('<str:job_name>/log/', self.admin_site.admin_view(self.log_view), name='operations_cronjob_log')] + super().get_urls()

    def log_view(self, request, job_name):
        if not request.user.is_superuser or job_name not in JOB_BY_NAME:
            raise Http404
        from .cron_logs import recent_log
        response = TemplateResponse(request, 'admin/operations/cronjob_log.html', {
            **self.admin_site.each_context(request), 'title': f'{JOB_BY_NAME[job_name].title} — Recent Log',
            'job_name': job_name, 'log_text': recent_log(job_name), 'opts': self.model._meta})
        response['Cache-Control'] = 'no-store'
        return response

    @admin.display(description='Status')
    def status(self, obj):
        state = job_status(obj)
        color = {'Succeeded':'#19733b', 'Running':'#986400', 'Waiting for First Run':'#666', 'Not Due':'#666'}.get(state, '#b42318')
        return format_html('<strong style="color:{}">{}</strong>', color, state)

    @admin.display(description='Schedule (UTC)')
    def schedule(self, obj):
        job = JOB_BY_NAME.get(obj.name)
        return job.cron if job else 'Unknown'

    @admin.display(description='Last Success')
    def last_success(self, obj):
        row = obj.runs.filter(state='SUCCESS').first()
        return row.finished_at if row else None

    @admin.display(description='Next Invocation (UTC)')
    def next_run(self, obj):
        from celery.schedules import crontab
        from django.utils import timezone
        job = JOB_BY_NAME.get(obj.name)
        if not job or not obj.enabled:
            return None
        now = timezone.now()
        minute, hour, day, month, weekday = job.cron.split()
        schedule = crontab(minute=minute, hour=hour, day_of_month=day,
            month_of_year=month, day_of_week=weekday, nowfun=lambda: now)
        return now + schedule.remaining_estimate(now)

    @admin.display(description='Last Duration')
    def last_duration(self, obj):
        row = obj.runs.exclude(state='SKIPPED').first()
        return duration(row) if row else '—'

    @admin.display(description='Diagnostics')
    def diagnostics(self, obj):
        return format_html('<a href="{}">Runs</a> · <a href="{}">Recent Log</a>',
            reverse('admin:operations_cronjobrun_changelist') + '?job__name__exact=' + obj.name,
            reverse('admin:operations_cronjob_log', args=[obj.name]))


def duration(obj):
    from django.utils import timezone
    return f'{max(0, ((obj.finished_at or timezone.now())-obj.started_at).total_seconds()):.1f}s'


@admin.register(CronJobRun)
class CronJobRunAdmin(ReadOnlyRecordAdmin):
    list_display = ('job', 'state', 'started_at', 'finished_at', 'duration', 'failure_type')
    list_filter = ('job', 'state')
    date_hierarchy = 'started_at'
    search_fields = ('job__name',)

    @admin.display(description='Duration')
    def duration(self, obj):
        return duration(obj)
