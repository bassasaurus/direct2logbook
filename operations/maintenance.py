"""Reviewed production jobs. Admin can change timing, never executable commands."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Job:
    command: str
    cron: str
    log: str
    lock: str = ''
    options: tuple = ()
    max_runtime: int = 900

    @property
    def queue(self):
        # The alert checker must still execute if the maintenance worker is down.
        return 'celery' if self.command == 'check_background_jobs' else 'maintenance'

    @property
    def task(self):
        return f'operations.maintenance.{self.command}'

    @property
    def name(self):
        return f'maintenance-{self.command.replace("_", "-")}'

    @property
    def cron_line(self):
        lock = f'/usr/bin/flock -n /home/blakepowell/logs/{self.lock} ' if self.lock else ''
        options = ''.join(f' --{option}' for option in self.options)
        return (f'{self.cron} cd /home/blakepowell/app && {lock}'
                f'/home/blakepowell/venv312/bin/python manage.py {self.command}{options}'
                f' >> /home/blakepowell/logs/{self.log} 2>&1')


# Verified against the production user's crontab on November 29, 2026.
JOBS = (
    Job('check_stripe_webhooks', '*/5 * * * *', 'stripe-webhook-monitor.log'),
    Job('reconcile_pdf_requests', '*/5 * * * *', 'pdf-request-monitor.log'),
    Job('cleanup_csv_previews', '*/5 * * * *', 'csv-preview-cleanup.log'),
    Job('check_database_backups', '30 * * * *', 'database-backup-check.log'),
    Job('scheduled_database_backup', '0 8 * * *', 'database-backup.log', max_runtime=7200),
    Job('check_disk_space', '15 * * * *', 'disk-space-monitor.log'),
    Job('check_background_jobs', '*/5 * * * *', 'background-job-monitor.log'),
    Job('refresh_rolling_stats', '0 0 * * *', 'rolling-stats-refresh.log', max_runtime=3600),
    Job('scheduled_airport_sync', '30 8 1 * *', 'airport-sync.log', 'airport-sync.lock', max_runtime=7200),
    Job('process_account_deletions', '*/5 * * * *', 'account-deletion-cleanup.log', 'account-deletion-cleanup.lock'),
    Job('cleanup_unverified_signups', '20 3 * * *', 'unverified-signups.log', 'unverified-signups.lock'),
    # Keep the existing Central-time guard, retry window and DST deduplication.
    Job('refresh_aircraft_registry', '*/30 * * * *', 'registry-sync.log', 'registry-sync.lock', ('scheduled',), 7200),
)
