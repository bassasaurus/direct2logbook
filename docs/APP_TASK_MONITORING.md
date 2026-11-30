# Cron job status and alerts

Crontab owns scheduling. No Beat process, maintenance worker, worker-count change,
or server resize is required. The existing Celery worker continues to handle
application requests. Its task execution history remains available in Admin.

## What Admin shows

Operations → Scheduled Jobs lists the 13 reviewed jobs, UTC cron timing, current
status, last successful run, next invocation, and duration. Scheduled Job Runs
shows running, successful, failed, interrupted, overlapping/skipped, and not-due
invocations with timestamps and exception class. Raw arguments, exception messages,
credentials and signing links are not stored in these tables.

The Recent Log view is restricted to superusers and reads the last 8 KB of the
existing command log on demand. URLs, credentials and long encoded values are
redacted; HTML is escaped and responses are not cached. Original server logs stay
unchanged. Only allowlisted filenames can be read; symlinks are rejected.

## Execution and ownership

`run_monitored_job <command>` calls the same management command in the same Python
process as cron previously used. It records metadata and takes a nonblocking file
lock; old account/airport/registry locks are preserved. No extra daemon or Python
process is kept resident. Monitoring DB failures do not prevent a backup or the
DB-independent disk check from running. Existing command transactions, backup
verification/retention, and command-specific alerts are preserved.

An interrupted process can leave a Running row. Once the next invocation acquires
the same OS lock, it marks the abandoned record Interrupted. Monitoring never
retries a failed operation or changes customer records. Finished execution history
is pruned in bounded batches after 30 days. Unfinished runs and each job’s latest
meaningful outcome and success remain available, including monthly jobs across
31-day months.

The registry retains its 01:30 America/Chicago guard, retry window through 05:30,
DST deduplication, source freshness rules and six-month catalog checks. A guarded
invocation outside its refresh window is Not Due, not a successful refresh, and
cannot clear an earlier real refresh failure.

## Alerts and independent health

The existing five-minute `check_background_jobs` cron command also checks job
history. It alerts on failures, interrupted/overdue runs, and invocations more than
five minutes late. Each job has an hourly continuing-incident cooldown and one
recovery notification after a subsequent success. Failed email delivery does not
advance alert state. These checks use BACKGROUND_JOB_ALERT_EMAIL.

That same monitored invocation queues a harmless heartbeat on the existing Celery
worker. `/health/background/` returns generic HTTP 200 only when the cron monitor
has succeeded and the worker has responded within 15 minutes. Otherwise it returns
503, including during database failures. An external uptime monitor can watch this
one endpoint to detect a stopped cron daemon, host, broker, or worker. App email
cannot report a failure while the host/cron/database/mail infrastructure itself is
unavailable. Backup check-ins to Sentry have been removed; an old
DB_BACKUP_SENTRY_MONITOR_SLUG environment entry is ignored. Backup success,
failure and recovery are monitored here. Keep independent uptime monitoring and
both website/mobile error monitors; ordinary Sentry error reporting is unchanged.

## Deployment and rollback

After the normal verified deployment/migrations, `install_cron_monitoring --apply`
replaces only the exact existing reviewed command invocations and adds the approved
nightly sync-receipt cleanup when absent, preserving existing cron
expressions, logs, comments and unrelated jobs. It keeps a private original at
`/home/blakepowell/deploy-state/cron-before-monitoring.txt`. Modified, missing,
duplicate or unknown app entries and timezone overrides require review first.
Normal errors restore cron and roll back monitor setup; retrying after interruption
is safe. Reruns preserve the original monitoring baseline.

The registry cron installer recognizes the monitoring marker and does not recreate
an unmonitored entry. Unused Beat schedules from the earlier, unactivated setup are
disabled by migration; their history is retained. The Beat service installer and
cutover commands have been removed. If a Beat service was separately configured,
deployment stops before service changes and asks for an ownership review.

For rollback, restore the reviewed saved crontab and disable the corresponding
CronJob monitoring rows; otherwise missing-run alerts would be expected. Review any
unrelated later cron edits before restoring the entire backup. Restored local
production databases refuse the installer and job runner. Tests use disposable
databases, temporary logs, and mocked business commands.

## Sync receipt retention

Sync Receipt Cleanup runs daily at 03:40 UTC. It clears response payloads older
than 90 days in batches, retaining operation IDs and request hashes to prevent
duplicate writes. Retrying a pruned operation returns a review-required conflict
rather than executing it again. `cleanup_sync_receipts --dry-run` reports eligible
records without changes. Account deletion still removes that account’s receipts.
