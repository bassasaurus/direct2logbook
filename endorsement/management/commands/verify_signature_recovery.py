"""Read-only restore drill against an isolated restored database and key backup."""
import stat
import os
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from django.test.utils import override_settings
from endorsement.encryption import decrypt_payload, cipher
from endorsement.models import Endorsement
from profile.models import Profile
from endorsement.endorsement_pdf import endorsement_pdf


class Command(BaseCommand):
    help = 'Read-only verification of backed-up keys against private profile fields, signatures, hashes and PDF exports. Never prints keys or private contents.'

    def add_arguments(self, parser):
        parser.add_argument('--key-file', required=True, help='Private restored key file (all historical keys, newest first).')

    def handle(self, *args, **options):
        path = Path(options['key_file']).expanduser()
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise CommandError('Use an owner-only regular key file (chmod 600), not a symlink.')
            with override_settings(SIGNATURE_ENCRYPTION_KEYS=[], SIGNATURE_ENCRYPTION_KEY_FILE=str(path)):
                cipher()
                count = 0
                profiles = 0
                # Loading every profile authenticates its encrypted fields too.
                # A certificate/medical-only profile may require a historical key
                # even when it has no reusable signature or signed endorsements.
                for item in Profile.objects.iterator():
                    profiles += 1
                    if not item.encrypted_signature:
                        continue
                    decrypt_payload(item.encrypted_signature, item.user_id)
                    if not item.rendered_signature:
                        raise ValueError('Signature rendering failed.')
                    count += 1
                endorsements = 0
                for item in Endorsement.objects.iterator():
                    item.signed_data  # Authenticated decryption and bound SHA-256 check.
                    if not endorsement_pdf(item).startswith(b'%PDF-'):
                        raise ValueError('PDF rendering failed.')
                    endorsements += 1
        except CommandError:
            raise
        except Exception:
            # Exception details could contain secrets, user data, or key paths.
            raise CommandError('Recovery verification failed. Check the restored database and complete historical key set; no records were changed.') from None
        self.stdout.write(f'Verified {count} encrypted signatures and {endorsements} endorsements (integrity and PDF exports); private fields checked on {profiles} profiles. No records changed.')
