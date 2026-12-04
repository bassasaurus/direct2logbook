from datetime import timedelta
import fcntl
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import TestCase, SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from operations.cron_monitoring import run_job, job_status, prune_history
from operations.cron_config import monitored_crontab
from operations.cron_alerts import check_alerts
from operations.cron_logs import recent_log
from operations.maintenance import JOBS
from operations.models import CronJob, CronJobRun
from operations.management.commands.install_cron_monitoring import Command


def original():
    return '# preserve comments\n12 1 * * * /usr/bin/true\n'+'\n'.join(job.cron_line for job in JOBS)+'\n'


class CronConfigTests(SimpleTestCase):
    def test_exact_replacement_preserves_schedules_logs_unrelated_entries_and_is_idempotent(self):
        result = monitored_crontab(original())
        self.assertEqual(result, monitored_crontab(result))
        self.assertIn('12 1 * * * /usr/bin/true', result)
        for job in JOBS:
            self.assertIn(job.monitored_cron_line, result)
        self.assertNotIn('flock', result)  # Same locks are taken inside the wrapper.

    def test_installs_new_cleanup_without_changing_existing_jobs(self):
        cleanup = next(job for job in JOBS if job.command == 'cleanup_sync_receipts')
        old = original().replace(cleanup.cron_line + '\n', '')
        updated = monitored_crontab(old)
        self.assertIn(cleanup.monitored_cron_line, updated)
        self.assertEqual(updated, monitored_crontab(updated))

    def test_installs_training_recovery_without_changing_existing_schedules(self):
        job=next(job for job in JOBS if job.command=='recover_training_requests')
        old=original().replace(job.cron_line+'\n','')
        updated=monitored_crontab(old)
        self.assertIn(job.monitored_cron_line,updated)
        self.assertEqual(job.cron,'3-59/10 * * * *')
        self.assertEqual(updated,monitored_crontab(updated))

    def test_missing_modified_unknown_duplicate_and_timezone_overrides_fail_closed(self):
        for content in (original().replace(JOBS[0].cron_line, ''),
                original().replace('*/5', '*/10', 1), original()+JOBS[0].cron_line+'\n',
                original()+'1 * * * * cd /home/blakepowell/app && python manage.py unknown\n',
                'CRON_TZ=America/Chicago\n'+original()):
            with self.subTest(content=content), self.assertRaises(CommandError):
                monitored_crontab(content)


