"""Training-only Expo delivery. No identity, signature, or bearer link leaves D2LB."""
import hashlib
import logging
import re
from datetime import timedelta

import requests
from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from endorsement.encryption import encrypt_payload, decrypt_payload
from endorsement.participants import accessible, issued, received, can_sign_on_device
from .models import DeviceSession, MobilePushDevice, TrainingPushEvent, TrainingPushDelivery

logger = logging.getLogger(__name__)
TOKEN = re.compile(r'(?:Expo|Exponent)PushToken\[[A-Za-z0-9_-]{16,200}\]')
TRANSIENT = {'MessageRateExceeded', 'ProviderUnavailable', 'TransportUnavailable'}
KNOWN_ERRORS = TRANSIENT | {'DeviceNotRegistered', 'InvalidCredentials', 'MessageTooBig', 'MismatchSenderId', 'DeveloperError'}


class PushRegistration(serializers.Serializer):
    token = serializers.RegexField(TOKEN, max_length=225)
    update_client = serializers.JSONField(required=False)

    def validate_update_client(self, value):
        from .mobile_releases import version_parts
        try:
            if not isinstance(value, dict) or set(value) != {'channel', 'version', 'build'} or value['channel'] != 'google_play':
                raise ValueError
            version_parts(value['version'])
            if type(value['build']) is not int or not 0 < value['build'] < 10**12:
                raise ValueError
        except (ValueError, TypeError):
            raise serializers.ValidationError('Supply a valid Google Play version and build.') from None
        return value

    def validate_token(self, value):
        if not TOKEN.fullmatch(value):
            raise serializers.ValidationError('Invalid notification token.')
        return value


@method_decorator(never_cache, name='dispatch')
class MobilePushDeviceView(APIView):
    permission_classes = [IsAuthenticated]

    def device_session(self, request):
        if not isinstance(request.auth, DeviceSession) or getattr(request.user, 'is_impersonate', False):
            raise serializers.ValidationError('A device session is required for notifications.')
        return request.auth

    def post(self, request):
        device = self.device_session(request)
        if not isinstance(request.data, dict) or 'token' not in request.data or set(request.data) - {'token', 'update_client'}:
            raise serializers.ValidationError('Supply a notification token and optional update support.')
        form = PushRegistration(data=request.data)
        form.is_valid(raise_exception=True)
        token = form.validated_data['token']
        digest = hashlib.sha256(token.encode()).hexdigest()
        with transaction.atomic():
            # Serialize a device's registration and logout. A phone changing
            # accounts transfers its endpoint, never its previous user's events.
            current = DeviceSession.objects.select_for_update().get(pk=device.pk)
            if current.revoked_at or current.expires_at <= timezone.now():
                raise serializers.ValidationError('Sign in again to enable notifications.')
            MobilePushDevice.objects.filter(token_digest=digest).exclude(session=current).delete()
            payload = {'push_token': token}
            if current.platform == 'android' and 'update_client' in form.validated_data:
                payload['update_client'] = form.validated_data['update_client']
            endpoint, _ = MobilePushDevice.objects.update_or_create(session=current, defaults={
                'token_digest': digest, 'encrypted_data': encrypt_payload(payload, request.user.pk)})
            from .update_push import queue_updates_safely
            transaction.on_commit(lambda: queue_updates_safely(endpoint=endpoint))
        return Response({'enabled': True})

    def delete(self, request):
        device = self.device_session(request)
        MobilePushDevice.objects.filter(session=device).delete()
        return Response(status=204)


