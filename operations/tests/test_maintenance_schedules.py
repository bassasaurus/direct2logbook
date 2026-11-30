import fcntl
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, SimpleTestCase, override_settings
from django.utils import timezone
from django_celery_beat.models import PeriodicTask

from operations.cron_cutover import without_app_cron, MARKER
from operations.maintenance import JOBS
from operations.maintenance_tasks import run_job, TASKS
from operations.management.commands.migrate_app_cron import Command
from operations.models import ServiceHeartbeat


def original_cron():
    return '# User comments\n12 1 * * * /usr/bin/true\n' + '\n'.join(job.cron_line for job in JOBS) + '\n'


class CronReviewTests(SimpleTestCase):
    def test_removes_only_exact_reviewed_entries_and_preserves_other_jobs(self):
        updated = without_app_cron(original_cron())
        self.assertIn('12 1 * * * /usr/bin/true', updated)
        self.assertIn('# User comments', updated)
        self.assertIn(MARKER, updated)
        self.assertNotIn('manage.py', updated)

    def test_refuses_partial_changed_unknown_or_duplicate_inventory(self):
        current = original_cron()
        for modified in ['CRON_TZ=America/Chicago\n' + current, current.replace('*/5', '*/10', 1),
                         current + JOBS[0].cron_line + '\n',
                         current + '1 * * * * cd /home/blakepowell/app && python manage.py unknown\n',
                         current.replace(JOBS[0].cron_line, '')]:
            with self.subTest(modified=modified), self.assertRaises(CommandError):
                without_app_cron(modified)


class MaintenanceExecutionTests(SimpleTestCase):
    def test_registration_is_fixed_no_automatic_retry_or_late_ack(self):
        self.assertEqual(len(TASKS), 12)
        for job in JOBS:
            task = TASKS[job.command]
            self.assertEqual(task.name, job.task)
            self.assertFalse(task.acks_late)
            self.assertEqual(task.queue, job.queue)
            self.assertEqual(task.time_limit, job.max_runtime + 60)

    @override_settings(LOCAL_RESTORE_MODE=True)
    def test_restored_data_never_executes_maintenance(self):
        with patch('operations.maintenance_tasks.call_command') as command:
            with self.assertRaises(CommandError):
                run_job(JOBS[0])
        command.assert_not_called()

    @override_settings(LOCAL_RESTORE_MODE=False)
    def test_command_options_output_and_existing_lock_are_preserved(self):
        job = JOBS[-1]
        with TemporaryDirectory() as directory, override_settings(APP_TASK_LOG_DIR=directory):
            with patch('operations.maintenance_tasks.call_command') as command:
                self.assertEqual(run_job(job), 'completed')
                self.assertTrue(command.call_args.kwargs['scheduled'])
                self.assertEqual(command.call_args.args, ('refresh_aircraft_registry',))
                self.assertTrue(Path(directory, job.log).exists())
                with Path(directory, job.lock).open('a') as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.assertEqual(run_job(job), 'already running')
                self.assertEqual(command.call_count, 1)
                self.assertEqual(run_job(job), 'completed')

    @override_settings(LOCAL_RESTORE_MODE=False)
    def test_failure_releases_lock_and_does_not_replay(self):
        with TemporaryDirectory() as directory, override_settings(APP_TASK_LOG_DIR=directory):
            with patch('operations.maintenance_tasks.call_command', side_effect=CommandError('test failure')) as command:
                with self.assertRaises(CommandError):
                    run_job(JOBS[0])
                self.assertEqual(command.call_count, 1)
            with patch('operations.maintenance_tasks.call_command'):
                self.assertEqual(run_job(JOBS[0]), 'completed')


