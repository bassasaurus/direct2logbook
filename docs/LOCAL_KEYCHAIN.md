# Local restored-database encryption in macOS Keychain

This is an explicit local-development option. It does not change production
key management, Apple sign-in, or iOS build-signing certificates.

Compile the small helper from `operations/keychain_helper.swift` to a stable,
user-owned executable path outside the source checkout. Store the existing
private key file with `d2l-keychain-helper store /absolute/path/to/private-key-file`.
The key bytes are never command arguments. The helper verifies the saved value.
The item uses service `com.direct2logbook.local-data-encryption` and the current
macOS username as its account. It uses the user's default keychain and its normal
access controls; it does not grant all applications access.

Set `LOCAL_RESTORE_KEYCHAIN_HELPER` in the private local environment to the
absolute helper executable path. With `logbook.settings_local_restore`, Django
loads the keyring at startup and uses it instead of plaintext environment keys or
a key file. Other settings profiles keep their existing behavior. Production
credentials and key bytes must not be committed.

Unlock the login keychain and approve the helper if macOS requests access. An
unavailable item, denied access, invalid keyring, or timeout stops startup with
a generic error that does not echo secrets. An unlocked Django process retains
its loaded keyring in memory until it exits. Test a restart and encrypted-record
reads before removing the original local key file. Preserve production recovery
keys independently; this local item is not their only recovery copy.