def queue_push(*, invitation=None, endorsement=None):
    """Called inside the signing transaction. Email remains an independent channel."""
    source = invitation or endorsement
    if invitation:
        recipients = [('requested', source.instructor_user_id)] if not source.issuing_instructor else [('initiated', source.student_user_id)]
    else:
        recipients = [('signed', source.student_user_id)]
    for event, user_id in recipients:
        if not user_id:
            continue  # Non-users receive the existing email workflow.
        notice, _ = TrainingPushEvent.objects.get_or_create(user_id=user_id, invitation=invitation,
            endorsement=endorsement, event=event)
        devices = DeviceSession.objects.filter(user_id=user_id, revoked_at__isnull=True,
            expires_at__gt=timezone.now(), push_device__isnull=False)
        for device in devices:
            delivery, _ = TrainingPushDelivery.objects.get_or_create(event=notice, session=device)
            transaction.on_commit(lambda pk=delivery.pk: enqueue_push(pk))


def enqueue_push(pk):
    if not getattr(settings, 'TRAINING_PUSH_ENABLED', False):
        return
    try:
        with deliver_training_push.app.connection_for_write(connect_timeout=2) as connection:
            deliver_training_push.apply_async(args=[pk], connection=connection, retry=False, timeout=2)
    except Exception:
        # The existing background-job cron recovers the persisted outbox.
        logger.warning('Training push queue unavailable for delivery %s.', pk)


def recover_pushes():
    from .update_push import recover_update_pushes
    recover_update_pushes()
    if getattr(settings, 'TRAINING_PUSH_ENABLED', False):
        for pk in TrainingPushDelivery.objects.filter(status__in=['pending', 'accepted'],
                next_attempt__lte=timezone.now()).values_list('pk', flat=True)[:100]:
            enqueue_push(pk)


def destination(notice):
    """Authoritative authorization and routing; push payloads are never authority."""
    if not notice.user.is_active:
        raise Http404
    if notice.invitation_id:
        row = notice.invitation
        if notice.event == 'requested':
            if not issued(notice.user, type(row).objects.filter(pk=row.pk)).exists():
                raise Http404
            if not notice.user.profile.cfi_features_enabled:
                return {'area': 'Training', 'screen': 'TrainingHome', 'params': {}}
            if row.endorsement_id:
                return {'area': 'Instructor Records', 'screen': 'TrainingHome', 'params': {
                    'activeTab': 'instructor', 'instructorSection': section(row.endorsement.kind)}}
            if row.revoked_at or row.expires_at <= timezone.now():
                raise Http404
            if can_sign_on_device(notice.user, row):
                return {'area': 'Instructor Records', 'screen': 'InstructorSign', 'params': {'id': row.pk}}
            raise Http404
        if not received(notice.user, type(row).objects.filter(pk=row.pk)).exists():
            raise Http404
        kind = decrypt_payload(row.encrypted_data, row.user_id)['invitation']['kind']
        return {'area': 'Training', 'screen': 'TrainingHome', 'params': {'activeTab': section(kind)}}
    row = notice.endorsement
    if not accessible(notice.user, type(row).objects.filter(pk=row.pk)).exists():
        raise Http404
    if row.kind in ('GND', 'LES'):
        return {'area': 'Training', 'screen': 'GroundRecord' if row.kind == 'GND' else 'LessonRecord', 'params': {'id': row.pk}}
    from .mobile_endorsements import snapshot
    return {'area': 'Training', 'screen': 'EndorsementRecord', 'params': {'record': snapshot(row)}}


def section(kind):
    return 'lessons' if kind == 'LES' else 'ground' if kind == 'GND' else 'endorsements'


@method_decorator(never_cache, name='dispatch')
class TrainingPushOpenView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        from django.shortcuts import get_object_or_404
        notice = get_object_or_404(TrainingPushEvent.objects.select_related('user', 'invitation', 'endorsement'), pk=pk, user=request.user)
        return Response({'destination': destination(notice)})


