"""Inspect persisted job outcomes without contacting Celery, Stripe, or users."""
from datetime import timedelta

from django.db.models import Q

from accounts.models import AccountDeletionCleanup
from csv_app.models import CSVImportBatch, CSV_IMPORT_STALE_AFTER
from payments.models import BillingProvisioning
from pdf_output.models import PDFRequest


DETAIL_LIMIT = 30


def problem_jobs(now):
    recent = now - timedelta(hours=24)
    pdf = PDFRequest.objects.filter(
        Q(status='failed', updated_at__gte=recent)
        | Q(status='delivery_uncertain')
        | Q(status__in=['queued', 'unconfirmed', 'processing', 'retrying', 'sending'],
            updated_at__lt=now - timedelta(minutes=15))
    )
    csv = CSVImportBatch.objects.filter(completed=False).filter(
        Q(status='failed', updated_at__gte=recent)
        | Q(status__in=['queued', 'unconfirmed', 'processing'],
            updated_at__lte=now - CSV_IMPORT_STALE_AFTER)
    )
    billing = BillingProvisioning.objects.exclude(status='completed').filter(
        Q(status='failed') | Q(outcome_uncertain=True)
        | Q(status='pending', updated_at__lte=now - timedelta(minutes=15))
        | Q(status='processing', processing_started_at__lte=now - timedelta(minutes=15))
        | Q(status='processing', processing_started_at__isnull=True)
    )
    result = []
    for label, queryset in [('PDF', pdf), ('CSV', csv), ('Trial provisioning', billing)]:
        count = queryset.count()
        if not count:
            continue
        # No email addresses, CSV data, tokens, or raw exception text in the digest.
        lines = [f'{label}: {count} unresolved job(s)']
        for pk, status, updated in queryset.order_by('updated_at', 'pk').values_list(
            'pk', 'status', 'updated_at',
        )[:DETAIL_LIMIT]:
            lines.append(f'  id={pk} status={status} updated_at={updated.isoformat()}')
        if count > DETAIL_LIMIT:
            lines.append(f'  Showing oldest {DETAIL_LIMIT} of {count}.')
        result.append((count, '\n'.join(lines)))
    cleanup = AccountDeletionCleanup.objects.filter(
        Q(attempts__gte=1) | Q(created_at__lte=now - timedelta(minutes=15)))
    count = cleanup.count()
    if count:
        lines = [f'Account deletion cleanup: {count} unresolved job(s)']
        for job in cleanup.order_by('created_at', 'pk')[:DETAIL_LIMIT]:
            lines.append(f'  id={job.pk} attempts={job.attempts} created_at={job.created_at.isoformat()}')
        result.append((count, '\n'.join(lines)))
    result.extend(maintenance_problems(now))
    return result


def maintenance_problems(now):
    """Summarize enabled app schedules without exposing command output or arguments."""
    from django_celery_beat.models import PeriodicTask
    from operations.maintenance import JOBS
    from operations.models import TaskExecution

    problems = []
    for job in JOBS:
        schedule = PeriodicTask.objects.filter(name=job.name, task=job.task, enabled=True).first()
        if not schedule:
            continue
        latest = TaskExecution.objects.filter(task_name=job.task).first()
        reason = ''
        if latest and latest.state == 'FAILURE':
            reason = 'last execution failed'
        elif latest and latest.state == 'STARTED':
            if latest.started_at < now - timedelta(seconds=job.max_runtime + 60):
                reason = 'execution exceeded its deadline'
        else:
            # Repeated dispatches must not keep resetting the missing-run deadline.
            # Use the last actual execution (or Admin activation/edit), then ask the
            # configured schedule for its next expected slot, allowing five minutes.
            reference = max(schedule.date_changed, latest.started_at) if latest else schedule.date_changed
            configured = schedule.schedule
            configured.nowfun = lambda: now.astimezone(configured.tz)
            reference = reference.astimezone(configured.tz)
            if configured.remaining_estimate(reference) < -timedelta(minutes=5):
                reason = 'scheduled work has not started'
        if reason:
            problems.append(f'  {job.command}: {reason}')
    return [(len(problems), 'Scheduled maintenance:\n' + '\n'.join(problems))] if problems else []
