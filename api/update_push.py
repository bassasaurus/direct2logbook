"""Opted-in Android beta update pushes through the existing Expo transport."""
from datetime import timedelta

from allauth.account.models import EmailAddress
from celery import shared_task
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from endorsement.encryption import decrypt_payload
from .models import AndroidBetaPublication, AndroidBetaTester, AndroidUpdatePushDelivery, MobilePushDevice
from .mobile_releases import version_parts


def eligible(endpoint, publication):
    session = endpoint.session
    now = timezone.now()
    if (session.platform != 'android' or session.revoked_at or session.expires_at <= now or
            not session.user.is_active or not publication.published_at or
            publication.published_at < now - timedelta(days=7) or
            not constant_time_compare(session.auth_hash, session.user.get_session_auth_hash())):
        return None
    from .beta_emails import validate_publication
    try:
        validate_publication(publication)
        payload = decrypt_payload(endpoint.encrypted_data, session.user_id)
        client = payload.get('update_client', {})
        if not isinstance(client, dict) or client.get('channel') != 'google_play' or (version_parts(publication.version), publication.build) <= (version_parts(client.get('version')), int(client.get('build', 0))):
            return None
    except (ValueError, TypeError, KeyError, ValidationError):
        return None
    verified = EmailAddress.objects.filter(user_id=session.user_id, verified=True).annotate(
        normalized=Lower('email')).values_list('normalized', flat=True)
    tracks = AndroidBetaTester.objects.filter(active=True, email__in=verified).values_list('track', flat=True)
    if publication.track not in tracks or AndroidBetaPublication.objects.filter(
            track__in=tracks, published_at__isnull=False, build__gt=publication.build).exists():
        return None
    return payload.get('push_token') or None


@transaction.atomic
def queue_updates(publication=None, endpoint=None):
    if not getattr(settings, 'APP_UPDATE_PUSH_ENABLED', False):
        return
    publications = [publication] if publication else AndroidBetaPublication.objects.filter(
        published_at__gte=timezone.now()-timedelta(days=7)).order_by('-build')
    endpoints = [endpoint] if endpoint else MobilePushDevice.objects.select_related('session__user').filter(
        session__platform='android', session__revoked_at__isnull=True, session__expires_at__gt=timezone.now())
    for device in endpoints:
        for release in publications:
            if eligible(device, release):
                delivery, created = AndroidUpdatePushDelivery.objects.get_or_create(session=device.session,
                    build=release.build, defaults={'publication': release})
                if created:
                    transaction.on_commit(lambda pk=delivery.pk: enqueue_update_push(pk))
                break  # Only the newest eligible update per device.


def queue_updates_safely(**kwargs):
    try:
        queue_updates(**kwargs)
    except Exception:
        import logging
        logging.getLogger(__name__).warning('App update notification scheduling needs retry.')


def enqueue_update_push(pk):
    if not getattr(settings, 'APP_UPDATE_PUSH_ENABLED', False):
        return
    try:
        with deliver_update_push.app.connection_for_write(connect_timeout=2) as connection:
            deliver_update_push.apply_async(args=[pk], connection=connection, retry=False)
    except Exception:
        import logging
        logging.getLogger(__name__).warning('App update push queue unavailable for delivery %s.', pk)


def recover_update_pushes():
    if getattr(settings, 'APP_UPDATE_PUSH_ENABLED', False):
        queue_updates_safely()  # Recover a missed publication/registration callback too.
        for pk in AndroidUpdatePushDelivery.objects.filter(status__in=['pending', 'accepted'],
                next_attempt__lte=timezone.now()).values_list('pk', flat=True)[:100]:
            enqueue_update_push(pk)


@shared_task(name='api.deliver_update_push', ignore_result=True)
def deliver_update_push(pk):
    if not getattr(settings, 'APP_UPDATE_PUSH_ENABLED', False):
        return
    from .push_notifications import provider_request, TRANSIENT, KNOWN_ERRORS
    with transaction.atomic():
        row = AndroidUpdatePushDelivery.objects.select_for_update(of=('self',)).select_related('publication', 'session__user').filter(pk=pk).first()
        now = timezone.now()
        if not row or row.status not in ('pending', 'accepted') or row.next_attempt > now:
            return
        endpoint = MobilePushDevice.objects.filter(session=row.session).select_related('session__user').first()
        token = eligible(endpoint, row.publication) if endpoint else None
        if not token:
            row.status = 'skipped'
            row.save(update_fields=['status'])
            return
        checking_receipt = row.status == 'accepted'
        row.attempts += 1
        row.error_code = ''
        if not checking_receipt:
            row.status = 'sending'
            row.token_digest = endpoint.token_digest
        row.save(update_fields=['attempts', 'status', 'error_code', 'token_digest'])
    # Claim before contacting Expo: a lost send response never causes an automatic duplicate.
    try:
        if checking_receipt:
            result = provider_request('getReceipts', {'ids': [row.ticket_id]}).get(row.ticket_id)
            if result is None:
                row.next_attempt = now + timedelta(minutes=15)
                row.save(update_fields=['next_attempt'])
                return
        else:
            release = row.publication
            result = provider_request('send', {'to': token, 'title': 'Direct2Logbook Update Available',
                'body': f'Version {release.version} is ready. Tap to download the update from Google Play.',
                'channelId': 'updates', 'ttl': 86400,
                'data': {'type': 'app_update', 'channel': 'google_play', 'version': release.version,
                         'build': release.build, 'download_url': release.download_url}})
        if not isinstance(result, dict) or result.get('status') not in ('ok', 'error'):
            raise ValueError('Invalid push response.')
        if result['status'] == 'ok':
            if checking_receipt:
                row.status = 'confirmed'
            else:
                ticket = result.get('id')
                if not isinstance(ticket, str) or not 0 < len(ticket) <= 100:
                    raise ValueError('Missing receipt.')
                row.ticket_id, row.status = ticket, 'accepted'
                row.next_attempt = now + timedelta(minutes=15)
        else:
            code = result.get('details', {}).get('error', '')
            row.error_code = code if code in KNOWN_ERRORS else 'ProviderError'
            row.status = 'pending' if code in TRANSIENT and row.attempts < 5 else 'failed'
            row.next_attempt = now + timedelta(minutes=5*row.attempts)
            if code == 'DeviceNotRegistered':
                MobilePushDevice.objects.filter(session=row.session, token_digest=row.token_digest).delete()
    except Exception:
        row.status = 'accepted' if checking_receipt else 'uncertain'
        row.error_code = 'TransportUnavailable'
        row.next_attempt = now + timedelta(minutes=15)
    row.save(update_fields=['status', 'ticket_id', 'error_code', 'next_attempt'])