@override_settings(LOCAL_RESTORE_MODE=False)
class CutoverTests(TestCase):
    def setUp(self):
        call_command('install_app_schedules', stdout=io.StringIO())
        for name in ('scheduler', 'worker'):
            ServiceHeartbeat.objects.create(name=name, seen_at=timezone.now())
        self.cron = original_cron()

    def run_cutover(self, state, apply=True):
        def write(content):
            self.cron = content
        with patch('operations.management.commands.migrate_app_cron.read_cron', side_effect=lambda: self.cron), \
             patch('operations.management.commands.migrate_app_cron.write_cron', side_effect=write):
            Command(stdout=io.StringIO()).cutover(Path(state), apply)

    def test_all_schedules_keep_exact_utc_cron_and_start_disabled(self):
        for job in JOBS:
            row = PeriodicTask.objects.get(name=job.name)
            self.assertFalse(row.enabled)
            self.assertEqual(row.task, job.task)
            self.assertEqual(row.queue, job.queue)
            cron = row.crontab
            self.assertEqual(' '.join([cron.minute, cron.hour, cron.day_of_month, cron.month_of_year, cron.day_of_week]), job.cron)
            self.assertEqual(str(cron.timezone), 'UTC')
        self.assertEqual(PeriodicTask.objects.count(), 18)

    def test_preview_changes_neither_cron_nor_schedules(self):
        with TemporaryDirectory() as state:
            self.run_cutover(state, apply=False)
            self.assertEqual(list(Path(state).iterdir()), [])
        self.assertEqual(self.cron, original_cron())
        self.assertFalse(PeriodicTask.objects.filter(name__startswith='maintenance-', enabled=True).exists())

    def test_cutover_backup_retry_and_admin_changes_are_preserved(self):
        with TemporaryDirectory() as state:
            self.run_cutover(state)
            backup = Path(state, 'cron-before-beat.txt')
            self.assertEqual(backup.read_text(), original_cron())
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            self.assertEqual(PeriodicTask.objects.filter(name__startswith='maintenance-', enabled=True).count(), 12)
            self.assertNotIn('manage.py', self.cron)
            row = PeriodicTask.objects.get(name=JOBS[0].name)
            row.enabled = False
            row.save()
            self.run_cutover(state)
            row.refresh_from_db()
            self.assertFalse(row.enabled)

    def test_unhealthy_worker_leaves_cron_and_db_untouched(self):
        ServiceHeartbeat.objects.filter(name='worker').delete()
        with TemporaryDirectory() as state, self.assertRaises(CommandError):
            self.run_cutover(state)
        self.assertEqual(self.cron, original_cron())
        self.assertFalse(PeriodicTask.objects.filter(name__startswith='maintenance-', enabled=True).exists())

    def test_database_save_failure_restores_cron_and_rolls_back_enabling(self):
        with TemporaryDirectory() as state, patch.object(PeriodicTask, 'save', side_effect=RuntimeError('test')):
            with self.assertRaises(RuntimeError):
                self.run_cutover(state)
        self.assertEqual(self.cron, original_cron())
        self.assertFalse(PeriodicTask.objects.filter(name__startswith='maintenance-', enabled=True).exists())

    def test_retry_recovers_interruption_after_cron_removal_before_db_commit(self):
        with TemporaryDirectory() as state:
            Path(state, 'cron-before-beat.txt').write_text(original_cron())
            self.cron = without_app_cron(original_cron())
            self.run_cutover(state)
            self.assertEqual(PeriodicTask.objects.filter(name__startswith='maintenance-', enabled=True).count(), 12)

    def test_restored_local_command_refuses_before_touching_cron(self):
        with override_settings(LOCAL_RESTORE_MODE=True), patch('operations.management.commands.migrate_app_cron.read_cron') as read:
            with self.assertRaises(CommandError):
                call_command('migrate_app_cron', apply=True)
        read.assert_not_called()

    def test_failed_and_unstarted_maintenance_enters_existing_alert_digest(self):
        from datetime import timedelta
        from operations.job_monitoring import maintenance_problems
        from operations.models import TaskExecution
        now = timezone.now()
        job = JOBS[0]
        row = PeriodicTask.objects.get(name=job.name)
        row.enabled = True
        row.last_run_at = now - timedelta(minutes=6)
        row.save()
        PeriodicTask.objects.filter(pk=row.pk).update(date_changed=now-timedelta(minutes=20))
        self.assertIn('has not started', str(maintenance_problems(now)))
        execution = TaskExecution.objects.create(task_id='failed-job', task_name=job.task,
            started_at=now, finished_at=now, state='FAILURE', failure_type='ValueError')
        self.assertIn('last execution failed', str(maintenance_problems(now)))
        execution.state = 'SUCCESS'
        execution.save()
        self.assertEqual(maintenance_problems(now), [])
        row.enabled = False
        row.save()
        execution.state = 'FAILURE'
        execution.save()
        self.assertEqual(maintenance_problems(now), [])

    def test_maintenance_queue_probe_must_actually_run_before_cutover(self):
        from operations.tasks import maintenance_probe
        def delivered(**options):
            ServiceHeartbeat.objects.update_or_create(name='maintenance-worker', defaults={'seen_at': timezone.now()})
        with patch.object(maintenance_probe, 'apply_async', side_effect=delivered) as publish:
            Command().verify_maintenance_queue()
        publish.assert_called_once_with(expires=60)
        ServiceHeartbeat.objects.filter(name='maintenance-worker').delete()
        with patch.object(maintenance_probe, 'apply_async'), patch('operations.management.commands.migrate_app_cron.time.sleep'):
            with self.assertRaisesMessage(CommandError, 'Cron preserved'):
                Command().verify_maintenance_queue()
        self.assertEqual(self.cron, original_cron())


    def test_alert_checker_uses_the_independent_user_worker_queue(self):
        monitor = next(job for job in JOBS if job.command == 'check_background_jobs')
        self.assertEqual(monitor.queue, 'celery')
        self.assertEqual(PeriodicTask.objects.get(name=monitor.name).queue, 'celery')
        self.assertTrue(all(job.queue == 'maintenance' for job in JOBS if job != monitor))


    def test_repeated_dispatches_do_not_hide_a_dead_maintenance_worker(self):
        from datetime import timedelta
        from operations.job_monitoring import maintenance_problems
        now = timezone.now()
        job = JOBS[0]
        PeriodicTask.objects.filter(name=job.name).update(enabled=True,
            date_changed=now-timedelta(minutes=20), last_run_at=now)
        self.assertIn('has not started', str(maintenance_problems(now)))


    def test_beat_bookkeeping_does_not_reset_admin_activation_or_changes(self):
        from datetime import timedelta
        from operations.scheduler import MonitoredModelEntry
        row = PeriodicTask.objects.get(name=JOBS[0].name)
        row.enabled = True
        row.save()
        baseline = timezone.now()-timedelta(minutes=20)
        PeriodicTask.objects.filter(pk=row.pk).update(date_changed=baseline)
        row.refresh_from_db()
        entry = MonitoredModelEntry(row)
        entry.model.last_run_at = timezone.now()
        entry.model.total_run_count = 2
        entry.model.no_changes = True
        entry.save()
        row.refresh_from_db()
        self.assertEqual(row.date_changed, baseline)
        self.assertEqual(row.total_run_count, 2)
        self.assertEqual(row.last_run_at, entry.model.last_run_at)
        self.assertFalse(PeriodicTask.objects.get(pk=row.pk).no_changes)  # Transient scheduler flag is never persisted.

    def test_missed_run_deadline_uses_admin_selected_schedule_timezone(self):
        from datetime import datetime, timezone as dt_timezone
        from django_celery_beat.models import CrontabSchedule
        from operations.job_monitoring import maintenance_problems
        cron = CrontabSchedule.objects.create(minute='0', hour='18', timezone='America/Chicago')
        # 16:00 Central activation; the 18:00 Central slot is now one hour overdue.
        baseline = datetime(2026, 11, 29, 22, tzinfo=dt_timezone.utc)
        now = datetime(2026, 11, 30, 1, tzinfo=dt_timezone.utc)
        PeriodicTask.objects.filter(name=JOBS[0].name).update(enabled=True, crontab=cron,
            date_changed=baseline, last_run_at=now)
        self.assertIn('has not started', str(maintenance_problems(now)))
