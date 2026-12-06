import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured
from operations.local_keychain import load_encryption_keys


class LocalKeychainTests(TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.helper = Path(self.folder.name) / 'helper'
        self.helper.write_text('test helper')
        self.helper.chmod(0o700)
        self.key = Fernet.generate_key().decode()
        platform = patch('operations.local_keychain.sys.platform', 'darwin')
        platform.start()
        self.addCleanup(platform.stop)

    @patch('operations.local_keychain.subprocess.run')
    def test_reads_rotated_keys_without_passing_secrets_in_arguments(self, run):
        second = Fernet.generate_key().decode()
        run.return_value = SimpleNamespace(returncode=0, stdout=f'{self.key}\n{second}\n{self.key}\n'.encode())
        self.assertEqual(load_encryption_keys(str(self.helper)), [self.key, second])
        self.assertEqual(run.call_args.args[0], [str(self.helper), 'read'])
        self.assertTrue(run.call_args.kwargs['capture_output'])

    @patch('operations.local_keychain.subprocess.run')
    def test_denied_access_does_not_disclose_output(self, run):
        run.return_value = SimpleNamespace(returncode=1, stdout=self.key.encode(), stderr=self.key.encode())
        with self.assertRaises(ImproperlyConfigured) as error:
            load_encryption_keys(str(self.helper))
        self.assertNotIn(self.key, str(error.exception))

    @patch('operations.local_keychain.subprocess.run')
    def test_invalid_or_empty_keyring_fails_closed(self, run):
        for value in (b'', b'invalid-key', b'\xff'):
            with self.subTest(value=value):
                run.return_value = SimpleNamespace(returncode=0, stdout=value)
                with self.assertRaises(ImproperlyConfigured):
                    load_encryption_keys(str(self.helper))

    @patch('operations.local_keychain.subprocess.run')
    def test_timeout_is_safe_and_actionable(self, run):
        run.side_effect = subprocess.TimeoutExpired('helper', 20, output=self.key)
        with self.assertRaises(ImproperlyConfigured) as error:
            load_encryption_keys(str(self.helper))
        self.assertNotIn(self.key, str(error.exception))

    @patch('operations.local_keychain.subprocess.run')
    def test_rejects_group_writable_helpers_before_execution(self, run):
        self.helper.chmod(0o770)
        with self.assertRaises(ImproperlyConfigured):
            load_encryption_keys(str(self.helper))
        run.assert_not_called()

    @patch('operations.local_keychain.sys.platform', 'linux')
    def test_explicit_keychain_use_is_rejected_off_macos(self):
        with self.assertRaises(ImproperlyConfigured):
            load_encryption_keys(str(self.helper))