@override_settings(LOCAL_RESTORE_MODE=False)
class ExecutionTests(TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.override = override_settings(APP_TASK_LOG_DIR=self.directory.name)
        self.override.enable()
        self.addCleanup(self.override.disable)

    def execute(self, name='cleanup_csv_previews'):
        return run_job(name, StringIO(), StringIO())

    def test_success_and_failure_record_metadata_without_private_arguments_or_exception_messages(self):
        with patch('operations.cron_monitoring.call_command'):
            self.execute()
        row = CronJobRun.objects.get()
        self.assertEqual(row.state, 'SUCCESS')
        self.assertIsNotNone(row.finished_at)
        with patch('operations.cron_monitoring.call_command', side_effect=CommandError('private token secret')):
            with self.assertRaises(CommandError):
                self.execute()
        failure = CronJobRun.objects.first()
        self.assertEqual((failure.state, failure.failure_type), ('FAILED', 'CommandError'))
        self.assertNotIn('secret', str(failure.__dict__))

    def test_existing_locks_prevent_overlap_and_history_marks_skips(self):
        job = JOBS[-1]
        with Path(self.directory.name, job.lock).open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch('operations.cron_monitoring.call_command') as command:
                self.execute(job.command)
            command.assert_not_called()
        self.assertEqual(CronJobRun.objects.get().state, 'SKIPPED')
        with patch('operations.cron_monitoring.call_command') as command:
            self.execute(job.command)
        self.assertTrue(command.call_args.kwargs['scheduled'])
        self.assertEqual(CronJobRun.objects.first().state, 'SUCCESS')

    def test_new_lock_owner_marks_orphaned_runs_interrupted(self):
        job = CronJob.objects.create(name='cleanup_csv_previews', monitored_since=timezone.now())
        orphan = CronJobRun.objects.create(job=job, state='RUNNING', started_at=timezone.now()-timedelta(hours=1))
        with patch('operations.cron_monitoring.call_command'):
            self.execute()
        orphan.refresh_from_db()
        self.assertEqual(orphan.state, 'INTERRUPTED')
        self.assertIsNotNone(orphan.finished_at)

    def test_history_failure_does_not_stop_disk_or_backup_commands(self):
        with patch('operations.cron_monitoring.CronJob.objects.get_or_create', side_effect=OperationalError('private')):
            with patch('operations.cron_monitoring.call_command') as command:
                self.execute('scheduled_database_backup')
        self.assertEqual(command.call_args.args, ('scheduled_database_backup',))
        self.assertEqual(command.call_count, 1)

    def test_wrapper_queues_no_work_itself_and_only_requests_probe_for_monitor(self):
        with patch('operations.cron_monitoring.call_command') as command:
            self.execute('check_background_jobs')
        self.assertTrue(command.call_args.kwargs['probe_worker'])

    def test_registry_not_due_does_not_clear_a_real_refresh_failure(self):
        with patch('operations.cron_monitoring.call_command', side_effect=CommandError('test')):
            with self.assertRaises(CommandError):
                self.execute('refresh_aircraft_registry')
        with patch('operations.cron_monitoring.call_command', return_value=''):
            self.execute('refresh_aircraft_registry')
        self.assertEqual(CronJobRun.objects.first().state, 'NOT_DUE')
        row = CronJob.objects.get(name='refresh_aircraft_registry')
        self.assertEqual(job_status(row), 'Failed')
        with patch('operations.cron_monitoring.call_command', return_value=None):
            self.execute('refresh_aircraft_registry')
        self.assertEqual(job_status(row), 'Succeeded')

    @override_settings(LOCAL_RESTORE_MODE=True)
    def test_restored_data_is_protected(self):
        with patch('operations.cron_monitoring.call_command') as command, self.assertRaises(CommandError):
            self.execute()
        command.assert_not_called()

    def test_rejects_unregistered_commands(self):
        with self.assertRaises(CommandError):
            self.execute('shell')


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   BACKGROUND_JOB_ALERT_EMAIL='admin@example.test')
class StatusAndAlertTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.job = CronJob.objects.create(name='cleanup_csv_previews', monitored_since=self.now)

    def record(self, state, minutes=0):
        return CronJobRun.objects.create(job=self.job, state=state,
            started_at=self.now-timedelta(minutes=minutes), finished_at=None if state=='RUNNING' else self.now)

    def test_waiting_missing_running_overdue_failed_and_success_statuses(self):
        self.assertEqual(job_status(self.job, self.now), 'Waiting for First Run')
        self.job.monitored_since -= timedelta(minutes=20)
        self.assertEqual(job_status(self.job, self.now), 'Missed Run')
        run = self.record('RUNNING')
        self.assertEqual(job_status(self.job, self.now), 'Running')
        run.started_at -= timedelta(minutes=20)
        run.save()
        self.assertEqual(job_status(self.job, self.now), 'Overdue')
        run.state = 'FAILED'; run.finished_at = self.now; run.save()
        self.assertEqual(job_status(self.job, self.now), 'Failed')
        self.record('SUCCESS')
        self.assertEqual(job_status(self.job, self.now), 'Succeeded')
        self.record('SKIPPED')
        self.assertEqual(job_status(self.job, self.now), 'Succeeded')

    def test_completed_long_run_is_not_reported_missing_for_slots_it_overlapped(self):
        self.record('SUCCESS', minutes=12)
        self.assertEqual(job_status(self.job, self.now), 'Succeeded')

    def test_failure_hourly_cooldown_and_single_recovery(self):
        self.record('FAILED')
        self.assertEqual(check_alerts(self.now), 1)
        self.assertEqual(check_alerts(self.now+timedelta(minutes=30)), 0)
        self.assertEqual(check_alerts(self.now+timedelta(hours=1)), 1)
        self.record('SUCCESS')
        self.assertEqual(check_alerts(self.now), 1)
        self.assertIn('recovered', mail.outbox[-1].body)
        self.assertEqual(check_alerts(self.now), 0)
        self.assertEqual(len(mail.outbox), 3)

    def test_email_failure_does_not_advance_alert_state(self):
        self.record('FAILED')
        with patch('operations.cron_alerts.send_mail', side_effect=RuntimeError('private')):
            with self.assertRaises(CommandError):
                check_alerts(self.now)
        self.job.refresh_from_db()
        self.assertIsNone(self.job.last_alerted_at)
        self.assertEqual(check_alerts(self.now), 1)

    def test_retention_keeps_recent_and_running_records(self):
        old = self.record('SUCCESS', minutes=32*24*60)
        old.finished_at = self.now-timedelta(days=31);old.save()
        self.record('RUNNING', minutes=32*24*60)
        self.record('SUCCESS')
        prune_history(self.now)
        self.assertEqual(CronJobRun.objects.count(), 2)
        self.assertFalse(CronJobRun.objects.filter(pk=old.pk).exists())

    def test_retention_preserves_monthly_success_and_latest_failure(self):
        from datetime import datetime, timezone as dt_timezone
        now = datetime(2026, 12, 31, 10, tzinfo=dt_timezone.utc)
        job = CronJob.objects.create(name='scheduled_airport_sync', monitored_since=now-timedelta(days=60))
        success = CronJobRun.objects.create(job=job, state='SUCCESS',
            started_at=datetime(2026, 12, 1, 8, 30, tzinfo=dt_timezone.utc),
            finished_at=datetime(2026, 12, 1, 8, 31, tzinfo=dt_timezone.utc))
        prune_history(now)
        self.assertTrue(CronJobRun.objects.filter(pk=success.pk).exists())
        self.assertEqual(job_status(job, now), 'Succeeded')
        failed = CronJobRun.objects.create(job=job, state='FAILED',
            started_at=now-timedelta(days=30, hours=1),
            finished_at=now-timedelta(days=30, minutes=30))
        # Keep the latest meaningful failure as well as the last success.
        prune_history(now)
        self.assertTrue(CronJobRun.objects.filter(pk=failed.pk).exists())



