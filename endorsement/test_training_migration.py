"""Existing signed bytes must survive the shared-record schema upgrade."""
from datetime import date
from uuid import uuid4
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class SharedTrainingMigrationTests(TransactionTestCase):
    def test_existing_student_and_instructor_records_keep_their_signed_bytes(self):
        target=[('signature','0042_training_participant_reconciliation')]
        executor=MigrationExecutor(connection)
        try:
            executor.migrate([('signature','0037_ground_training')])
            old=executor.loader.project_state([('signature','0037_ground_training')]).apps
            User=old.get_model('auth','User');Record=old.get_model('signature','Endorsement')
            user=User.objects.create(username='legacy-training')
            ids=[]
            for issuing in (False,True):
                item=Record.objects.create(user_id=user.pk,kind='BFR',completed_date=date(2026,12,1),
                    submission_id=uuid4(),issuing_instructor=issuing,encrypted_data='unchanged encrypted historical bytes',
                    fingerprint='a'*64,request_fingerprint='b'*64)
                ids.append(item.pk)
            executor=MigrationExecutor(connection);executor.migrate(target)
            current=executor.loader.project_state(target).apps.get_model('signature','Endorsement')
            student,instructor=[current.objects.get(pk=pk) for pk in ids]
            for item in (student,instructor):
                self.assertEqual(item.encrypted_data,'unchanged encrypted historical bytes')
                self.assertEqual(item.fingerprint,'a'*64)
                self.assertEqual(item.encryption_owner_id,user.pk)
                self.assertEqual(item.user_id,user.pk)
            self.assertEqual(student.student_user_id,user.pk);self.assertTrue(student.student_linked)
            self.assertIsNone(student.instructor_user_id);self.assertFalse(student.instructor_linked)
            self.assertEqual(instructor.instructor_user_id,user.pk);self.assertTrue(instructor.instructor_linked)
            self.assertIsNone(instructor.student_user_id);self.assertFalse(instructor.student_linked)
        finally:
            MigrationExecutor(connection).migrate(target)
