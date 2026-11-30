"""Encrypt legacy images or rotate existing ciphertext without changing handwriting."""
from django.core.management.base import BaseCommand
from django.db import transaction
from endorsement.models import Endorsement
from profile.models import Profile
from endorsement.encryption import cipher, decrypt_payload, encrypt_payload


class Command(BaseCommand):
    help = 'Encrypt legacy signatures. Defaults to preview; --apply writes; --rotate re-encrypts existing records.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--rotate', action='store_true')

    def handle(self, *args, **options):
        cipher()  # Validate configuration even when there are no signatures to migrate.
        cipher()  # Check key availability before changing any records.
        changed = 0
        with transaction.atomic():
            for item in Profile.objects.select_for_update().exclude(encrypted_signature='').order_by('pk').iterator(chunk_size=100):
                before = item.rendered_signature
                if options['rotate']:
                    data = decrypt_payload(item.encrypted_signature, item.user_id)
                    payload = {k:v for k,v in data.items() if k not in ('version','user_id')}
                    item.encrypted_signature = encrypt_payload(payload, item.user_id)
                    item.save(update_fields=['encrypted_signature'])
                    changed += 1
                if item.rendered_signature != before:
                    raise RuntimeError('Signature verification failed; transaction rolled back.')
            if options['rotate']:
                for item in Endorsement.objects.select_for_update().order_by('pk').iterator(chunk_size=100):
                    before = item.signed_data
                    token = encrypt_payload({'endorsement': before}, item.user_id)
                    Endorsement.objects.filter(pk=item.pk).update(encrypted_data=token)
                    item.encrypted_data = token
                    if item.signed_data != before:
                        raise RuntimeError('Endorsement verification failed; transaction rolled back.')
                    changed += 1
            if not options['apply']:
                transaction.set_rollback(True)
        verb = 'Encrypted and verified' if options['apply'] else 'Preview: would encrypt and verify'
        self.stdout.write(f'{verb} {changed} signature(s).')
