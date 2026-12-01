"""Transparent encryption for profile values that never need database searches."""
import json
from datetime import date
from django.db import models
from django.core.exceptions import FieldError
from endorsement.encryption import cipher, SignatureDecryptionError
from cryptography.fernet import InvalidToken

PREFIX = 'enc:v1:'


def encrypt_value(name, value):
    if isinstance(value, date):
        value = value.isoformat()
    payload = json.dumps({'version':1, 'purpose':'profile.'+name, 'value':value}, separators=(',', ':'), allow_nan=False)
    return PREFIX + cipher().encrypt(payload.encode()).decode()


def decrypt_value(name, value):
    try:
        if not isinstance(value, str) or not value.startswith(PREFIX):
            raise ValueError('Missing encrypted envelope')
        payload = json.loads(cipher().decrypt(value[len(PREFIX):].encode()))
        if payload.get('version') != 1 or payload.get('purpose') != 'profile.'+name:
            raise ValueError('Incorrect encrypted envelope')
        return payload['value']
    except (InvalidToken, ValueError, TypeError, KeyError) as error:
        raise SignatureDecryptionError('Saved profile information could not be decrypted.') from error


class EncryptedProfileField:
    def get_internal_type(self):
        # PostgreSQL must use explicit text casts when reversing date/bool migrations.
        return 'TextField'

    def db_type(self, connection):
        return 'text'

    def cast_db_type(self, connection):
        return 'text'

    def get_db_prep_value(self, value, connection, prepared=False):
        if value is None:
            return None
        return encrypt_value(self.name, self.to_python(value))

    def from_db_value(self, value, expression, connection):
        return None if value is None else self.to_python(decrypt_value(self.name, value))

    def formfield(self, **kwargs):
        kwargs.setdefault('help_text', 'Stored as Encrypted Data.')
        return super().formfield(**kwargs)

    def get_lookup(self, lookup_name):
        if lookup_name != 'isnull':
            raise FieldError('Encrypted profile fields cannot be searched in the database.')
        return super().get_lookup(lookup_name)

    def get_transform(self, name):
        raise FieldError('Encrypted profile fields cannot be transformed in database queries.')


class EncryptedCharField(EncryptedProfileField, models.CharField):
    pass


class EncryptedDateField(EncryptedProfileField, models.DateField):
    pass


class EncryptedBooleanField(EncryptedProfileField, models.BooleanField):
    pass


class EncryptedJSONField(EncryptedProfileField, models.JSONField):
    pass
