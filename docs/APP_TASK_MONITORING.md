# App-managed schedules and monitoring

Django Admin → Periodic Tasks owns timing and enabled/disabled state. Exactly one
Supervisor `celery-beat` process publishes tasks. A separate single-concurrency
`celery-maintenance` worker consumes only the `maintenance` queue; the existing
worker remains available for user requests. The lightweight background-job alert
checker deliberately uses that original queue, so a dead maintenance worker can
still trigger an app-managed email alert. The installer requires at least 300 MiB
available RAM before initially adding these services. Production reported 459 MiB
available on November 29; no server resize or billing change is made. Task history and service
heartbeats are under Operations in Admin.

## Reviewed production inventory (November 29, 2026)

| Command | Schedule (UTC) |
| --- | --- |
| check_stripe_webhooks | Every 5 minutes |
| reconcile_pdf_requests | Every 5 minutes |
| cleanup_csv_previews | Every 5 minutes |
| check_background_jobs | Every 5 minutes |
| process_account_deletions | Every 5 minutes |
| check_database_backups | Hourly, :30 |
| check_disk_space | Hourly, :15 |
| scheduled_database_backup | Daily, 08:00 |
| refresh_rolling_stats | Daily, 00:00 |
| cleanup_unverified_signups | Daily, 03:20 |
| scheduled_airport_sync | First of month, 08:30 |
| refresh_aircraft_registry --scheduled | Every 30 minutes; existing Central-time guard |

The registry guard starts at 01:30 America/Chicago, retries failures through 05:30,
and deduplicates the DST repeat. Source freshness and six-month catalog checks
remain inside that command. Backup verification and retention remain unchanged.
Maintenance tasks take a nonblocking file lock, including the old cron lock where
present, and append to the existing command log. They have bounded runtime and
queue expiration; they do not automatically replay business side effects.

Existing endorsement tasks, a 30-second worker heartbeat, and bounded 30-day
execution-history pruning are also seeded. Rerunning `install_app_schedules`
preserves Admin edits. Maintenance schedules initially stay **disabled**.

## One-time production cutover

1. Deploy the reviewed master commit normally. This migrates Operations tables,
   restarts the existing worker so it knows the new tasks, and seeds schedules.
   Cron remains responsible for all 12 maintenance jobs at this stage.
2. Run `sudo bash /home/blakepowell/app/deploy/install-beat.sh` on the server.
   Root is needed only for Supervisor and narrowly scoped deployment sudo rules.
   The installer refuses any other configured/running Beat, including worker `-B`.
   If it refuses, review that scheduler and stop/reconfigure it first; never run two.
3. The installer starts the dedicated scheduler and waits for actual scheduler and
   queued worker heartbeats. Only then does `migrate_app_cron --apply` replace the
   exact 12 reviewed cron entries and enable their Admin schedules. Unreviewed or
   modified app entries stop the migration. Unrelated cron jobs remain intact.
4. Confirm `/health/background/` returns HTTP 200, Supervisor reports Beat running,
   and Operations shows recent executions. Observe the next five-minute jobs,
   then the next daily backup and reference refresh at their normal times.

A private original crontab is retained at
`/home/blakepowell/deploy-state/cron-before-beat.txt`. Normal cutover errors restore
cron and roll back DB changes. If interrupted after cron removal, rerun the same
command to finish from that snapshot. Completed migrations preserve later Admin
changes, including disabling a job. Do not manually restore cron while schedules
remain enabled. For rollback: stop Beat, disable all `maintenance-` schedules, then
restore the saved crontab as blakepowell. The snapshot contains the original jobs;
review any unrelated later cron edits before restoring it.

Subsequent deployments stop Beat before worker/schema changes, restart it after
Django and the worker, and verify background health. The old registry cron installer
recognizes the cutover marker and does not recreate its cron entry.

## Monitoring

TaskExecution records task name/ID, attempt, state, timestamps and exception class.
It does not copy arguments, results, exception messages, emails or private links.
The existing background-job alert digest also reports enabled maintenance tasks
that failed, exceeded runtime, or were published but did not start within five
minutes. It does not retry jobs. Existing disk, backup freshness and billing alerts
retain their own cooldowns. Backup tasks no longer send individual Sentry cron
check-ins; ordinary exception reporting remains available.

An independent uptime service should request `/health/background/`, expecting 200.
It returns a generic 503 if Beat/worker heartbeats are missing, more than two minutes
old, or the database is unavailable. This is the external check for a dead scheduler,
worker, broker or host; app-managed email cannot run while those services are down.
Configure one Sentry uptime monitor if desired, rather than one cron monitor per job.
This code does not change Sentry account configuration.

Restored local databases refuse schedule setup and maintenance execution. Tests
use disposable databases and mocked commands; do not start production schedules
against a restored development copy. Command-level integration tests continue to
cover actual cleanup, registry, backup and reconciliation behavior separately.
