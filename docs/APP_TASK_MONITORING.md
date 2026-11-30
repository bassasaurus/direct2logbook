# App-managed scheduling and monitoring — initial implementation

This branch adds database-backed scheduling, task execution history, scheduler/worker
heartbeats, and an external readiness endpoint. It does not migrate existing cron
entries, change production services, or configure the Sentry account automatically.

## Ownership

- Django Admin owns periodic schedules after initial setup (`django-celery-beat`).
- Celery Beat publishes work; workers execute it.
- Task history records names, IDs, attempts, state, timings, and exception class only.
  Arguments, results, email addresses, private signing links, and exception messages
  are not copied into monitoring history.
- Sentry should independently request `/health/background/`. It returns 200 only
  when both scheduler and a worker have reported within two minutes; otherwise 503.
  This checks actual scheduler ticks and a scheduled task traversing the queue, not
  merely a running process. The response contains no task or customer details.

## Controlled setup (not yet performed on production)

1. Deploy schema/code and inspect current Supervisor configuration and crontab.
2. Run `python manage.py install_app_schedules` once. Rerunning preserves Admin
   changes, including disabled schedules. Restored local databases refuse setup by
   default; tests explicitly opt in on disposable data.
3. Stop any existing Beat process, including an embedded worker `-B` scheduler.
4. Start exactly one process under the existing Supervisor service manager:
   `celery -A logbook beat -S operations.scheduler:MonitoredDatabaseScheduler --loglevel=INFO`.
   Keep workers managed separately. Do not run two schedulers for the same database.
5. Confirm both heartbeat records in Admin and HTTP 200 from the endpoint, then
   configure Sentry uptime to expect 200 from it. Missing/stale heartbeats or a
   database failure return 503. Maintenance may legitimately produce 503.
6. Review each existing cron entry before moving it into a database schedule.
   Disable its old entry only when its replacement is verified. Preserve timezone
   guards, existing locks, idempotency, retries, and backup verification/retention.

The custom scheduler uses Admin schedules without reapplying static settings on
startup. Initial schedules cover existing endorsement tasks, worker heartbeat,
and bounded history pruning (finished records older than 30 days). Existing
operational email alerts remain intact. No automatic retry of failed business
operations is introduced, and execution telemetry is not an overlap-prevention lock.

## Next work

- Inventory actual production cron and scheduler services.
- Wrap and migrate remaining maintenance commands with their existing guards.
- Add per-schedule missed-run/timeout deadlines and incident/recovery emails.
- Add explicit overlap protection where a command does not already provide it.
- Update deployment/service lifecycle to stop/start Beat during migrations.
- Validate restart, broker outage, worker outage, scheduler outage, and recovery
  end-to-end on disposable data before production enablement.
