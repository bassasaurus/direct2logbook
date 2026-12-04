from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Queue bounded training recovery and expiry checks on the existing worker.'

    def handle(self, **options):
        if getattr(settings, 'LOCAL_RESTORE_MODE', False):
            raise CommandError('Scheduled training recovery is disabled for restored local data.')
        from endorsement.tasks import recover_training_requests_task
        try:
            recover_training_requests_task.apply_async(retry=False,expires=600)
        except Exception:
            raise CommandError('Training recovery could not be queued; pending records remain available for retry.') from None
        self.stdout.write('Training email recovery, expiry checks, and account linking queued for the existing worker.')