def provider_request(path, payload):
    headers = {'Accept': 'application/json', 'Content-Type': 'application/json'}
    access_token = getattr(settings, 'EXPO_PUSH_ACCESS_TOKEN', '')
    if access_token:
        headers['Authorization'] = 'Bearer ' + access_token
    response = requests.post('https://exp.host/--/api/v2/push/' + path, json=payload,
        headers=headers, timeout=(3, 10))
    response.raise_for_status()
    result = response.json()
    if not isinstance(result, dict) or result.get('errors') or 'data' not in result:
        raise ValueError('Invalid push provider response.')
    return result['data']


@shared_task(name='api.deliver_training_push')
def deliver_training_push(pk):
    if not getattr(settings, 'TRAINING_PUSH_ENABLED', False):
        return
    with transaction.atomic():
        row = TrainingPushDelivery.objects.select_for_update(of=('self',)).select_related(
            'event__user', 'event__invitation', 'event__endorsement', 'session__user').filter(pk=pk).first()
        now = timezone.now()
        if not row or row.status not in ('pending', 'accepted') or row.next_attempt > now:
            return
        row.attempts += 1
        endpoint = MobilePushDevice.objects.filter(session=row.session).first()
        try:
            if (not endpoint or row.session.user_id != row.event.user_id or row.session.revoked_at or
                row.session.expires_at <= now or not row.session.user.is_active or
                not constant_time_compare(row.session.auth_hash, row.session.user.get_session_auth_hash()) or
                row.event.created_at < now - timedelta(days=1)):
                raise Http404
            if row.status == 'pending' and row.event.invitation_id and (row.event.invitation.consumed_at or row.event.invitation.revoked_at):
                raise Http404  # No stale "please sign" alert after signing/editing.
            destination(row.event)
        except Http404:
            row.status = 'skipped'
        else:
            try:
                if row.status == 'accepted':
                    receipts = provider_request('getReceipts', {'ids': [row.ticket_id]})
                    if row.ticket_id not in receipts:
                        row.next_attempt = now + timedelta(minutes=15)
                        row.save()
                        return
                    result = receipts[row.ticket_id]
                else:
                    token = decrypt_payload(endpoint.encrypted_data, row.event.user_id)['push_token']
                    title, body = {
                        'requested': ('Signature Requested', 'A training record is ready for your review and signature.'),
                        'initiated': ('Training Record Prepared', 'Your instructor has prepared a training record for you.'),
                        'signed': ('Training Record Signed', 'Your signed training record is ready to view.'),
                    }[row.event.event]
                    result = provider_request('send', {'to': token, 'title': title, 'body': body,
                        'sound': 'default', 'channelId': 'training', 'ttl': 86400,
                        'data': {'type': 'training', 'event_id': str(row.event_id)}})
                if not isinstance(result, dict) or result.get('status') not in ('ok', 'error'):
                    raise ValueError('Invalid push result.')
                if result['status'] == 'ok':
                    if row.status == 'accepted':
                        row.status = 'confirmed'
                    else:
                        ticket = result.get('id')
                        if not isinstance(ticket, str) or not ticket or len(ticket) > 100:
                            raise ValueError('Missing push receipt.')
                        row.ticket_id = ticket
                        row.status = 'accepted'
                        row.next_attempt = now + timedelta(minutes=15)
                else:
                    code = result.get('details', {}).get('error', '')
                    row.error_code = code if code in KNOWN_ERRORS else 'ProviderError'
                    if code == 'DeviceNotRegistered':
                        MobilePushDevice.objects.filter(pk=endpoint.pk, token_digest=endpoint.token_digest).delete()
                    row.status = 'pending' if code in TRANSIENT and row.attempts < 5 else 'failed'
                    row.next_attempt = now + timedelta(minutes=5 * row.attempts)
            except Exception:
                # Never log the raw provider exception, token, or private record.
                row.error_code = 'TransportUnavailable'
                if row.attempts >= 5 and row.status != 'accepted':
                    row.status = 'failed'
                row.next_attempt = now + timedelta(minutes=min(30, 5 * row.attempts))
                logger.warning('Training push delivery %s needs retry.', row.pk)
        row.save()
