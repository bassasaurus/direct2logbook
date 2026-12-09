from datetime import date
from importlib import import_module
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, FieldError
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient
from profile.models import Profile
from endorsement.encryption import SignatureDecryptionError
from endorsement.endorsements import EndorsementForm

KEY = Fernet.generate_key().decode()


@override_settings(SECURE_SSL_REDIRECT=False, SIGNATURE_ENCRYPTION_KEYS=[KEY], SIGNATURE_ENCRYPTION_KEY_FILE='')
class PrivateProfileTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('encrypted-private-profile', email='pilot@example.test')
        self.user.profile.free_access = True
        self.user.profile.save(update_fields=['free_access'])
        self.client.force_login(self.user)

    def raw(self):
        with connection.cursor() as cursor:
            cursor.execute('SELECT instructor_certificate_number, pilot_certificate_number, medical_issue_date, first_class, second_class, third_class, over_40 FROM profile_profile WHERE user_id = %s', [self.user.pk])
            return cursor.fetchone()

    def test_all_private_fields_are_ciphertext_but_keep_native_python_types(self):
        profile = Profile.objects.get(user=self.user)
        profile.instructor_certificate_number = '7654321CFI'
        profile.pilot_certificate_number = '1234567'
        profile.medical_issue_date = date(2026, 10, 12)
        profile.first_class = True
        profile.over_40 = True
        profile.medical_warning_dismissed_for = date(2027,10,31)
        profile.web_reminder_preferences = {'medical':{'due':'2027-10-31','hidden_until_red':True}}
        profile.save()
        raw = self.raw()
        self.assertTrue(all(value.startswith('enc:v1:') for value in raw))
        self.assertNotIn('7654321CFI', str(raw)); self.assertNotIn('2026-10-12', str(raw))
        profile.refresh_from_db()
        self.assertEqual(profile.instructor_certificate_number, '7654321CFI')
        self.assertEqual(profile.pilot_certificate_number, '1234567')
        self.assertEqual(profile.medical_issue_date, date(2026, 10, 12))
        self.assertIs(profile.first_class, True); self.assertIs(profile.over_40, True)
        self.assertIs(profile.second_class, False)
        self.assertEqual(profile.medical_warning_dismissed_for, date(2027,10,31))
        self.assertEqual(profile.web_reminder_preferences['medical']['due'], '2027-10-31')
        with connection.cursor() as cursor:
            cursor.execute('SELECT medical_warning_dismissed_for, web_reminder_preferences FROM profile_profile WHERE user_id=%s',[self.user.pk])
            self.assertTrue(all(value.startswith('enc:v1:') for value in cursor.fetchone()))
        self.assertEqual(Profile.objects.values_list('medical_issue_date', flat=True).get(user=self.user), date(2026,10,12))

    def test_updates_bulk_writes_and_blank_values_are_encrypted(self):
        Profile.objects.filter(user=self.user).update(instructor_certificate_number='1111111CFI', first_class=True)
        self.assertTrue(all(value.startswith('enc:v1:') for value in self.raw()))
        profile = Profile.objects.get(user=self.user)
        self.assertEqual(profile.instructor_certificate_number,'1111111CFI')
        profile.pilot_certificate_number='';profile.save(update_fields=['pilot_certificate_number'])
        profile.refresh_from_db();self.assertEqual(profile.pilot_certificate_number,'')
        with self.assertRaises(FieldError):
            list(Profile.objects.filter(first_class=True))

    def test_wrong_keys_corruption_and_cross_field_tokens_fail_closed(self):
        raw = self.raw()
        for certificate in ['plain text', raw[2]]:
            with connection.cursor() as cursor:
                cursor.execute('UPDATE profile_profile SET instructor_certificate_number=%s WHERE user_id=%s',[certificate,self.user.pk])
            with self.assertRaises(SignatureDecryptionError):
                Profile.objects.get(user=self.user)
        with connection.cursor() as cursor:
            cursor.execute('UPDATE profile_profile SET instructor_certificate_number=%s WHERE user_id=%s',[raw[0],self.user.pk])
        with override_settings(SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()]):
            with self.assertRaises(SignatureDecryptionError): Profile.objects.get(user=self.user)
        with override_settings(SIGNATURE_ENCRYPTION_KEYS=[]):
            with self.assertRaises(ImproperlyConfigured): Profile.objects.get(user=self.user)

    def test_rotation_can_read_old_values_and_new_writes_use_the_new_key(self):
        new_key=Fernet.generate_key().decode()
        from django.core.management import call_command
        from io import StringIO
        before = self.raw()
        with override_settings(SIGNATURE_ENCRYPTION_KEYS=[new_key,KEY]):
            call_command('reencrypt_profile_fields', stdout=StringIO())
            self.assertEqual(self.raw(), before)
            profile=Profile.objects.get(user=self.user)
            profile.pilot_certificate_number='1234567';profile.save(update_fields=['pilot_certificate_number'])
            call_command('reencrypt_profile_fields', apply=True, stdout=StringIO())
        with override_settings(SIGNATURE_ENCRYPTION_KEYS=[new_key]):
            self.assertEqual(Profile.objects.get(user=self.user).pilot_certificate_number,'1234567')

    def test_pilot_setting_prefills_only_the_users_own_unsigned_endorsements(self):
        response=self.client.post(reverse('settings'),{'section':'pilot_certificate','pilot_certificate_number':' 1234567 '})
        self.assertEqual(response.status_code,302)
        self.assertNotIn('1234567',self.raw()[1])
        user=get_user_model().objects.get(pk=self.user.pk)
        own=EndorsementForm(user=user,details_only=True,initial={'kind':'A03'})
        self.assertEqual(own['pilot_certificate'].value(),'1234567')
        instructor=EndorsementForm(user=user,details_only=True,initial={'kind':'A03','issuing_instructor':True})
        self.assertEqual(instructor['pilot_certificate'].value(),'')
        existing=EndorsementForm(user=user,details_only=True,initial={'kind':'A03','pilot_certificate':'9999999'})
        self.assertEqual(existing['pilot_certificate'].value(),'9999999')
        self.assertContains(self.client.get(reverse('settings')), 'Stored as Encrypted Data.')

    def test_deployment_verification_checks_raw_storage_and_actual_decryption(self):
        from io import StringIO
        from django.core.management import call_command, CommandError
        output=StringIO(); call_command('check_private_profile_fields', stdout=output)
        self.assertIn('Verified encrypted profile fields for 1 profile(s)',output.getvalue())
        for value in ('plaintext', 'enc:v1:corrupted'):
            with connection.cursor() as cursor:
                cursor.execute('UPDATE profile_profile SET instructor_certificate_number=%s WHERE user_id=%s',[value,self.user.pk])
            with self.assertRaises(CommandError): call_command('check_private_profile_fields', stdout=StringIO())

    def test_encryption_notes_are_attached_to_each_affected_field(self):
        from profile.forms import MedicalForm, CfiFeaturesForm, PilotCertificateForm
        for form, names in ((MedicalForm(instance=self.user.profile), ['medical_issue_date','first_class','second_class','third_class','over_40']),
            (CfiFeaturesForm(instance=self.user.profile), ['instructor_certificate_number']),
            (PilotCertificateForm(instance=self.user.profile), ['pilot_certificate_number'])):
            for name in names:
                self.assertEqual(form.fields[name].help_text, 'Stored as Encrypted Data.')

    def test_api_instructor_settings_still_roundtrip_authorized_values(self):
        api=APIClient();api.force_authenticate(self.user)
        response=api.patch(reverse('mobile_instructor_settings'),{'cfi_features_enabled':True,'instructor_kind':'flight_instructor','instructor_certificate_number':'7654321CFI'},format='json')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['instructor_certificate_number'],'7654321CFI')
        self.assertNotIn('7654321CFI',self.raw()[0])


