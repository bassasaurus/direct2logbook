from cryptography.fernet import Fernet
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings
from endorsement.encryption import encrypt_payload
from endorsement.rendering import render_signature

KEY = Fernet.generate_key().decode()


@override_settings(SIGNATURE_ENCRYPTION_KEYS=[KEY], SIGNATURE_ENCRYPTION_KEY_FILE='')
class ProfileSignatureMigrationTests(TransactionTestCase):
    def test_ciphertext_and_legacy_image_move_safely_and_reverse_without_losing_data(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        before = [('profile','0025_profile_default_operating_rule'),('signature','0026_lesson_records_without_email_delivery')]
        after = [('signature','0027_delete_signature')]
        executor.migrate(before)
        old = executor.loader.project_state(before).apps
        User, Profile, Signature = (old.get_model('auth','User'), old.get_model('profile','Profile'), old.get_model('signature','Signature'))
        try:
            users = [User.objects.create(username=name) for name in ('encrypted-old','image-old')]
            for user in users:Profile.objects.create(user_id=user.pk,company='Keep Profile Data')
            strokes = [[[.1,.3],[.4,.7],[.8,.2]]]
            token = encrypt_payload({'strokes':strokes,'aspect_ratio':3},users[0].pk)
            image = render_signature(strokes)
            Signature.objects.create(user_id=users[0].pk,encrypted_data=token)
            Signature.objects.create(user_id=users[1].pk,signature=image)
            MigrationExecutor(connection).migrate(after)
            from profile.models import Profile as CurrentProfile
            first, second = [CurrentProfile.objects.only('encrypted_signature', 'company', 'user_id').get(user_id=user.pk) for user in users]
            self.assertEqual(first.encrypted_signature,token)
            self.assertEqual(first.rendered_signature,image)
            self.assertEqual(second.rendered_signature,image)
            self.assertNotIn(image,second.encrypted_signature)
            self.assertEqual(first.company,'Keep Profile Data')
            self.assertNotIn('signature_signature',connection.introspection.table_names())
            MigrationExecutor(connection).migrate(before)
            self.assertEqual(Signature.objects.get(user_id=users[0].pk).encrypted_data,token)
            self.assertFalse(Signature.objects.exclude(signature=None).exclude(signature='').exists())
        finally:
            MigrationExecutor(connection).migrate(latest)
            from django.contrib.auth import get_user_model
            get_user_model().objects.filter(username__in=['encrypted-old','image-old']).delete()
