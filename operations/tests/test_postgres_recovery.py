"""Real pg_dump/pg_restore drill on synthetic data; never contacts cloud storage."""
import json
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit, urlunsplit
import uuid

from cryptography.fernet import Fernet
from django.db import connection, connections, transaction, DatabaseError
from django.test import TransactionTestCase, override_settings
from psycopg2 import sql
import psycopg2

from endorsement import test_endorsements as fixtures, test_signing_security as security
from endorsement.endorsements import EndorsementForm, sign_endorsement
from endorsement.endorsement_pdf import endorsement_pdf
from endorsement.models import Endorsement
from flights.models import Flight, AllTotal
from profile.models import Profile


@override_settings(SECURE_SSL_REDIRECT=False,EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   SIGNATURE_ENCRYPTION_KEYS=[security.KEY],SIGNATURE_ENCRYPTION_KEY_FILE='')
class PostgreSQLRecoveryTests(TransactionTestCase):
    setUp=fixtures.EndorsementTests.setUp
    payload=fixtures.EndorsementTests.payload

    def test_dump_restore_preserves_encrypted_records_keys_hashes_pdfs_and_constraints(self):
        self.assertEqual(connection.vendor,'postgresql')
        self.assertTrue(connection.settings_dict['NAME'].startswith('test_'),'Restore drill requires a Django test database')
        self.assertIn(connection.settings_dict.get('HOST',''),('','localhost','127.0.0.1','::1'))
        tools={}
        for executable in ('pg_dump','pg_restore'):
            major=connection.pg_version//10000
            candidates=[Path(f'/usr/lib/postgresql/{major}/bin/{executable}'),
                        Path(f'/opt/homebrew/opt/postgresql@{major}/bin/{executable}')]
            tools[executable]=next((str(path) for path in candidates if path.is_file()),shutil.which(executable))
            self.assertIsNotNone(tools[executable],f'Install {executable} to run the recovery drill')
        # The signing fixture uses bulk_create; an ordinary valid save also
        # exercises the real stored-summary signal path before the backup.
        self.flight.pilot_in_command=True
        self.flight.save()
        profile=self.user.profile
        profile.set_signature_strokes([[[.1,.2],[.7,.5]]]);profile.pilot_certificate_number='1234567'
        profile.save()
        form=EndorsementForm(self.payload(),flight=self.flight,user=self.user)
        form,row,_=security.prepare_signing(self.user,form,dict(form.data))
        signed=sign_endorsement(self.user,self.flight,form,invitation=row)
        original=(signed.encrypted_data,signed.fingerprint,signed.signed_data)
        newer_key=Fernet.generate_key().decode()
        # No reusable signature on this second profile: its encrypted fields must
        # still be checked by recovery verification, even without endorsements.
        with override_settings(SIGNATURE_ENCRYPTION_KEYS=[newer_key,security.KEY]):
            other=Profile.objects.get(user=self.other)
            other.instructor_certificate_number='7654321CFI';other.over_40=True
            other.save(update_fields=['instructor_certificate_number','over_40'])
        target='d2l_recovery_'+uuid.uuid4().hex[:12]
        params=connection.get_connection_params();admin_params={**params,'dbname':'postgres'}
        alias='recovery_drill'
        original_databases=type(self).databases
        admin=psycopg2.connect(**admin_params);admin.autocommit=True
        created=False
        with TemporaryDirectory(prefix='d2l-recovery-') as folder:
            folder=Path(folder);folder.chmod(0o700)
            archive=folder/'synthetic.dump'
            env=os.environ.copy()
            for setting,var in [('HOST','PGHOST'),('PORT','PGPORT'),('USER','PGUSER'),('PASSWORD','PGPASSWORD')]:
                if connection.settings_dict.get(setting):env[var]=str(connection.settings_dict[setting])
            env['PGDATABASE']=connection.settings_dict['NAME']
            try:
                dump=subprocess.run([tools['pg_dump'],'--format=custom','--no-owner','--no-acl','--file',str(archive)],env=env,capture_output=True,timeout=90)
                self.assertEqual(dump.returncode,0,'Synthetic pg_dump failed; no credentials or SQL output printed')
                self.assertGreater(archive.stat().st_size,1000);archive.chmod(0o600)
                copied=folder/'downloaded.dump';shutil.copyfile(archive,copied)
                self.assertEqual(hashlib.sha256(archive.read_bytes()).digest(),hashlib.sha256(copied.read_bytes()).digest())
                broken=folder/'corrupt.dump';broken.write_bytes(copied.read_bytes()[:64])
                rejected=subprocess.run([tools['pg_restore'],'--list',str(broken)],env=env,capture_output=True,timeout=30)
                self.assertNotEqual(rejected.returncode,0,'Truncated backup unexpectedly passed archive verification')
                with admin.cursor() as cursor:cursor.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(target)))
                created=True
                restore=subprocess.run([tools['pg_restore'],'--exit-on-error','--no-owner','--no-acl','--dbname',target,str(copied)],
                                       env=env,capture_output=True,timeout=90)
                self.assertEqual(restore.returncode,0,'Synthetic pg_restore failed; no SQL output printed')
                connections.databases[alias]={**connection.settings_dict,'NAME':target}
                # Admit only this newly created disposable connection to Django's
                # test isolation guard, and remove it before test teardown.
                type(self).databases=frozenset({*original_databases,alias})
                with override_settings(SIGNATURE_ENCRYPTION_KEYS=[newer_key,security.KEY]):
                    copy=Endorsement.objects.using(alias).get(pk=signed.pk)
                    self.assertEqual((copy.encrypted_data,copy.fingerprint,copy.signed_data),original)
                    self.assertTrue(endorsement_pdf(copy).startswith(b'%PDF-'))
                    restored=Profile.objects.using(alias).get(user_id=self.user.pk)
                    self.assertTrue(restored.rendered_signature.startswith('data:image/png;base64,'))
                    self.assertEqual(restored.pilot_certificate_number,'1234567')
                    other=Profile.objects.using(alias).get(user_id=self.other.pk)
                    self.assertEqual(other.instructor_certificate_number,'7654321CFI');self.assertTrue(other.over_40)
                    self.assertEqual(str(Flight.objects.using(alias).get(pk=self.flight.pk).duration),'1.5')
                    self.assertEqual(str(AllTotal.objects.using(alias).get(user_id=self.user.pk,total='All').total_time),'1.5')
                    with self.assertRaises(DatabaseError),transaction.atomic(using=alias):
                        Endorsement.objects.using(alias).filter(pk=signed.pk).update(fingerprint='0'*64)
                keyfile=folder/'restored.keys'
                url=urlsplit(os.environ['DATABASE_URL'])
                check_env={**env,'DATABASE_URL':urlunsplit(url._replace(path='/'+target)),
                           'DJANGO_SETTINGS_MODULE':'logbook.settings_ci'}
                root=Path(__file__).resolve().parents[2]
                before=list(Endorsement.objects.using(alias).values_list('pk','encrypted_data','fingerprint'))
                for keys,valid in [([newer_key,security.KEY],True),([security.KEY],False),([newer_key],False),([Fernet.generate_key().decode()],False)]:
                    keyfile.write_text('\n'.join(keys)+'\n');keyfile.chmod(0o600)
                    result=subprocess.run([sys.executable,str(root/'manage.py'),'verify_signature_recovery','--key-file',str(keyfile)],
                                          env=check_env,cwd=root,capture_output=True,text=True,timeout=60)
                    self.assertEqual(result.returncode==0,valid,'Recovery accepted an incomplete key ring or rejected a complete one')
                    self.assertNotIn('1234567',result.stdout+result.stderr)
                    self.assertNotIn('7654321CFI',result.stdout+result.stderr)
                    for key in keys:self.assertNotIn(key,result.stdout+result.stderr)
                    self.assertEqual(list(Endorsement.objects.using(alias).values_list('pk','encrypted_data','fingerprint')),before)
            finally:
                if alias in connections:
                    connections[alias].close()
                    del connections[alias]
                    connections.databases.pop(alias,None)
                type(self).databases=original_databases
                if created:
                    with admin.cursor() as cursor:cursor.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(target)))
                admin.close()
