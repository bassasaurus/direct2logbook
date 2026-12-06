"""Opt-in macOS Keychain access for a restored local development database."""
import os
from pathlib import Path
import stat
import subprocess
import sys

from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured


def load_encryption_keys(helper):
    if sys.platform != 'darwin':
        raise ImproperlyConfigured('Local Keychain encryption is available only on macOS.')
    path = Path(helper)
    try:
        info = path.stat()
        if (not path.is_absolute() or not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid() or info.st_mode & 0o022
                or not os.access(path, os.X_OK)):
            raise ValueError()
    except (OSError, ValueError):
        raise ImproperlyConfigured('Configure a private, user-owned local Keychain helper executable.') from None
    try:
        result = subprocess.run([str(path), 'read'], capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        raise ImproperlyConfigured('Local Keychain access failed. Unlock your login keychain and allow the helper, then restart.') from None
    if result.returncode:
        # Never include helper output: it may contain encryption keys.
        raise ImproperlyConfigured('Local Keychain access failed. Unlock your login keychain and allow the helper, then restart.')
    try:
        keys = list(dict.fromkeys(key.strip() for key in result.stdout.decode('utf-8').splitlines() if key.strip()))
        if not keys:
            raise ValueError()
        for key in keys:
            Fernet(key.encode())
    except (UnicodeError, ValueError, TypeError):
        raise ImproperlyConfigured('The local Keychain item does not contain a valid encryption keyring.') from None
    return keys
