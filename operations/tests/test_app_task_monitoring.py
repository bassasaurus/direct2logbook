from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from django.db import OperationalError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from operations.models import ServiceHeartbeat, TaskExecution, CronJob, CronJobRun
from operations.task_tracking import task_started, task_finished
from operations.tasks import worker_heartbeat, prune_task_executions


@override_settings(SECURE_SSL_REDIRECT=False)
class BackgroundHealthTests(TestCase):
    def beat(self, name, seconds=0):
        return ServiceHeartbeat.objects.create(name=name, seen_at=timezone.now()-timedelta(seconds=seconds))

    def test_public_endpoint_requires_fresh_cron_monitor_and_worker_without_leaking_details(self):
        url = reverse('background_health')
        self.assertEqual(self.client.get(url).status_code, 503)
        job = CronJob.objects.create(name='check_background_jobs', monitored_since=timezone.now())
        CronJobRun.objects.create(job=job, state='SUCCESS', started_at=timezone.now(), finished_at=timezone.now())
        self.assertEqual(self.client.get(url).status_code, 503)
        self.beat('worker')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status':'ok'})
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(self.client.post(url).status_code, 405)

    def test_stale_or_future_heartbeat_fails_until_worker_recovers(self):
        job = CronJob.objects.create(name='check_background_jobs', monitored_since=timezone.now())
        CronJobRun.objects.create(job=job, state='SUCCESS', started_at=timezone.now(), finished_at=timezone.now())
        self.beat('worker', 901)
        url = reverse('background_health')
        self.assertEqual(self.client.get(url).status_code, 503)
        worker_heartbeat.run()
        self.assertEqual(self.client.get(url).status_code, 200)
        ServiceHeartbeat.objects.filter(name='worker').update(seen_at=timezone.now()+timedelta(minutes=10))
        self.assertEqual(self.client.get(url).status_code, 503)

    def test_database_outage_returns_generic_503(self):
        with patch('operations.views.ServiceHeartbeat.objects.filter',side_effect=OperationalError('private connection details')):
            response = self.client.get(reverse('background_health'))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status':'unhealthy'})


class TaskTrackingTests(TestCase):
    def task(self, retry=0):
        return SimpleNamespace(name='example.task', request=SimpleNamespace(retries=retry))

    def test_start_finish_and_retry_attempts_preserve_history(self):
        task_started(task=self.task(), task_id='test-id', args=['secret'])
        task_finished(task=self.task(), task_id='test-id', state='RETRY', retval=RuntimeError('secret message'))
        first = TaskExecution.objects.get()
        self.assertEqual(first.state, 'RETRY'); self.assertEqual(first.failure_type,'RuntimeError')
        self.assertIsNotNone(first.finished_at)
        task_started(task=self.task(1), task_id='test-id')
        task_finished(task=self.task(1), task_id='test-id', state='SUCCESS', retval={'private':'result'})
        self.assertEqual(TaskExecution.objects.count(),2)
        self.assertEqual(TaskExecution.objects.get(attempt=1).state,'SUCCESS')
        self.assertNotIn('secret', str(list(TaskExecution.objects.values())))
        self.assertNotIn('private', str(list(TaskExecution.objects.values())))

    def test_failed_task_retains_class_without_exception_message(self):
        task_started(task=self.task(),task_id='failed')
        task_finished(task=self.task(),task_id='failed',state='FAILURE',retval=ValueError('private email'))
        row = TaskExecution.objects.get()
        self.assertEqual((row.state,row.failure_type),('FAILURE','ValueError'))
        self.assertNotIn('private email', str(row.__dict__))

    def test_monitor_database_failure_does_not_stop_business_task(self):
        with patch('operations.task_tracking.TaskExecution.objects.update_or_create',side_effect=OperationalError('secret')):
            with self.assertLogs('operations.task_tracking',level='WARNING') as logs:
                task_started(task=self.task(),task_id='start')
                task_finished(task=self.task(),task_id='start',state='FAILURE')
        self.assertNotIn('secret', str(logs.output))

    def test_real_celery_execution_emits_tracking_signals_without_storing_results(self):
        from celery import shared_task
        @shared_task(name='operations.tests.synthetic_monitoring_task')
        def synthetic_task():
            return 'private result must not be stored in telemetry'
        result = synthetic_task.apply(task_id='signal-test', throw=True)
        self.assertTrue(result.successful())
        row = TaskExecution.objects.get(task_id='signal-test')
        self.assertEqual(row.state, 'SUCCESS')
        self.assertIsNotNone(row.finished_at)
        self.assertNotIn('private result', str(row.__dict__))

    def test_pruning_keeps_unfinished_and_recent_history(self):
        now = timezone.now()
        for key, finished in [('old',now-timedelta(days=31)),('new',now),('running',None)]:
            TaskExecution.objects.create(task_id=key,task_name='example',state='SUCCESS' if finished else 'STARTED',
                started_at=now-timedelta(days=32),finished_at=finished)
        self.assertEqual(prune_task_executions.run(),1)
        self.assertEqual(set(TaskExecution.objects.values_list('task_id',flat=True)),{'new','running'})
