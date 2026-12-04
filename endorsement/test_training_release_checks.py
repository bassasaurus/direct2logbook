"""Participant identity, queue outages, and lost signing responses across both clients."""
import json
from datetime import timedelta
from unittest.mock import patch
from allauth.account.models import EmailAddress
from allauth.account.signals import email_confirmed
from django.contrib.auth.models import User
from django.core import mail
from django.urls import reverse
from django.utils import timezone
from . import test_shared_training as shared
from .test_async_custody import SigningFixtures
from .models import Endorsement, EndorsementInvitation, TrainingParticipantReconciliation
from .participants import reconcile_account


class TrainingReleaseChecks(SigningFixtures):
    enable = shared.SharedTrainingTests.enable
    invite_record = shared.SharedTrainingTests.invite_record
    finish = shared.SharedTrainingTests.finish
    received_ids = shared.SharedTrainingTests.received_ids
    issued_ids = shared.SharedTrainingTests.issued_ids

    def drawing(self):
        return {'strokes':[[[.1,.2],[.7,.5]]],'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'signing_timezone':'America/Chicago','consent':True}

    def path(self,row):
        return f'/api/mobile/instructor/invitations/{row.pk}/sign/'

    def test_unverified_recipient_cannot_claim_or_sign_then_verification_links_once(self):
        row=self.invite_record('GND',verified=False)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(self.path(row)).status_code,404)
        self.assertEqual(self.api.post(self.path(row),self.drawing(),format='json').status_code,404)
        address=EmailAddress.objects.create(user=self.other,email=self.other.email,verified=False)
        self.assertEqual(reconcile_account(self.other),0)
        address.verified=True;address.save()
        self.assertEqual(reconcile_account(self.other),1)
        self.assertEqual(reconcile_account(self.other),0)
        self.assertEqual(self.api.get(self.path(row)).status_code,200)
        self.assertEqual(EndorsementInvitation.objects.count(),1)

    def test_enabling_features_later_unlocks_existing_verified_request(self):
        row=self.invite_record('GND')
        self.other.profile.cfi_features_enabled=False;self.other.profile.save()
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(self.path(row)).status_code,403)
        self.assertEqual(self.api.post(self.path(row),self.drawing(),format='json').status_code,403)
        self.enable(self.other)
        self.assertEqual(self.api.get(self.path(row)).status_code,200)
        self.assertEqual(EndorsementInvitation.objects.count(),1)

    def test_changed_primary_email_can_sign_only_while_invited_address_remains_verified(self):
        row=self.invite_record('GND');address=EmailAddress.objects.get(user=self.other,email=self.other.email)
        self.other.email='changed@example.test';self.other.save(update_fields=['email'])
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(self.path(row)).status_code,200)
        address.verified=False;address.save()
        self.assertEqual(self.api.get(self.path(row)).status_code,404)
        self.assertEqual(self.api.post(self.path(row),self.drawing(),format='json').status_code,404)
        new_owner=User.objects.create_user('new-address-owner',email=address.email)
        EmailAddress.objects.create(user=new_owner,email=address.email,verified=True)
        self.enable(new_owner)
        self.assertEqual(reconcile_account(new_owner),0)
        self.api.force_authenticate(new_owner)
        self.assertEqual(self.api.get(self.path(row)).status_code,404)
        self.assertFalse(Endorsement.objects.exists())

    def test_signed_participant_access_survives_email_change_without_reassigning_record(self):
        row=self.invite_record('GND');item,_=self.finish(row,self.other)
        before=item.encrypted_data,item.fingerprint
        EmailAddress.objects.filter(user=self.other).delete()
        self.other.email='changed@example.test';self.other.save(update_fields=['email'])
        self.assertIn(item.pk,self.issued_ids(self.other,'GND'))
        item.refresh_from_db();self.assertEqual((item.encrypted_data,item.fingerprint),before)
        self.assertEqual(item.instructor_user_id,self.other.pk)

    def test_mobile_lost_response_recovery_is_idempotent_for_all_shared_training_kinds(self):
        for kind in ('BFR','GND','LES'):
            with self.subTest(kind=kind):
                EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
                row=self.invite_record(kind);self.api.force_authenticate(self.other)
                result=self.api.post(self.path(row),self.drawing(),format='json')
                self.assertEqual(result.status_code,200,result.data)
                self.assertTrue(result.data['signed'])
                item=Endorsement.objects.get(submission_id=row.submission_id);before=item.encrypted_data,item.fingerprint
                recovered=self.api.get(self.path(row));self.assertTrue(recovered.data['signed'])
                replay=self.api.post(self.path(row),self.drawing(),format='json')
                self.assertEqual(replay.data,recovered.data)
                item.refresh_from_db();self.assertEqual((item.encrypted_data,item.fingerprint),before)
                self.assertEqual(Endorsement.objects.filter(submission_id=row.submission_id).count(),1)
                self.assertIn(item.pk,self.received_ids(self.user,kind))
                self.assertIn(item.pk,self.issued_ids(self.other,kind))
        self.assertEqual(Endorsement.objects.count(),3)

    def test_expiry_and_resend_preserve_shared_participants_and_one_request(self):
        row=self.invite_record('GND');old_token=row.token_digest
        EndorsementInvitation.objects.filter(pk=row.pk).update(expires_at=timezone.now()-timedelta(seconds=1),last_sent_at=timezone.now()-timedelta(minutes=2))
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.post(self.path(row),self.drawing(),format='json').status_code,400)
        self.api.force_authenticate(self.user)
        result=self.api.post(f'/api/mobile/endorsements/invitations/{row.pk}/resend/',{},format='json')
        self.assertEqual(result.status_code,200,result.data)
        row.refresh_from_db();self.assertNotEqual(row.token_digest,old_token)
        self.assertEqual((row.student_user_id,row.instructor_user_id),(self.user.pk,self.other.pk))
        self.assertEqual(EndorsementInvitation.objects.count(),1)
        self.api.force_authenticate(self.other)
        self.assertTrue(self.api.post(self.path(row),self.drawing(),format='json').data['signed'])
        self.assertEqual(Endorsement.objects.count(),1)

    def test_verification_queue_outage_is_recovered_by_existing_retry_job(self):
        from .tasks import retry_pending_endorsements,reconcile_training_account
        row=self.invite_record('GND',verified=False)
        address=EmailAddress.objects.create(user=self.other,email=self.other.email,verified=True)
        with patch('endorsement.tasks.queue_training_reconciliation') as queue,self.captureOnCommitCallbacks(execute=True):
            email_confirmed.send(sender=type(address),request=None,email_address=address)
        queue.assert_called_once_with(self.other.pk)
        job=TrainingParticipantReconciliation.objects.get(user=self.other)
        self.assertIsNone(job.completed_at)
        with patch('endorsement.tasks.queue_training_reconciliation') as recover:
            retry_pending_endorsements()
        recover.assert_called_once_with(self.other.pk)
        self.assertEqual(reconcile_training_account(self.other.pk),1)
        self.assertEqual(reconcile_training_account(self.other.pk),0)
        job.refresh_from_db();self.assertIsNotNone(job.completed_at);self.assertEqual(job.attempts,1)
        row.refresh_from_db();self.assertEqual(row.instructor_user_id,self.other.pk)

    def test_reconciliation_publish_failure_preserves_request(self):
        from .tasks import queue_training_reconciliation
        job=TrainingParticipantReconciliation.objects.create(user=self.other,requested_at=timezone.now())
        with patch('endorsement.tasks.reconcile_training_account.app.connection_for_write',side_effect=OSError('broker offline')):
            queue_training_reconciliation(self.other.pk)
        job.refresh_from_db();self.assertIsNone(job.completed_at)

    def test_worker_failure_keeps_job_pending_for_retry_and_next_verification_reopens_it(self):
        from .tasks import reconcile_training_account
        job=TrainingParticipantReconciliation.objects.create(user=self.other,requested_at=timezone.now())
        with patch('endorsement.participants.reconcile_account',side_effect=RuntimeError('temporary failure')),patch.object(reconcile_training_account,'retry',side_effect=RuntimeError('retry queued')):
            with self.assertRaises(RuntimeError):reconcile_training_account(self.other.pk)
        job.refresh_from_db();self.assertIsNone(job.completed_at);self.assertEqual(job.attempts,1)
        reconcile_training_account(self.other.pk)
        job.refresh_from_db();self.assertIsNotNone(job.completed_at)
        address=EmailAddress.objects.create(user=self.other,email=self.other.email,verified=True)
        with patch('endorsement.tasks.queue_training_reconciliation'),self.captureOnCommitCallbacks(execute=True):
            email_confirmed.send(sender=type(address),request=None,email_address=address)
        job.refresh_from_db();self.assertIsNone(job.completed_at)

    def test_released_024_client_response_fields_remain_available(self):
        """Field contract consumed by mobile release a48d18f (0.24.0)."""
        row=self.invite_record('BFR')
        self.api.force_authenticate(self.other)
        instructor=self.api.get('/api/mobile/instructor/').data
        self.assertTrue({'enabled','invitations','endorsements','test_result_summary','gold_seal_progress','page','pages'}<=instructor.keys())
        pending=instructor['invitations'][0]
        self.assertTrue({'id','kind','kind_label','status','can_edit','can_resend','can_sign_here'}<=pending.keys())
        self.assertTrue(self.api.post(self.path(row),self.drawing(),format='json').data['signed'])
        self.api.force_authenticate(self.user)
        received=self.api.get('/api/mobile/endorsements/').data
        self.assertTrue({'endorsements','invitations','page','pages'}<=received.keys())
        self.assertTrue({'id','kind_label','completed_date','status','status_label','can_open'}<=received['endorsements'][0].keys())
        instructor=self.api.get('/api/mobile/instructor/',{'availability':1})
        self.assertEqual(instructor.status_code,200)


    def test_recovery_command_uses_existing_worker_and_refuses_restored_data(self):
        from django.core.management import call_command,CommandError
        from django.test import override_settings
        with override_settings(LOCAL_RESTORE_MODE=False),patch('endorsement.tasks.recover_training_requests_task.apply_async') as retry:
            call_command('recover_training_requests')
        retry.assert_called_once_with(retry=False,expires=600)
        with override_settings(LOCAL_RESTORE_MODE=True),patch('endorsement.tasks.recover_training_requests_task.apply_async') as retry:
            with self.assertRaises(CommandError):call_command('recover_training_requests')
        retry.assert_not_called()


    def test_training_maintenance_restores_retired_beat_jobs_on_existing_worker(self):
        from .tasks import recover_training_requests_task
        with patch('endorsement.tasks.retry_pending_endorsements') as deliveries,patch('endorsement.tasks.deliver_correction_requests') as corrections,patch('endorsement.tasks.deliver_lesson_invalidation_warnings') as invalidations,patch('endorsement.tasks.check_endorsement_expiry') as expirations:
            recover_training_requests_task()
        for job in (deliveries,corrections,invalidations,expirations):job.assert_called_once_with()

    def test_training_recovery_publish_failure_is_reported_and_pending_work_is_retained(self):
        from django.core.management import call_command,CommandError
        from django.test import override_settings
        job=TrainingParticipantReconciliation.objects.create(user=self.other,requested_at=timezone.now())
        with override_settings(LOCAL_RESTORE_MODE=False),patch('endorsement.tasks.recover_training_requests_task.apply_async',side_effect=OSError('broker offline')):
            with self.assertRaises(CommandError):call_command('recover_training_requests')
        self.assertTrue(TrainingParticipantReconciliation.objects.filter(pk=job.pk,completed_at__isnull=True).exists())


    def test_bulk_reconciliation_links_historical_counterpart_once_without_rewriting_signature(self):
        from django.core.management import call_command
        row=self.invite_record('GND',issuing=True,verified=False)
        item,_=self.finish(row,self.user);before=item.encrypted_data,item.fingerprint
        EmailAddress.objects.create(user=self.other,email=self.other.email,verified=True)
        call_command('reconcile_training_participants')
        item.refresh_from_db();self.assertEqual(item.student_user_id,self.other.pk)
        self.assertEqual((item.encrypted_data,item.fingerprint),before)
        from .participants import reconcile_verified_accounts
        self.assertEqual(reconcile_verified_accounts(),0)

    def test_unverified_email_signal_does_not_create_or_queue_reconciliation(self):
        address=EmailAddress.objects.create(user=self.other,email='unverified@example.test',verified=False)
        with patch('endorsement.tasks.queue_training_reconciliation') as queue:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                email_confirmed.send(sender=type(address),request=None,email_address=address)
        self.assertEqual(callbacks,[])
        queue.assert_not_called()
        self.assertFalse(TrainingParticipantReconciliation.objects.filter(user=self.other).exists())
