import fcntl
import os
from pathlib import Path
import subprocess

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from operations.cron_config import monitored_crontab
from operations.maintenance import JOBS
from operations.models import CronJob


def read_cron():
    result = subprocess.run(['crontab', '-l'], text=True, capture_output=True)
    if result.returncode:
        raise CommandError('Unable to read the production crontab; nothing changed.')
    return result.stdout


def write_cron(content):
    subprocess.run(['crontab', '-'], input=content, text=True, check=True, capture_output=True)


class Command(BaseCommand):
    help = 'Add Admin monitoring to the reviewed cron jobs without changing their timing or adding services.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        if settings.DEBUG or getattr(settings, 'LOCAL_RESTORE_MODE', False) or str(settings.BASE_DIR) != '/home/blakepowell/app':
            raise CommandError('This installer is restricted to the production checkout.')
        state = Path('/home/blakepowell/deploy-state')
        if (state / 'cron-beat-active').exists() or Path('/etc/supervisor/conf.d/d2l-beat.conf').exists():
            raise CommandError('Beat is configured; review ownership before enabling cron monitoring.')
        state.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(state / 'cron-monitoring.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.install(state, options['apply'])
        finally:
            os.close(fd)

    def install(self, state, apply):
        current = read_cron()
        updated = monitored_crontab(current)
        if not apply:
            self.stdout.write(f'{len(JOBS)} jobs reviewed. Existing timing is preserved; missing approved maintenance jobs will be added. No changes made.')
            return
        backup = state / 'cron-before-monitoring.txt'
        if not backup.exists():
            fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'w') as stream:
                stream.write(current)
                stream.flush()
                os.fsync(stream.fileno())
        try:
            with transaction.atomic():
                for job in JOBS:
                    CronJob.objects.get_or_create(name=job.command, defaults={'monitored_since': timezone.now()})
                if read_cron() != current:
                    raise CommandError('Crontab changed during installation; retry after review.')
                if current != updated:
                    write_cron(updated)
        except BaseException:
            if current != updated and read_cron() == updated:
                write_cron(current)
            raise
        (state / 'cron-monitoring-active').touch(mode=0o600)
        self.stdout.write(f'Monitoring enabled for {len(JOBS)} cron jobs. Original crontab: {backup}. No services added.')
