"""Remove reviewed cron only after healthy Beat/worker; enable schedules transactionally."""
import fcntl
import os
from pathlib import Path
import subprocess
import time
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django_celery_beat.models import PeriodicTask

from operations.cron_cutover import without_app_cron
from operations.maintenance import JOBS
from operations.models import ServiceHeartbeat


def read_cron():
    result = subprocess.run(['crontab', '-l'], text=True, capture_output=True)
    if result.returncode and 'no crontab for' not in result.stderr.lower():
        raise CommandError('Cannot read crontab; nothing changed.')
    return result.stdout


def write_cron(content):
    subprocess.run(['crontab', '-'], input=content, text=True, check=True, capture_output=True)


class Command(BaseCommand):
    help = 'Preview or apply the verified production cron-to-Beat cutover; preserve unrelated jobs.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        if settings.DEBUG or getattr(settings, 'LOCAL_RESTORE_MODE', False) or str(settings.BASE_DIR) != '/home/blakepowell/app':
            raise CommandError('Cutover is restricted to the production checkout.')
        state = Path('/home/blakepowell/deploy-state')
        state.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(state / 'cron-cutover.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if options['apply'] and not (state / 'cron-beat-active').exists():
                self.verify_maintenance_queue()
            self.cutover(state, options['apply'])
        finally:
            os.close(fd)

    def verify_maintenance_queue(self):
        from operations.tasks import maintenance_probe
        requested = timezone.now()
        maintenance_probe.apply_async(expires=60)
        for _ in range(45):
            if ServiceHeartbeat.objects.filter(name='maintenance-worker', seen_at__gte=requested).exists():
                return
            time.sleep(1)
        raise CommandError('Maintenance queue did not execute its harmless probe. Cron preserved.')

    def cutover(self, state, apply):
        current = read_cron()
        backup = state / 'cron-before-beat.txt'
        original = backup.read_text() if backup.exists() else current
        updated = without_app_cron(original)
        if current not in (original, updated):
            raise CommandError('Crontab changed since the saved migration snapshot; review before proceeding.')
        completed = state / 'cron-beat-active'
        if completed.exists() and current == updated:
            self.stdout.write('Cron migration already complete; Admin settings preserved.')
            return
        rows = list(PeriodicTask.objects.filter(name__in=[job.name for job in JOBS]))
        if {(row.name, row.task) for row in rows} != {(job.name, job.task) for job in JOBS}:
            raise CommandError('Install the reviewed app schedules first.')
        queues = {job.name: job.queue for job in JOBS}
        if any(row.queue != queues[row.name] for row in rows):
            raise CommandError('App schedules must use their reviewed worker queues.')
        if current == original and any(row.enabled for row in rows):
            raise CommandError('Maintenance schedules are already enabled alongside cron. Stop Beat and review.')
        if not apply:
            self.stdout.write('Ready to move 12 reviewed cron jobs to UTC Admin schedules. No cron or schedules changed.')
            return
        now = timezone.now()
        if ServiceHeartbeat.objects.filter(name__in=['scheduler', 'worker'],
                seen_at__gt=now-timedelta(seconds=120), seen_at__lte=now+timedelta(seconds=5)).count() != 2:
            raise CommandError('Beat and a worker must be healthy before cutover.')
        if not backup.exists():
            # Exclusive private snapshot supports recovery if interrupted between cron and DB updates.
            fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'w') as stream:
                stream.write(original)
                stream.flush()
                os.fsync(stream.fileno())
        if current == updated and all(row.enabled for row in rows):
            completed.touch(mode=0o600)
            self.stdout.write('Cron migration already complete; Admin settings preserved.')
            return
        try:
            with transaction.atomic():
                if read_cron() != current:
                    raise CommandError('Crontab changed during migration; nothing changed.')
                write_cron(updated)
                # Save each row to notify DatabaseScheduler through PeriodicTasks.changed.
                for row in rows:
                    row.enabled = True
                    row.last_run_at = now
                    row.save()
        except BaseException:
            # On normal errors, restore cron; abrupt process death is recovered by rerunning.
            if read_cron() == updated:
                write_cron(original)
            raise
        completed.touch(mode=0o600)
        self.stdout.write(f'Migrated 12 jobs. Original crontab retained privately at {backup}.')
