"""Fast synthetic fixtures must not change the live password policy."""
from unittest import skipUnless

from django.conf import global_settings, settings
from django.contrib.auth.hashers import check_password, get_hasher, make_password
from django.test import SimpleTestCase

from logbook import settings as production_settings


class CIPasswordPolicyTests(SimpleTestCase):
    @skipUnless(settings.SETTINGS_MODULE == 'logbook.settings_ci', 'CI settings only')
    def test_synthetic_passwords_use_fast_hashing_and_still_reject_wrong_passwords(self):
        self.assertEqual(get_hasher().algorithm, 'md5')
        encoded = make_password('Synthetic-password-42')
        self.assertTrue(check_password('Synthetic-password-42', encoded))
        self.assertFalse(check_password('Wrong-password', encoded))

    def test_production_password_policy_does_not_use_the_ci_hasher(self):
        hashers = getattr(production_settings, 'PASSWORD_HASHERS', global_settings.PASSWORD_HASHERS)
        self.assertNotIn('django.contrib.auth.hashers.MD5PasswordHasher', hashers)

    @skipUnless(settings.SETTINGS_MODULE == 'logbook.settings_ci', 'CI settings only')
    def test_production_format_passwords_remain_verifiable_in_ci(self):
        encoded = make_password('Production-format-fixture', hasher='pbkdf2_sha256')
        self.assertTrue(check_password('Production-format-fixture', encoded))
        self.assertFalse(check_password('Wrong-password', encoded))
