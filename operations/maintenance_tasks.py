"""Execute allowlisted commands once at a time, retaining existing cron locks/logs."""
import fcntl
import os
from pathlib import Path

from celery import shared_task
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test.utils import override_settings

from .maintenance import JOBS


def run_job(job):
    if getattr(settings, 'LOCAL_RESTORE_MODE', False):
        raise CommandError('Maintenance is disabled for restored local data.')
    directory = Path(settings.APP_TASK_LOG_DIR)
    # Production uses the existing private logs directory, never a source/media path.
    lock_path = directory / (job.lock or f'app-{job.command}.lock')
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 'already running'
        with (directory / job.log).open('a') as output:
            # Keep backup verification and retention, but monitoring belongs to the app.
            with override_settings(DB_BACKUP_SENTRY_MONITOR_SLUG=''):
                call_command(job.command, **{option: True for option in job.options},
                             stdout=output, stderr=output)
        return 'completed'
    finally:
        os.close(fd)


def register(job):
    # Default delivery semantics: no automatic retry/replay of business side effects.
    @shared_task(name=job.task, ignore_result=True, acks_late=False, queue='maintenance',
                 soft_time_limit=job.max_runtime, time_limit=job.max_runtime + 60)
    def task():
        return run_job(job)
    return task


TASKS = {job.command: register(job) for job in JOBS}
