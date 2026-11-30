from datetime import date
from cryptography.fernet import Fernet
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings
from endorsement.encryption import encrypt_payload
from endorsement.endorsements import digest


@override_settings(SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()], SIGNATURE_ENCRYPTION_KEY_FILE='')
class IndependentEndorsementMigrationTests(TransactionTestCase):
    def tearDown(self):
        executor=MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_existing_linked_and_removed_flight_copies_remain_byte_identical(self):
        import uuid
        executor=MigrationExecutor(connection)
        before=[('signature','0008_rename_signed_endorsement'), ('flights','0090_aircraft_type_fifteen_characters')]
        executor.migrate(before)
        apps=executor.loader.project_state(before).apps
        User=apps.get_model('auth','User')
        Aircraft=apps.get_model('flights','Aircraft')
        Flight=apps.get_model('flights','Flight')
        Tail=apps.get_model('flights','TailNumber')
        Old=apps.get_model('signature','Endorsement')
        user=User.objects.create(username='migration-signed-copy')
        aircraft=Aircraft.objects.create(user_id=user.pk,aircraft_type='C172',aircraft_category='A',aircraft_class='SEL')
        tail=Tail.objects.create(user_id=user.pk,aircraft_id=aircraft.pk,registration='N12345',is_91=True)
        flight=Flight.objects.create(user_id=user.pk,aircraft_type_id=aircraft.pk,registration_id=tail.pk,
            date=date(2026,11,20),route='IAH-IAH',duration='1.5')
        payload={'document':{'kind':'BFR','completed_date':'2026-11-20'},'body':'Legacy signed endorsement',
            'strokes':[[[.1,.1],[.5,.3]]],'aspect_ratio':3,'flight_index':flight.pk,'signed_at':'2026-11-20T12:00:00+00:00'}
        encrypted=encrypt_payload({'endorsement':payload},user.pk)
        originals=[]
        for linked in (True,False):
            item=Old.objects.create(user_id=user.pk,flight_id=flight.pk if linked else None,flight_index=flight.pk,
                submission_id=uuid.uuid4(),kind='BFR',completed_date=date(2026,11,20),encrypted_data=encrypted,
                fingerprint=digest(payload),request_fingerprint='a'*64)
            originals.append((item.pk,item.flight_id))
        executor=MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        from endorsement.models import Endorsement
        for pk,flight_id in originals:
            item=Endorsement.objects.get(pk=pk)
            self.assertEqual(item.flight_id,flight_id)
            self.assertEqual(item.flight_index,flight.pk)
            self.assertEqual(item.encrypted_data,encrypted)
            self.assertEqual(item.request_fingerprint,'a'*64)
            self.assertEqual(item.signed_data,payload)
