"""Rewrap encrypted profile fields before retiring an old key."""
from django.core.management.base import BaseCommand
from django.db import transaction
from endorsement.encryption import cipher
from profile.models import Profile

FIELDS = ('instructor_certificate_number', 'pilot_certificate_number', 'medical_issue_date',
          'first_class', 'second_class', 'third_class', 'over_40',
          'medical_warning_dismissed_for', 'web_reminder_preferences')


class Command(BaseCommand):
    help = 'Re-encrypt private profile values with the primary configured key. Preview unless --apply is supplied.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        cipher()
        changed = 0
        with transaction.atomic():
            for profile in Profile.objects.select_for_update().order_by('pk').iterator(chunk_size=100):
                before = {name:getattr(profile,name) for name in FIELDS}
                profile.save(update_fields=FIELDS)
                profile.refresh_from_db(fields=FIELDS)
                if before != {name:getattr(profile,name) for name in FIELDS}:
                    raise RuntimeError('Profile verification failed; transaction rolled back.')
                changed += 1
            if not options['apply']:
                transaction.set_rollback(True)
        action = 'Re-encrypted and verified' if options['apply'] else 'Preview: would re-encrypt and verify'
        self.stdout.write(f'{action} {changed} profile(s).')
