from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

MODULE = 'operations.management.commands.scheduled_database_backup'


class ScheduledBackupTests(SimpleTestCase):
    def setUp(self):
        self.output = StringIO()
        patcher = patch(MODULE + '.call_command')
        self.call_command = patcher.start()
        self.addCleanup(patcher.stop)

    def run_job(self):
        call_command('scheduled_database_backup', stdout=self.output, stderr=self.output)

    def test_success_runs_backup_then_retention(self):
        self.run_job()
        self.assertEqual([item.args[0] for item in self.call_command.call_args_list],
                         ['backup_database', 'prune_database_backups'])
        self.assertTrue(self.call_command.call_args.kwargs['apply'])

    def test_backup_failure_skips_retention(self):
        self.call_command.side_effect = CommandError('Backup failed')
        with self.assertRaisesMessage(CommandError, 'Backup failed'):
            self.run_job()
        self.assertEqual(self.call_command.call_count, 1)

    def test_retention_failure_is_propagated(self):
        self.call_command.side_effect = [None, CommandError('Retention failed')]
        with self.assertRaisesMessage(CommandError, 'Retention failed'):
            self.run_job()
        self.assertEqual(self.call_command.call_count, 2)

    def test_unexpected_failure_is_sanitized(self):
        self.call_command.side_effect = RuntimeError('private details')
        with self.assertRaisesMessage(CommandError, 'Scheduled backup failed.') as raised:
            self.run_job()
        self.assertNotIn('private details', str(raised.exception))

    @override_settings(DEBUG=False, DB_BACKUP_SENTRY_MONITOR_SLUG='daily-database-backup')
    def test_legacy_monitor_setting_cannot_send_sentry_checkins(self):
        with patch('sentry_sdk.crons.capture_checkin') as checkin, patch('sentry_sdk.flush') as flush:
            self.run_job()
        self.assertEqual(self.call_command.call_count, 2)
        checkin.assert_not_called()
        flush.assert_not_called()
