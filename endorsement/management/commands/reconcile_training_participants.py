from django.core.management.base import BaseCommand
from endorsement.participants import reconcile_verified_accounts


class Command(BaseCommand):
    help='Link existing training records to uniquely verified student/instructor accounts without changing signed documents.'

    def handle(self,**options):
        count=reconcile_verified_accounts()
        self.stdout.write(f'Linked {count} training participants. No signed documents were changed.')
