from datetime import timedelta
from unittest.mock import patch

from allauth.account.models import EmailAddress
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from api.device_sessions import issue_device_session
from api.models import AndroidBetaPublication, AndroidBetaTester, AndroidUpdatePushDelivery, DeviceSession, MobilePushDevice
from api.update_push import queue_updates, deliver_update_push, recover_update_pushes


@override_settings(SECURE_SSL_REDIRECT=False, APP_UPDATE_PUSH_ENABLED=True,
                   SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()], SIGNATURE_ENCRYPTION_KEY_FILE='')
class AndroidUpdatePushTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('update-tester', email='tester@example.test')
        self.address = EmailAddress.objects.create(user=self.user, email='TESTER@example.test', verified=True)
        self.tester = AndroidBetaTester.objects.create(email='tester@example.test', track='internal')
        issued = issue_device_session(self.user, {'platform': 'android'})
        self.session = DeviceSession.objects.get(pk=issued['session_id'])
        self.client.force_authenticate(self.user, self.session)
        self.metadata = {'channel': 'google_play', 'version': '0.32.1', 'build': 64}
        self.register()
        self.release = AndroidBetaPublication.objects.create(track='internal', version='0.32.2', build=65,
            download_url='https://play.google.com/apps/internaltest/4701642067587273040', published_at=timezone.now())

    def register(self, metadata=True):
        payload = {'token': 'ExponentPushToken[abcdefghijklmnopqrstuv]'}
        if metadata:
            payload['update_client'] = self.metadata
        response = self.client.post('/api/mobile/push-device/', payload, format='json')
        self.assertEqual(response.status_code, 200, response.data)

    def queue(self, release=None):
        with patch('api.update_push.enqueue_update_push'):
            with self.captureOnCommitCallbacks(execute=True):
                queue_updates(publication=release or self.release)

    def test_only_confirmed_newer_releases_reach_capable_verified_android_testers(self):
        self.release.published_at = None
        self.release.save()
        self.queue()
        self.assertFalse(AndroidUpdatePushDelivery.objects.exists())
        self.release.published_at = timezone.now()
        self.release.save()
        self.register(metadata=False)  # Old installed binaries cannot open update pushes.
        self.queue()
        self.assertFalse(AndroidUpdatePushDelivery.objects.exists())
        self.register()
        self.address.verified = False
        self.address.save()
        self.queue()
        self.assertFalse(AndroidUpdatePushDelivery.objects.exists())
        self.address.verified = True
        self.address.save()
        self.queue()
        self.assertEqual(AndroidUpdatePushDelivery.objects.count(), 1)

    def test_tickets_receipts_and_repeated_jobs_do_not_duplicate_notifications(self):
        self.queue()
        self.queue()
        row = AndroidUpdatePushDelivery.objects.get()
        with patch('api.push_notifications.provider_request', return_value={'status': 'ok', 'id': 'ticket-test'}) as send:
            deliver_update_push(row.pk)
            deliver_update_push(row.pk)
        send.assert_called_once()
        payload = send.call_args.args[1]
        self.assertEqual(payload['channelId'], 'updates')
        self.assertEqual(payload['data']['download_url'], self.release.download_url)
        self.assertEqual(payload['data']['type'], 'app_update')
        self.assertNotIn('email', payload['data'])
        AndroidUpdatePushDelivery.objects.filter(pk=row.pk).update(next_attempt=timezone.now()-timedelta(seconds=1))
        with patch('api.push_notifications.provider_request', return_value={'ticket-test': {'status': 'ok'}}):
            deliver_update_push(row.pk)
        row.refresh_from_db()
        self.assertEqual(row.status, 'confirmed')

    def test_same_build_on_both_tracks_still_sends_once_per_device(self):
        self.queue()
        AndroidBetaTester.objects.create(email=self.tester.email, track='closed')
        release = AndroidBetaPublication.objects.create(track='closed', version=self.release.version, build=65,
            download_url='https://play.google.com/apps/testing/com.direct2lobook.mobile', published_at=timezone.now())
        self.queue(release)
        self.assertEqual(AndroidUpdatePushDelivery.objects.count(), 1)

    def test_revocation_disabled_testers_and_upgraded_devices_are_rechecked_at_send(self):
        self.queue()
        row = AndroidUpdatePushDelivery.objects.get()
        self.metadata.update(version='0.32.2', build=65)
        self.register()
        with patch('api.push_notifications.provider_request') as send:
            deliver_update_push(row.pk)
        send.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.status, 'skipped')
        self.metadata.update(version='0.32.1', build=64)
        self.register()
        for field in ['revoked', 'tester', 'auth']:
            AndroidUpdatePushDelivery.objects.filter(pk=row.pk).update(status='pending')
            DeviceSession.objects.filter(pk=self.session.pk).update(revoked_at=None, auth_hash=self.user.get_session_auth_hash())
            AndroidBetaTester.objects.filter(pk=self.tester.pk).update(active=True)
            if field == 'revoked':
                DeviceSession.objects.filter(pk=self.session.pk).update(revoked_at=timezone.now())
            elif field == 'tester':
                AndroidBetaTester.objects.filter(pk=self.tester.pk).update(active=False)
            else:
                DeviceSession.objects.filter(pk=self.session.pk).update(auth_hash='credentials-changed')
            with patch('api.push_notifications.provider_request') as send:
                deliver_update_push(row.pk)
            send.assert_not_called()

    def test_uncertain_sends_and_inflight_workers_are_not_automatically_retried(self):
        self.queue()
        row = AndroidUpdatePushDelivery.objects.get()
        with patch('api.push_notifications.provider_request', side_effect=TimeoutError('private token')) as send:
            deliver_update_push(row.pk)
            deliver_update_push(row.pk)
        send.assert_called_once()
        row.refresh_from_db()
        self.assertEqual((row.status, row.error_code), ('uncertain', 'TransportUnavailable'))
        with patch('api.update_push.enqueue_update_push') as enqueue:
            recover_update_pushes()
        enqueue.assert_not_called()

    def test_known_transient_rejection_is_recoverable_and_device_not_registered_removes_endpoint(self):
        self.queue()
        row = AndroidUpdatePushDelivery.objects.get()
        with patch('api.push_notifications.provider_request', return_value={'status': 'error', 'details': {'error': 'MessageRateExceeded'}}):
            deliver_update_push(row.pk)
        row.refresh_from_db()
        self.assertEqual(row.status, 'pending')
        AndroidUpdatePushDelivery.objects.filter(pk=row.pk).update(next_attempt=timezone.now()-timedelta(seconds=1))
        with patch('api.update_push.enqueue_update_push') as enqueue:
            recover_update_pushes()
        enqueue.assert_called_once_with(row.pk)
        with patch('api.push_notifications.provider_request', return_value={'status': 'error', 'details': {'error': 'DeviceNotRegistered'}}):
            deliver_update_push(row.pk)
        self.assertFalse(MobilePushDevice.objects.exists())

    def test_invalid_metadata_is_rejected_and_ios_never_queues(self):
        for metadata in [{'channel': 'adb', 'version': '0.32.1', 'build': 64},
                         {'channel': 'google_play', 'version': 'bad', 'build': 64},
                         {'channel': 'google_play', 'version': '0.32.1', 'build': True}]:
            response = self.client.post('/api/mobile/push-device/', {'token': 'ExponentPushToken[abcdefghijklmnopqrstuv]', 'update_client': metadata}, format='json')
            self.assertEqual(response.status_code, 400)
        DeviceSession.objects.filter(pk=self.session.pk).update(platform='ios')
        self.queue()
        self.assertFalse(AndroidUpdatePushDelivery.objects.exists())

    @override_settings(APP_UPDATE_PUSH_ENABLED=False)
    def test_operator_switch_disables_delivery(self):
        self.queue()
        self.assertFalse(AndroidUpdatePushDelivery.objects.exists())

    def test_push_scheduling_failure_does_not_block_download_email_fallback(self):
        from api.beta_emails import confirm_publication
        self.release.published_at = None
        self.release.save()
        with patch('api.update_push.queue_updates', side_effect=RuntimeError('test only')), patch('api.tasks.send_android_beta_email.delay') as email:
            with self.assertLogs('api.update_push', level='WARNING'):
                with self.captureOnCommitCallbacks(execute=True):
                    confirm_publication(self.release.pk)
        email.assert_called_once()

    def test_old_receipt_cannot_unregister_a_rotated_push_endpoint(self):
        self.queue()
        row = AndroidUpdatePushDelivery.objects.get()
        with patch('api.push_notifications.provider_request', return_value={'status': 'ok', 'id': 'old-ticket'}):
            deliver_update_push(row.pk)
        response = self.client.post('/api/mobile/push-device/', {
            'token': 'ExponentPushToken[zyxwvutsrqponmlkjihgfedc]', 'update_client': self.metadata}, format='json')
        self.assertEqual(response.status_code, 200)
        AndroidUpdatePushDelivery.objects.filter(pk=row.pk).update(next_attempt=timezone.now()-timedelta(seconds=1))
        with patch('api.push_notifications.provider_request', return_value={'old-ticket': {'status': 'error', 'details': {'error': 'DeviceNotRegistered'}}}):
            deliver_update_push(row.pk)
        self.assertTrue(MobilePushDevice.objects.filter(session=self.session).exists())
