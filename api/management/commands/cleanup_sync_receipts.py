from django.core.management.base import BaseCommand
from api.sync_receipts import prune_receipts, RECEIPT_RETENTION_DAYS


class Command(BaseCommand):
    help = 'Remove sync response payloads older than 90 days, retaining operation identities to prevent duplicate writes.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Report eligible receipts without changing them.')

    def handle(self, *args, **options):
        count = prune_receipts(dry_run=options['dry_run'])
        verb = 'Would clear' if options['dry_run'] else 'Cleared'
        self.stdout.write(f'{verb} {count} sync response payload(s) older than {RECEIPT_RETENTION_DAYS} days. Duplicate-protection records retained.')