class InstallTests(TestCase):
    def install(self, state, current, apply=True, save_failure=False):
        saved = [current]
        with patch('operations.management.commands.install_cron_monitoring.read_cron', side_effect=lambda:saved[0]), \
             patch('operations.management.commands.install_cron_monitoring.write_cron', side_effect=lambda value:saved.__setitem__(0,value)):
            Command(stdout=StringIO()).install(Path(state), apply)
        return saved[0]

    def test_installer_preview_apply_backup_and_idempotent_monitoring_baseline(self):
        with TemporaryDirectory() as state:
            self.assertEqual(self.install(state, original(), apply=False), original())
            self.assertFalse(CronJob.objects.exists())
            updated = self.install(state, original())
            self.assertEqual(CronJob.objects.count(), len(JOBS))
            baseline = list(CronJob.objects.values_list('monitored_since', flat=True))
            self.assertEqual(self.install(state, updated), updated)
            self.assertEqual(list(CronJob.objects.values_list('monitored_since', flat=True)), baseline)
            backup = Path(state, 'cron-before-monitoring.txt')
            self.assertEqual(backup.read_text(), original())
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            self.assertTrue(Path(state, 'cron-monitoring-active').exists())

    def test_failed_database_setup_does_not_change_cron(self):
        with TemporaryDirectory() as state, patch('operations.management.commands.install_cron_monitoring.CronJob.objects.get_or_create', side_effect=OperationalError('test')):
            with patch('operations.management.commands.install_cron_monitoring.read_cron', return_value=original()), patch('operations.management.commands.install_cron_monitoring.write_cron') as write:
                with self.assertRaises(OperationalError):
                    Command(stdout=StringIO()).install(Path(state), True)
            write.assert_not_called()
        self.assertFalse(CronJob.objects.exists())

    def test_failed_crontab_install_rolls_back_monitoring_rows(self):
        with TemporaryDirectory() as state, patch('operations.management.commands.install_cron_monitoring.read_cron', return_value=original()), patch('operations.management.commands.install_cron_monitoring.write_cron', side_effect=OSError('test')):
            with self.assertRaises(OSError):
                Command(stdout=StringIO()).install(Path(state), True)
        self.assertFalse(CronJob.objects.exists())

    def test_restored_local_install_refuses_before_reading_cron(self):
        with override_settings(LOCAL_RESTORE_MODE=True), patch('operations.management.commands.install_cron_monitoring.read_cron') as read:
            with self.assertRaises(CommandError):
                call_command('install_cron_monitoring', apply=True)
        read.assert_not_called()


