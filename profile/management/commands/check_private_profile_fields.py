"""Fail deployment before startup if private profile data is unreadable/plaintext."""
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from endorsement.encryption import SignatureDecryptionError
from profile.models import Profile
from .reencrypt_profile_fields import FIELDS


class Command(BaseCommand):
    help = 'Read-only verification of encrypted profile columns and the active key ring.'

    def handle(self, *args, **options):
        quote = connection.ops.quote_name
        conditions = ' OR '.join(f'({quote(name)} IS NOT NULL AND {quote(name)} NOT LIKE %s)' for name in FIELDS)
        with connection.cursor() as cursor:
            cursor.execute(f'SELECT COUNT(*) FROM {quote(Profile._meta.db_table)} WHERE {conditions}', ['enc:v1:%'] * len(FIELDS))
            if cursor.fetchone()[0]:
                raise CommandError('Unencrypted private profile values found. Services must remain stopped.')
        try:
            count = sum(1 for item in Profile.objects.only('pk', *FIELDS).iterator(chunk_size=100))
        except (ImproperlyConfigured, SignatureDecryptionError, ValidationError) as error:
            raise CommandError('Private profile values cannot be decrypted with the configured key. Services must remain stopped.') from error
        self.stdout.write(f'Verified encrypted profile fields for {count} profile(s).')
