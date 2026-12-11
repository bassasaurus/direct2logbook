"""Release-confirmed tester emails; builds and uploads do not trigger delivery."""
import logging
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

logger = logging.getLogger(__name__)


def validate_publication(publication):
    from .mobile_releases import version_parts
    try:
        version_parts(publication.version)
    except ValueError as error:
        raise ValidationError({'version': str(error)}) from error
    if not publication.build or publication.build < 1:
        raise ValidationError({'build': 'Enter a positive Android version code.'})
    url = urlsplit(publication.download_url)
    expected = {'internal': '/apps/internaltest/4701642067587273040',
                'closed': '/apps/testing/com.direct2lobook.mobile'}.get(publication.track)
    if (not expected or url.scheme != 'https' or url.netloc != 'play.google.com'
            or url.path.rstrip('/') != expected or url.fragment):
        raise ValidationError({'download_url': 'Use the Direct2Logbook Google Play testing link for this track.'})


def queue_deliveries(delivery_ids):
    from .tasks import send_android_beta_email
    for delivery_id in delivery_ids:
        try:
            send_android_beta_email.delay(delivery_id)
        except Exception as error:
            # The durable Pending rows can be retried from Admin after recovery.
            logger.error('Could not queue Android beta email delivery %s (%s)', delivery_id, type(error).__name__)


@transaction.atomic
def confirm_publication(publication_id):
    from .models import AndroidBetaDelivery, AndroidBetaPublication, AndroidBetaTester
    publication = AndroidBetaPublication.objects.select_for_update().get(pk=publication_id)
    publication.full_clean()
    if publication.published_at:
        return 0
    publication.published_at = timezone.now()
    publication.save(update_fields=['published_at'])
    from .update_push import queue_updates_safely
    transaction.on_commit(lambda: queue_updates_safely(publication=publication))
    ids = []
    for tester in AndroidBetaTester.objects.filter(track=publication.track, active=True):
        delivery, created = AndroidBetaDelivery.objects.get_or_create(
            publication=publication, tester=tester, defaults={'recipient': tester.email})
        if created:
            ids.append(delivery.pk)
    transaction.on_commit(lambda: queue_deliveries(ids))
    return len(ids)


def deliver_email(delivery_id):
    from .models import AndroidBetaDelivery
    with transaction.atomic():
        delivery = AndroidBetaDelivery.objects.select_for_update().select_related('publication', 'tester').get(pk=delivery_id)
        if delivery.status not in ('pending', 'failed') or not delivery.publication.published_at:
            return
        if not delivery.tester.active or delivery.tester.track != delivery.publication.track:
            delivery.status = 'skipped'
            delivery.save(update_fields=['status'])
            return
        delivery.publication.full_clean()
        delivery.status = 'sending'
        delivery.attempts += 1
        delivery.error_code = ''
        delivery.save(update_fields=['status', 'attempts', 'error_code'])
    # Sending is committed first. Worker death or an uncertain provider response
    # must not cause an automatic duplicate. Never log addresses or mail bodies.
    context = {'release': delivery.publication}
    message = EmailMultiAlternatives(
        f'Direct2Logbook Android Beta {delivery.publication.version} Is Ready',
        render_to_string('api/email/android_beta.txt', context),
        settings.DEFAULT_FROM_EMAIL, [delivery.recipient],
    )
    message.attach_alternative(render_to_string('api/email/android_beta.html', context), 'text/html')
    try:
        sent = message.send(fail_silently=False)
    except Exception as error:
        AndroidBetaDelivery.objects.filter(pk=delivery.pk, status='sending').update(
            status='uncertain', error_code=type(error).__name__[:64])
        return
    if sent != 1:
        AndroidBetaDelivery.objects.filter(pk=delivery.pk, status='sending').update(status='failed', error_code='NotSubmitted')
        return
    AndroidBetaDelivery.objects.filter(pk=delivery.pk, status='sending').update(status='sent', sent_at=timezone.now())