@override_settings(SECURE_SSL_REDIRECT=False)
class AdminDiagnosticsTests(TestCase):
    def test_status_runs_and_redacted_log_are_available_only_to_authorized_admin(self):
        job = CronJob.objects.create(name='cleanup_csv_previews', monitored_since=timezone.now())
        superuser = get_user_model().objects.create_superuser('cron-admin', 'owner@example.test', 'test-password')
        url = reverse('admin:operations_cronjob_log', args=[job.name])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(superuser)
        with TemporaryDirectory() as directory, override_settings(APP_TASK_LOG_DIR=directory):
            Path(directory, 'csv-preview-cleanup.log').write_text(
                '<script>bad()</script>\nhttps://example.test/private/token\n'
                'password=private-password\nAuthorization: Bearer private-value\n'
                '/training/sign/private-link/\nsntrys_privateSentrySecret\n')
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, '&lt;script&gt;')
            for secret in ('private-password', 'private-value', 'private-link', 'privateSentrySecret'):
                self.assertNotContains(response, secret)
            self.assertIn('no-store', response['Cache-Control'])
        listing = self.client.get(reverse('admin:operations_cronjob_changelist'))
        self.assertContains(listing, 'CSV Preview Cleanup')
        self.assertContains(listing, 'Remove expired CSV import previews and temporary files.')
        self.assertContains(listing, 'cleanup_csv_previews')
        detail = self.client.get(reverse('admin:operations_cronjob_change', args=[job.pk]))
        self.assertContains(detail, 'CSV Preview Cleanup')
        self.assertContains(detail, 'Remove expired CSV import previews and temporary files.')
        self.assertContains(self.client.get(reverse('admin:operations_cronjobrun_changelist')), 'Scheduled Job Runs')

    def test_log_view_rejects_symlinks_and_bounds_output(self):
        with TemporaryDirectory() as directory, override_settings(APP_TASK_LOG_DIR=directory):
            path = Path(directory, 'csv-preview-cleanup.log')
            path.write_text('x'*10000+'\nlatest output')
            self.assertLessEqual(len(recent_log('cleanup_csv_previews')), 8192)
            path.unlink(); path.symlink_to('/etc/hosts')
            self.assertIn('needs review', recent_log('cleanup_csv_previews'))


class UnusedBeatMigrationTests(TestCase):
    def test_disables_only_our_unused_schedules_without_removing_history(self):
        from django.apps import apps
        from django_celery_beat.models import IntervalSchedule, PeriodicTask
        import importlib
        interval = IntervalSchedule.objects.create(every=30, period='seconds')
        own = PeriodicTask.objects.create(name='operations-worker-heartbeat', task='operations.tasks.worker_heartbeat', interval=interval)
        unrelated = PeriodicTask.objects.create(name='another-job', task='example.task', interval=interval)
        migration = importlib.import_module('operations.migrations.0003_cron_job_monitoring')
        migration.disable_unused_beat_schedules(apps, None)
        own.refresh_from_db();unrelated.refresh_from_db()
        self.assertFalse(own.enabled)
        self.assertTrue(unrelated.enabled)
        self.assertEqual(PeriodicTask.objects.count(), 2)
