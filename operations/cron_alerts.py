"""Per-job incident/recovery notifications; cron remains responsible for scheduling."""
from datetime import timedelta
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import CommandError
from django.db import transaction
from django.utils import timezone
from .cron_monitoring import job_status
from .maintenance import JOB_BY_NAME
from .models import CronJob

PROBLEMS = {'Failed', 'Interrupted', 'Overdue', 'Missed Run', 'Unknown Job'}


def problems(now=None):
    return [(row.name, job_status(row, now)) for row in CronJob.objects.filter(enabled=True)
            if job_status(row, now) in PROBLEMS]


@transaction.atomic
def check_alerts(now=None):
    now = now or timezone.now()
    notifications = []
    changed = []
    for row in CronJob.objects.select_for_update().filter(enabled=True):
        state = job_status(row, now)
        if state in PROBLEMS:
            first = not row.incident_reason
            row.incident_reason = state
            row.incident_since = row.incident_since or now
            if first or not row.last_alerted_at or row.last_alerted_at <= now-timedelta(hours=1):
                job = JOB_BY_NAME.get(row.name)
                log = f'{settings.APP_TASK_LOG_DIR}/{job.log}' if job else 'Review Scheduled Jobs in Admin.'
                notifications.append(f'{row.name}: {state}. Log: {log}')
                row.last_alerted_at = now
            changed.append(row)
        elif state == 'Succeeded' and row.incident_reason:
            if row.last_alerted_at:
                notifications.append(f'{row.name}: recovered; a subsequent run succeeded.')
            row.incident_reason = ''
            row.incident_since = None
            row.last_recovered_at = now
            changed.append(row)
    if notifications:
        try:
            sent = send_mail('[Direct2Logbook] Scheduled-job status',
                '\n'.join(notifications) + '\n\nReview Scheduled Jobs and Scheduled Job Runs in Django Admin. '
                'No jobs were retried or changed. Continuing problems repeat at most hourly per job.',
                settings.DEFAULT_FROM_EMAIL, [settings.BACKGROUND_JOB_ALERT_EMAIL], fail_silently=False)
        except Exception:
            raise CommandError('Scheduled-job alert email failed; alert state was not advanced.') from None
        if sent != 1:
            raise CommandError('Scheduled-job alert email was not sent; alert state was not advanced.')
    for row in changed:
        row.save(update_fields=['incident_reason', 'incident_since', 'last_alerted_at', 'last_recovered_at'])
    return len(notifications)
