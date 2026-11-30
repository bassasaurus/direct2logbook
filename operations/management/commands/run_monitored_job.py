from django.core.management.base import BaseCommand
from operations.cron_monitoring import run_job
from operations.maintenance import JOB_BY_NAME


class Command(BaseCommand):
    help = 'Run one registered cron command with a lock and Admin execution history.'

    def add_arguments(self, parser):
        parser.add_argument('job', choices=sorted(JOB_BY_NAME))

    def handle(self, *args, **options):
        run_job(options['job'], self.stdout, self.stderr)
