from datetime import timedelta
from celery import shared_task
from django.utils import timezone
from .models import ServiceHeartbeat, TaskExecution


@shared_task(ignore_result=True)
def worker_heartbeat():
    ServiceHeartbeat.objects.update_or_create(name='worker', defaults={'seen_at':timezone.now()})


@shared_task(ignore_result=True)
def prune_task_executions():
    # Bounded batches; never remove unfinished work or application records.
    ids = list(TaskExecution.objects.filter(finished_at__lt=timezone.now()-timedelta(days=30))
               .order_by('finished_at').values_list('pk',flat=True)[:1000])
    return TaskExecution.objects.filter(pk__in=ids).delete()[0]

# Imported here so normal Celery autodiscovery registers the reviewed maintenance tasks.
from .maintenance_tasks import TASKS  # noqa: E402,F401


@shared_task(ignore_result=True, queue='maintenance')
def maintenance_probe():
    """One-shot cutover check; never invokes a maintenance/business command."""
    ServiceHeartbeat.objects.update_or_create(name='maintenance-worker', defaults={'seen_at': timezone.now()})
