"""Replace only reviewed command invocations; preserve schedules and unrelated cron."""
from django.core.management.base import CommandError
from .maintenance import JOBS


def monitored_crontab(current):
    expected = {}
    for job in JOBS:
        for line in (job.cron_line, job.monitored_cron_line):
            expected[' '.join(line.split())] = job
    result, found = [], set()
    for line in current.splitlines():
        normalized = ' '.join(line.split())
        if normalized.startswith(('TZ=', 'CRON_TZ=')):
            raise CommandError('Review the cron timezone override before enabling monitoring.')
        job = expected.get(normalized)
        if job:
            if job.command in found:
                raise CommandError('Duplicate app cron job; review crontab before continuing.')
            found.add(job.command)
            result.append(job.monitored_cron_line)
        elif line.strip() and not line.lstrip().startswith('#') and '/home/blakepowell/app' in line:
            raise CommandError('Unreviewed application cron entry; nothing changed.')
        else:
            result.append(line)
    required = {job.command for job in JOBS if not job.install_if_missing}
    if not required.issubset(found):
        raise CommandError('Expected all existing reviewed cron jobs; nothing changed.')
    for job in JOBS:
        if job.install_if_missing and job.command not in found:
            result.append(job.monitored_cron_line)
    return '\n'.join(result).rstrip() + '\n'