from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


@override_settings(SIGNATURE_ENCRYPTION_KEYS=[KEY], SIGNATURE_ENCRYPTION_KEY_FILE='')
class PrivateProfileMigrationTests(TransactionTestCase):
    def test_migration_encrypts_existing_values_and_can_restore_their_original_types(self):
        before = [('profile','0032_alter_reminder_ipc_category')]
        after = [('profile','0033_encrypt_private_profile_fields')]
        executor = MigrationExecutor(connection)
        executor.migrate(before)
        try:
            apps = executor.loader.project_state(before).apps
            user = apps.get_model('auth','User').objects.create(username='legacy-private-values')
            profile = apps.get_model('profile','Profile').objects.create(user_id=user.pk,
                instructor_certificate_number='7654321CFI', medical_issue_date=date(2020,2,29),
                first_class=True, second_class=False, third_class=False, over_40=True,
                medical_warning_dismissed_for=date(2021,2,28), web_reminder_preferences={'medical':{'due':'2021-02-28'}})
            executor = MigrationExecutor(connection);executor.migrate(after)
            # Exercise current encrypted field decoding against only columns present
            # at this historical migration, excluding later setup preferences.
            current = Profile.objects.only('instructor_certificate_number', 'medical_issue_date',
                'first_class', 'second_class', 'over_40', 'pilot_certificate_number',
                'medical_warning_dismissed_for', 'web_reminder_preferences', 'user_id').get(pk=profile.pk)
            self.assertEqual(current.instructor_certificate_number,'7654321CFI')
            self.assertEqual(current.medical_issue_date,date(2020,2,29))
            self.assertIs(current.first_class,True);self.assertIs(current.second_class,False)
            self.assertIs(current.over_40,True);self.assertEqual(current.pilot_certificate_number,'')
            self.assertEqual(current.medical_warning_dismissed_for,date(2021,2,28))
            self.assertEqual(current.web_reminder_preferences,{'medical':{'due':'2021-02-28'}})
            with connection.cursor() as cursor:
                cursor.execute('SELECT instructor_certificate_number, medical_issue_date, first_class, over_40, pilot_certificate_number FROM profile_profile WHERE id=%s',[profile.pk])
                self.assertTrue(all(value.startswith('enc:v1:') for value in cursor.fetchone()))
            executor = MigrationExecutor(connection);executor.migrate(before)
            old = executor.loader.project_state(before).apps.get_model('profile','Profile').objects.get(pk=profile.pk)
            self.assertEqual(old.instructor_certificate_number,'7654321CFI')
            self.assertEqual(old.medical_issue_date,date(2020,2,29))
            self.assertIs(old.first_class,True);self.assertIs(old.over_40,True)
            self.assertEqual(old.medical_warning_dismissed_for,date(2021,2,28))
            self.assertEqual(old.web_reminder_preferences,{'medical':{'due':'2021-02-28'}})
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
