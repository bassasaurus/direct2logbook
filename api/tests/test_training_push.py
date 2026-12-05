from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.db import transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from allauth.account.models import EmailAddress

from endorsement.test_async_custody import SigningFixtures
from endorsement import test_shared_training as shared_training
from endorsement.models import TrainingNotification
from endorsement.notifications import queue_notice
from endorsement.encryption import decrypt_payload
from api.device_sessions import issue_device_session
from api.models import DeviceSession, MobilePushDevice, TrainingPushEvent, TrainingPushDelivery
from api.push_notifications import queue_push, deliver_training_push, recover_pushes

TOKEN = 'ExponentPushToken[abcdefghijklmnopqrstuv]'


@override_settings(TRAINING_PUSH_ENABLED=True)
class TrainingPushTests(SigningFixtures):
    enable = shared_training.SharedTrainingTests.enable
    invite_record = shared_training.SharedTrainingTests.invite_record
    finish = shared_training.SharedTrainingTests.finish

    def device(self, user, token=TOKEN):
        data = issue_device_session(user, {'platform': 'ios'})
        self.api.force_authenticate(user, DeviceSession.objects.get(pk=data['session_id']))
        result = self.api.post('/api/mobile/push-device/', {'token': token}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        return data

    def ready(self, row):
        TrainingPushDelivery.objects.filter(pk=row.pk).update(next_attempt=timezone.now()-timedelta(seconds=1))

    def test_token_is_encrypted_and_registration_is_bound_to_session(self):
        data = self.device(self.user)
        endpoint = MobilePushDevice.objects.get()
        self.assertNotIn(TOKEN, endpoint.encrypted_data)
        self.assertEqual(decrypt_payload(endpoint.encrypted_data, self.user.pk)['push_token'], TOKEN)
        self.assertEqual(str(endpoint.session_id), data['session_id'])
        self.assertEqual(self.api.post('/api/mobile/push-device/', {'token': TOKEN, 'user': self.other.pk}, format='json').status_code, 400)
        self.assertEqual(self.api.post('/api/mobile/push-device/', {'token': 'https://invalid.test'}, format='json').status_code, 400)
        self.api.force_authenticate(self.user, Token.objects.create(user=self.user))
        self.assertEqual(self.api.post('/api/mobile/push-device/', {'token': TOKEN}, format='json').status_code, 400)

    def test_phone_account_change_moves_endpoint_and_logout_removes_it(self):
        first = self.device(self.user)
        second = self.device(self.other)
        self.assertEqual(MobilePushDevice.objects.count(), 1)
        self.assertEqual(str(MobilePushDevice.objects.get().session_id), second['session_id'])
        self.assertEqual(self.api.post('/api/mobile/logout/').status_code, 204)
        self.assertFalse(MobilePushDevice.objects.exists())
        self.assertIsNone(DeviceSession.objects.get(pk=first['session_id']).revoked_at)

    def test_grid_both_accounts_all_record_types_and_retries_are_deduplicated(self):
        self.device(self.user)
        self.device(self.other, 'ExpoPushToken[zyxwvutsrqponmlkjihgfedc]')
        for kind in ('BFR', 'LES', 'GND'):
            with self.subTest(kind=kind), patch('api.push_notifications.enqueue_push') as enqueue:
                with self.captureOnCommitCallbacks(execute=True):
                    invitation = self.invite_record(kind)
                    queue_push(invitation=invitation)
                event = TrainingPushEvent.objects.get(invitation=invitation, event='requested')
                self.assertEqual(event.user_id, self.other.pk)
                self.assertEqual(event.deliveries.count(), 1)
                self.assertTrue(enqueue.called)
                item, _ = self.finish(invitation, self.other)
                queue_notice(endorsement=item)
                signed = TrainingPushEvent.objects.get(endorsement=item, event='signed')
                self.assertEqual(signed.user_id, self.user.pk)
                self.assertEqual(signed.deliveries.count(), 1)
                invitation.refresh_from_db()
                self.assertTrue(invitation.consumed_at)
                self.assertEqual(len(mail.outbox), ('BFR', 'LES', 'GND').index(kind)+1)
                # Bypass the intentional invitation rate limit for the next fixture.
                type(invitation).objects.filter(pk=invitation.pk).update(created_at=timezone.now()-timedelta(hours=2))

    def test_grid_nonuser_instructor_gets_email_and_student_gets_signed_push(self):
        self.device(self.user)
        invitation = self.invite_record('BFR', verified=False)
        self.assertFalse(TrainingPushEvent.objects.filter(invitation=invitation).exists())
        self.assertEqual(len(mail.outbox), 1)
        item, _ = self.finish(invitation)
        self.assertEqual(TrainingPushEvent.objects.get(endorsement=item).user_id, self.user.pk)
        self.assertEqual(item.deliveries.count(), 2)  # Email copies unaffected.

    def test_grid_nonuser_student_remains_email_only(self):
        self.device(self.user)
        invitation = self.invite_record('GND', issuing=True, verified=False)
        self.assertIsNone(invitation.student_user_id)
        self.assertFalse(TrainingPushEvent.objects.filter(invitation=invitation).exists())
        self.assertTrue(TrainingNotification.objects.filter(invitation=invitation, event='initiated').exists())
        item, _ = self.finish(invitation, self.user)
        self.assertFalse(TrainingPushEvent.objects.filter(endorsement=item).exists())
        self.assertTrue(item.deliveries.filter(recipient='pilot', requested_copy=True).exists())

    def test_instructor_initiated_notifies_linked_student_at_both_stages(self):
        self.device(self.other)
        invitation = self.invite_record('GND', issuing=True)
        event = TrainingPushEvent.objects.get(invitation=invitation)
        self.assertEqual((event.user_id, event.event), (self.other.pk, 'initiated'))
        item, _ = self.finish(invitation, self.user)
        self.assertEqual(TrainingPushEvent.objects.get(endorsement=item).user_id, self.other.pk)

    def test_enqueue_only_after_commit_and_rollback_leaves_no_events(self):
        self.device(self.other)
        invitation = self.invite_record('BFR')
        TrainingPushEvent.objects.all().delete()
        with patch('api.push_notifications.enqueue_push') as enqueue:
            with self.captureOnCommitCallbacks(execute=True):
                with self.assertRaises(RuntimeError), transaction.atomic():
                    queue_push(invitation=invitation)
                    raise RuntimeError('rollback')
            self.assertFalse(TrainingPushEvent.objects.exists())
            enqueue.assert_not_called()

    def test_push_opens_only_for_recipient_and_rechecks_signing_permissions(self):
        invitation = self.invite_record('GND')
        event = TrainingPushEvent.objects.get(invitation=invitation)
        path = f'/api/mobile/push-events/{event.pk}/'
        self.api.force_authenticate(self.user)
        self.assertEqual(self.api.get(path).status_code, 404)
        self.api.force_authenticate(self.other)
        response = self.api.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['destination']['screen'], 'InstructorSign')
        self.assertIn('no-store', response['Cache-Control'])
        type(invitation).objects.filter(pk=invitation.pk).update(revoked_at=timezone.now())
        self.assertEqual(self.api.get(path).status_code, 404)

    @patch('api.push_notifications.provider_request')
    def test_provider_payload_has_no_private_details_and_receipt_does_not_resend(self, provider):
        self.device(self.other)
        invitation = self.invite_record('GND')
        row = TrainingPushDelivery.objects.get(event__invitation=invitation)
        provider.return_value = {'status': 'ok', 'id': 'receipt-123'}
        deliver_training_push(row.pk)
        row.refresh_from_db()
        self.assertEqual(row.status, 'accepted')
        payload = provider.call_args.args[1]
        self.assertEqual(set(payload['data']), {'type', 'event_id'})
        self.assertNotIn('Sample', str(payload))
        self.assertNotIn('email', str(payload))
        deliver_training_push(row.pk)
        self.assertEqual(provider.call_count, 1)
        self.ready(row)
        provider.return_value = {'receipt-123': {'status': 'ok'}}
        deliver_training_push(row.pk)
        row.refresh_from_db()
        self.assertEqual(row.status, 'confirmed')
        self.assertEqual(provider.call_args.args[0], 'getReceipts')

    @patch('api.push_notifications.provider_request', side_effect=RuntimeError('provider unavailable'))
    def test_outage_recovery_keeps_email_and_caps_send_retries(self, provider):
        self.device(self.other)
        invitation = self.invite_record('BFR')
        row = TrainingPushDelivery.objects.get()
        for _ in range(5):
            self.ready(row)
            deliver_training_push(row.pk)
        row.refresh_from_db()
        self.assertEqual((row.status, row.attempts), ('failed', 5))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(invitation.consumed_at, None)

    @patch('api.push_notifications.provider_request')
    def test_dead_device_is_disabled_and_revoked_session_never_sends(self, provider):
        self.device(self.other)
        invitation = self.invite_record('GND')
        row = TrainingPushDelivery.objects.get()
        provider.return_value = {'status': 'error', 'details': {'error': 'DeviceNotRegistered'}}
        deliver_training_push(row.pk)
        self.assertFalse(MobilePushDevice.objects.exists())
        self.device(self.other)
        queue_push(invitation=invitation)
        other_row = TrainingPushDelivery.objects.exclude(pk=row.pk).get()
        DeviceSession.objects.filter(pk=other_row.session_id).update(revoked_at=timezone.now())
        provider.reset_mock()
        deliver_training_push(other_row.pk)
        other_row.refresh_from_db()
        self.assertEqual(other_row.status, 'skipped')
        provider.assert_not_called()

    def test_existing_cron_recovers_due_delivery_without_new_services(self):
        self.device(self.other)
        self.invite_record('BFR')
        with patch('api.push_notifications.enqueue_push') as enqueue:
            recover_pushes()
            enqueue.assert_called_once_with(TrainingPushDelivery.objects.get().pk)

    @patch('api.push_notifications.provider_request')
    def test_provider_configuration_error_is_visible_without_private_provider_details(self, provider):
        self.device(self.other)
        self.invite_record('GND')
        row = TrainingPushDelivery.objects.get()
        provider.return_value = {'status': 'error', 'details': {'error': 'DeveloperError',
            'apns': {'reason': 'BadDeviceToken'}}}
        deliver_training_push(row.pk)
        row.refresh_from_db()
        self.assertEqual((row.status, row.error_code), ('failed', 'DeveloperError'))
        self.assertEqual(len(mail.outbox), 1)

    def test_worker_autodiscovery_registers_push_task(self):
        from api import tasks
        from logbook.celery import app
        app.autodiscover_tasks(force=True)
        self.assertIs(tasks.deliver_training_push, deliver_training_push)
        self.assertIn('api.deliver_training_push', app.tasks)

    @override_settings(TRAINING_PUSH_ENABLED=False)
    @patch('api.push_notifications.provider_request')
    def test_disabled_transport_leaves_email_and_pending_outbox_intact(self, provider):
        self.device(self.other)
        self.invite_record('BFR')
        row = TrainingPushDelivery.objects.get()
        deliver_training_push(row.pk)
        row.refresh_from_db()
        self.assertEqual((row.status, row.attempts), ('pending', 0))
        self.assertEqual(len(mail.outbox), 1)
        provider.assert_not_called()

    def test_provider_uses_fixed_https_endpoint_timeout_and_optional_access_key(self):
        from api.push_notifications import provider_request
        with override_settings(EXPO_PUSH_ACCESS_TOKEN='test-only-key'), patch('api.push_notifications.requests.post') as post:
            post.return_value.json.return_value = {'data': {'status': 'ok', 'id': 'test-ticket'}}
            result = provider_request('send', {'to': TOKEN})
        self.assertEqual(result['id'], 'test-ticket')
        self.assertEqual(post.call_args.args[0], 'https://exp.host/--/api/v2/push/send')
        self.assertEqual(post.call_args.kwargs['timeout'], (3, 10))
        self.assertEqual(post.call_args.kwargs['headers']['Authorization'], 'Bearer test-only-key')

    @patch('api.push_notifications.provider_request')
    def test_signed_request_does_not_send_outdated_signature_alert(self, provider):
        self.device(self.other)
        invitation = self.invite_record('GND')
        row = TrainingPushDelivery.objects.get()
        self.finish(invitation, self.other)
        deliver_training_push(row.pk)
        row.refresh_from_db()
        self.assertEqual(row.status, 'skipped')
        provider.assert_not_called()

    @patch('api.push_notifications.provider_request')
    def test_receipt_wait_and_transport_failure_never_resend_accepted_message(self, provider):
        self.device(self.other)
        self.invite_record('GND')
        row = TrainingPushDelivery.objects.get()
        provider.return_value = {'status': 'ok', 'id': 'receipt-pending'}
        deliver_training_push(row.pk)
        self.ready(row)
        provider.return_value = {}
        deliver_training_push(row.pk)
        self.ready(row)
        provider.side_effect = RuntimeError('offline')
        deliver_training_push(row.pk)
        row.refresh_from_db()
        self.assertEqual(row.status, 'accepted')
        self.assertEqual([call.args[0] for call in provider.call_args_list], ['send', 'getReceipts', 'getReceipts'])

    @patch('api.push_notifications.provider_request')
    def test_consumed_request_keeps_its_receipt_and_opens_the_correct_instructor_section(self, provider):
        self.device(self.other)
        invitation = self.invite_record('GND')
        row = TrainingPushDelivery.objects.get()
        provider.return_value = {'status': 'ok', 'id': 'receipt-before-signature'}
        deliver_training_push(row.pk)
        self.finish(invitation, self.other)
        self.ready(row)
        provider.return_value = {'receipt-before-signature': {'status': 'ok'}}
        deliver_training_push(row.pk)
        row.refresh_from_db()
        self.assertEqual(row.status, 'confirmed')
        self.assertEqual(provider.call_args.args[0], 'getReceipts')
        self.api.force_authenticate(self.other)
        opened = self.api.get(f'/api/mobile/push-events/{row.event_id}/')
        self.assertEqual(opened.status_code, 200)
        self.assertEqual(opened.data['destination']['params']['instructorSection'], 'ground')
