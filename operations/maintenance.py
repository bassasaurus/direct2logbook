"""Reviewed crontab jobs; schedules remain owned by crontab."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Job:
    command: str
    cron: str
    log: str
    lock: str = ''
    options: tuple = ()
    max_runtime: int = 900
    title: str = ''
    purpose: str = ''
    install_if_missing: bool = False

    @property
    def cron_line(self):
        lock = f'/usr/bin/flock -n /home/blakepowell/logs/{self.lock} ' if self.lock else ''
        options = ''.join(f' --{option}' for option in self.options)
        return (f'{self.cron} cd /home/blakepowell/app && {lock}'
                f'/home/blakepowell/venv312/bin/python manage.py {self.command}{options}'
                f' >> /home/blakepowell/logs/{self.log} 2>&1')

    @property
    def monitored_cron_line(self):
        return (f'{self.cron} cd /home/blakepowell/app && '
                f'/home/blakepowell/venv312/bin/python manage.py run_monitored_job {self.command}'
                f' >> /home/blakepowell/logs/{self.log} 2>&1')


# Verified against the production user's crontab on November 29, 2026.
JOBS = (
    Job('check_stripe_webhooks', '*/5 * * * *', 'stripe-webhook-monitor.log', title='Stripe Webhook Alerts', purpose='Alert on unresolved Stripe webhook failures.'),
    Job('reconcile_pdf_requests', '*/5 * * * *', 'pdf-request-monitor.log', title='Logbook PDF Request Recovery', purpose='Reconcile stalled PDF requests so users can retry when appropriate.'),
    Job('cleanup_csv_previews', '*/5 * * * *', 'csv-preview-cleanup.log', title='CSV Preview Cleanup', purpose='Remove expired CSV import previews and temporary files.'),
    Job('check_database_backups', '30 * * * *', 'database-backup-check.log', title='Database Backup Health Check', purpose='Check backup freshness and off-server archive availability.'),
    Job('scheduled_database_backup', '0 8 * * *', 'database-backup.log', max_runtime=7200, title='Daily Database Backup', purpose='Create and verify a database backup, then apply backup retention.'),
    Job('check_disk_space', '15 * * * *', 'disk-space-monitor.log', title='Disk Space Check', purpose='Check available server disk space and alert when it is low.'),
    Job('check_background_jobs', '*/5 * * * *', 'background-job-monitor.log', title='Scheduled and Background Job Health', purpose='Check scheduled jobs and background work, probe the Celery worker, and send failure or recovery alerts.'),
    Job('refresh_rolling_stats', '0 0 * * *', 'rolling-stats-refresh.log', max_runtime=3600, title='Daily Flight Statistics Refresh', purpose='Refresh rolling flight totals and Last Flown without changing flight records or lifetime totals.'),
    Job('scheduled_airport_sync', '30 8 1 * *', 'airport-sync.log', 'airport-sync.lock', max_runtime=7200, title='Map DB Cleanup', purpose='Refresh airport reference data and FAA/Canadian control-tower status, preserve historical closed airports, and write an audit report.'),
    Job('process_account_deletions', '*/5 * * * *', 'account-deletion-cleanup.log', 'account-deletion-cleanup.lock', title='Account Deletion Processing', purpose='Retry pending Stripe and uploaded-file cleanup after account deletion.'),
    Job('cleanup_unverified_signups', '20 3 * * *', 'unverified-signups.log', 'unverified-signups.lock', title='Unverified Signup Cleanup', purpose='Remove unverified signups after the configured waiting period.'),
    Job('cleanup_sync_receipts', '40 3 * * *', 'sync-receipt-cleanup.log', title='Sync Receipt Cleanup', purpose='Clear sync response data after 90 days while retaining operation identities to prevent duplicate writes.', install_if_missing=True),
    Job('cleanup_inactive_accounts', '55 3 * * *', 'inactive-account-cleanup.log', options=('apply',), title='Inactive Empty Account Cleanup', purpose='Warn empty unpaid accounts after one year without web or mobile activity, then allow 30 days to return before removal. Saved records and active subscriptions are preserved.', install_if_missing=True),
    Job('recover_training_requests', '3-59/10 * * * *', 'training-recovery.log', title='Training Request and Email Recovery', purpose='Recover training email delivery, correction and invalidation notices, expiry notifications, and verified-account links using the existing Celery worker.', install_if_missing=True),
    # Keep the existing Central-time guard, retry window and DST deduplication.
    Job('refresh_aircraft_registry', '*/30 * * * *', 'registry-sync.log', 'registry-sync.lock', ('scheduled',), 7200, title='Aircraft Registry Refresh', purpose='Refresh aircraft registration references when due at 1:30 AM Central, with retries through 5:30 AM; refresh the type-designator catalog when due.'),
)

JOB_BY_NAME = {job.command: job for job in JOBS}
