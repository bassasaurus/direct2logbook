"""Exact-match migration: never remove an unreviewed cron entry."""
from django.core.management.base import CommandError
from .maintenance import JOBS

MARKER = '# D2L maintenance moved to Django Admin / Celery Beat'


def without_app_cron(current):
    remaining = []
    found = set()
    expected = {' '.join(job.cron_line.split()): job.command for job in JOBS}
    for line in current.splitlines():
        normalized = ' '.join(line.split())
        if normalized.startswith(('CRON_TZ=', 'TZ=')):
            raise CommandError('Cron timezone override requires review before migration.')
        if normalized in expected:
            command = expected[normalized]
            if command in found:
                raise CommandError('Duplicate app cron job; review crontab before migration.')
            found.add(command)
        elif line.strip() and not line.lstrip().startswith('#') and '/home/blakepowell/app' in line:
            raise CommandError('Unreviewed application cron entry; nothing changed.')
        else:
            remaining.append(line)
    if found != {job.command for job in JOBS}:
        raise CommandError('Expected all 12 reviewed app cron jobs; nothing changed.')
    return '\n'.join(remaining).rstrip() + '\n' + MARKER + '\n'
