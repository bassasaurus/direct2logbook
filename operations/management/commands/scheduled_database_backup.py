"""Run verified backups and retention; cron status is monitored in Django Admin."""
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Run verified backup and retention together. Scheduled-job monitoring lives in Django Admin.'

    def handle(self, *args, **options):
        try:
            call_command('backup_database', stdout=self.stdout, stderr=self.stderr)
            call_command('prune_database_backups', apply=True, stdout=self.stdout, stderr=self.stderr)
        except CommandError:
            raise
        except Exception:
            # Child commands retain their existing failure alerts.
            raise CommandError('Scheduled backup failed. Inspect the backup and retention configuration.') from None
