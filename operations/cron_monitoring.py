"""Cron-owned execution and monitoring, without a scheduler daemon or new workers."""
from datetime import timedelta
import fcntl
import logging
import os
from pathlib import Path

from celery.schedules import crontab
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError
from django.db.models import OuterRef, Subquery
from django.utils import timezone

from .maintenance import JOB_BY_NAME
from .models import CronJob, CronJobRun, TaskExecution

logger = logging.getLogger(__name__)


def run_job(name, stdout, stderr):
    if getattr(settings, 'LOCAL_RESTORE_MODE', False):
        raise CommandError('Scheduled maintenance is disabled for restored local data.')
    if name not in JOB_BY_NAME:
        raise CommandError('Choose a registered scheduled job.')
    job = JOB_BY_NAME[name]
    directory = Path(settings.APP_TASK_LOG_DIR)
    fd = os.open(directory / (job.lock or f'app-{name}.lock'),
                 os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    run = None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            stdout.write('Already running; this invocation was skipped.')
            try:
                row, _ = CronJob.objects.get_or_create(name=name, defaults={'monitored_since': timezone.now()})
                CronJobRun.objects.create(job=row, state='SKIPPED', started_at=timezone.now(), finished_at=timezone.now())
            except DatabaseError:
                logger.warning('Scheduled-job history is unavailable.')
            return
        try:
            now = timezone.now()
            row, _ = CronJob.objects.get_or_create(name=name, defaults={'monitored_since': now})
            # Acquiring the same OS lock proves an earlier runner no longer owns it.
            row.runs.filter(state='RUNNING').update(state='INTERRUPTED', finished_at=now, failure_type='ProcessInterrupted')
            run = CronJobRun.objects.create(job=row, state='RUNNING', started_at=now)
        except DatabaseError:
            # Monitoring failure must not prevent a backup or the DB-independent disk check.
            logger.warning('Scheduled-job history is unavailable; executing the command.')
        stdout.write(f'{timezone.now().isoformat()} {name}: started; run={run.pk if run else "unrecorded"}\n')
        options = {option: True for option in job.options}
        if name == 'check_background_jobs':
            options['probe_worker'] = True
        try:
            result = call_command(name, stdout=stdout, stderr=stderr, **options)
        except BaseException as error:
            finish(run, 'FAILED' if isinstance(error, Exception) else 'INTERRUPTED', type(error).__name__)
            stdout.write(f'{timezone.now().isoformat()} {name}: failed ({type(error).__name__})\n')
            raise
        else:
            state = 'NOT_DUE' if name == 'refresh_aircraft_registry' and result == '' else 'SUCCESS'
            finish(run, state)
            stdout.write(f'{timezone.now().isoformat()} {name}: {state.lower()}\n')
    finally:
        os.close(fd)


def finish(run, state, failure_type=''):
    if run is None:
        return
    try:
        CronJobRun.objects.filter(pk=run.pk).update(state=state, finished_at=timezone.now(), failure_type=failure_type[:120])
    except DatabaseError:
        logger.warning('Scheduled-job completion could not be recorded.')


def job_status(row, now=None):
    now = now or timezone.now()
    job = JOB_BY_NAME.get(row.name)
    if not row.enabled:
        return 'Monitoring Disabled'
    if not job:
        return 'Unknown Job'
    latest = row.runs.exclude(state='SKIPPED').first()
    if latest:
        if latest.state == 'RUNNING':
            return 'Overdue' if latest.started_at < now-timedelta(seconds=job.max_runtime) else 'Running'
        if latest.state in ('FAILED', 'INTERRUPTED'):
            return 'Failed' if latest.state == 'FAILED' else 'Interrupted'
    actual = row.runs.filter(state__in=['FAILED', 'INTERRUPTED', 'SUCCESS']).first() if latest and latest.state == 'NOT_DUE' else latest
    if actual and actual.state in ('FAILED', 'INTERRUPTED'):
        return 'Failed' if actual.state == 'FAILED' else 'Interrupted'
    reference = (latest.finished_at or latest.started_at) if latest else row.monitored_since
    minute, hour, day, month, weekday = job.cron.split()
    schedule = crontab(minute=minute, hour=hour, day_of_month=day,
                       month_of_year=month, day_of_week=weekday, nowfun=lambda: now)
    if schedule.remaining_estimate(reference) < -timedelta(minutes=5):
        return 'Missed Run'
    return 'Succeeded' if actual else 'Not Due' if latest else 'Waiting for First Run'


def prune_history(now=None):
    before = (now or timezone.now())-timedelta(days=30)
    meaningful = CronJobRun.objects.filter(job_id=OuterRef('pk'), state__in=['SUCCESS', 'FAILED', 'INTERRUPTED'])
    successful = CronJobRun.objects.filter(job_id=OuterRef('pk'), state='SUCCESS')
    outcomes = CronJob.objects.annotate(
        latest_outcome=Subquery(meaningful.values('pk')[:1]),
        latest_success=Subquery(successful.values('pk')[:1]),
    ).values_list('latest_outcome', 'latest_success')
    keep = {pk for pair in outcomes for pk in pair if pk is not None}
    for model in (CronJobRun, TaskExecution):
        expired = model.objects.filter(finished_at__lt=before)
        if model is CronJobRun:
            expired = expired.exclude(pk__in=keep)
        ids = list(expired.order_by('finished_at').values_list('pk', flat=True)[:1000])
        model.objects.filter(pk__in=ids).delete()
