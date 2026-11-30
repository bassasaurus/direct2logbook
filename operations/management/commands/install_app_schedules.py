"""Explicit, idempotent setup: preserve schedules subsequently edited in Admin."""
import json
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django_celery_beat.models import CrontabSchedule, IntervalSchedule, PeriodicTask
from operations.maintenance import JOBS

SCHEDULES = (
    ('operations-worker-heartbeat','operations.tasks.worker_heartbeat',30),
    ('operations-prune-task-history','operations.tasks.prune_task_executions',3600),
    ('endorsement-expiry-notices','signature.tasks.check_endorsement_expiry',300),
    ('instructor-correction-requests','signature.tasks.deliver_correction_requests',60),
    ('lesson-invalidation-warnings','signature.tasks.deliver_lesson_invalidation_warnings',60),
    ('retry-endorsement-delivery','signature.tasks.retry_pending_endorsements',600),
)


class Command(BaseCommand):
    help = 'Seed app-managed Beat schedules without starting Beat or changing cron.'

    @transaction.atomic
    def handle(self, *args, **options):
        if getattr(settings,'LOCAL_RESTORE_MODE',False) and not getattr(settings,'OPERATIONS_ALLOW_LOCAL_SCHEDULES',False):
            raise CommandError('Scheduling is disabled for restored local data. Use an isolated test database.')
        for name, task, seconds in SCHEDULES:
            interval = IntervalSchedule.objects.filter(every=seconds,period=IntervalSchedule.SECONDS).first()
            if interval is None:
                interval = IntervalSchedule.objects.create(every=seconds,period=IntervalSchedule.SECONDS)
            row, created = PeriodicTask.objects.get_or_create(name=name, defaults={
                'task':task,'interval':interval,'args':json.dumps([]),'kwargs':json.dumps({})})
            if row.task != task:
                raise CommandError('A schedule name belongs to another task; inspect Admin before continuing.')
            self.stdout.write(f'{name}: {"created" if created else "kept existing settings"}')
        for job in JOBS:
            minute, hour, day, month, weekday = job.cron.split()
            cron, _ = CrontabSchedule.objects.get_or_create(
                minute=minute, hour=hour, day_of_month=day, month_of_year=month,
                day_of_week=weekday, timezone='UTC')
            row, created = PeriodicTask.objects.get_or_create(name=job.name, defaults={
                'task': job.task, 'crontab': cron, 'enabled': False, 'queue': 'maintenance',
                'expire_seconds': 300, 'description': 'Migrated production cron; activate with migrate_app_cron.'})
            if row.task != job.task:
                raise CommandError('A maintenance schedule name belongs to another task.')
            self.stdout.write(f'{job.name}: {"created disabled" if created else "kept existing settings"}')
        self.stdout.write('Schedules ready. Configure exactly one monitored Beat process; stop the previous scheduler first.')
