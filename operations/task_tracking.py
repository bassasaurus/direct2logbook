"""Best-effort task telemetry must never stop application work."""
import logging
from celery.signals import task_prerun, task_postrun
from django.utils import timezone
from .models import TaskExecution

logger = logging.getLogger(__name__)


def attempt(task):
    return max(0, int(getattr(getattr(task, 'request', None), 'retries', 0) or 0))


@task_prerun.connect(dispatch_uid='d2l.operations.task_started', weak=False)
def task_started(sender=None, task_id=None, task=None, **kwargs):
    if not task_id:
        return
    task = task or sender
    try:
        TaskExecution.objects.update_or_create(task_id=task_id, attempt=attempt(task), defaults={
            'task_name':str(getattr(task,'name','unknown'))[:255], 'state':'STARTED',
            'started_at':timezone.now(), 'finished_at':None, 'failure_type':''})
    except Exception:
        logger.warning('Task execution start could not be recorded.')


@task_postrun.connect(dispatch_uid='d2l.operations.task_finished', weak=False)
def task_finished(sender=None, task_id=None, task=None, state=None, retval=None, **kwargs):
    if not task_id:
        return
    task = task or sender
    if state not in {'SUCCESS','FAILURE','RETRY','REVOKED'}:
        return
    try:
        now = timezone.now()
        TaskExecution.objects.update_or_create(task_id=task_id, attempt=attempt(task), defaults={
            'task_name':str(getattr(task,'name','unknown'))[:255], 'state':state,
            'finished_at':now,
            'failure_type':type(retval).__name__[:120] if state in {'FAILURE','RETRY'} and isinstance(retval, BaseException) else ''},
            create_defaults={'task_name':str(getattr(task,'name','unknown'))[:255], 'state':state,
                'started_at':now, 'finished_at':now,
                'failure_type':type(retval).__name__[:120] if isinstance(retval,BaseException) else ''})
    except Exception:
        logger.warning('Task execution result could not be recorded.')
