from pathlib import Path
import subprocess

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

START = '# BEGIN D2L AIRCRAFT REGISTRY'
END = '# END D2L AIRCRAFT REGISTRY'


def update_crontab(current, entry):
    if current.count(START) != current.count(END) or current.count(START) > 1:
        raise CommandError('Registry cron markers are inconsistent; inspect crontab manually.')
    if START in current:
        before, remaining = current.split(START, 1)
        _, after = remaining.split(END, 1)
        current = before + after.lstrip('\n')
    return current.rstrip('\n') + ('\n' if current.strip() else '') + START + '\n' + entry.rstrip('\n') + '\n' + END + '\n'


class Command(BaseCommand):
    help = 'Install or update only the managed production registry cron entry, preserving other jobs.'

    def handle(self, *args, **options):
        if settings.DEBUG or Path(settings.BASE_DIR).resolve() != Path('/home/blakepowell/app'):
            raise CommandError('This cron installer is for the production checkout only.')
        if Path('/home/blakepowell/deploy-state/cron-beat-active').exists():
            self.stdout.write('Registry refresh is owned by Celery Beat; cron installation skipped.')
            return
        previous = subprocess.run(['crontab', '-l'], capture_output=True, text=True)
        if previous.returncode and 'no crontab for' not in previous.stderr.lower():
            raise CommandError('Unable to read the existing crontab; nothing changed.')
        entry = (Path(settings.BASE_DIR) / 'deploy/registry-sync.cron').read_text()
        updated = update_crontab(previous.stdout, entry)
        if updated != previous.stdout:
            subprocess.run(['crontab', '-'], input=updated, text=True, check=True)
        self.stdout.write('Registry refresh cron ready for 01:30 America/Chicago.')
