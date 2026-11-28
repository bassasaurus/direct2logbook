"""Independent, retryable PDF delivery to each signatory."""
import logging
from datetime import timedelta
from celery import shared_task
from django.core.mail import EmailMessage
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from signature.models import Endorsement, EndorsementDelivery
from signature.endorsements import RESPONSIBILITY
from signature.endorsement_pdf import endorsement_pdf

logger = logging.getLogger(__name__)


def queue_endorsement_delivery(pk):
    try:
        # Broker outages must not leave the instructor waiting on a committed
        # signature. Persisted delivery rows are picked up by the retry sweep.
        with deliver_endorsement.app.connection_for_write(connect_timeout=2) as connection:
            deliver_endorsement.apply_async(args=[pk], connection=connection, retry=False, timeout=2)
    except Exception:
        # Signing remains successful even if the mail queue is unavailable.
        logger.warning('Endorsement delivery queue unavailable for record %s', pk)


@shared_task(bind=True, max_retries=5)
def deliver_endorsement(self, pk):
    endorsement = Endorsement.objects.filter(pk=pk).first()
    if endorsement is None:
        # Account deletion or explicit Admin test cleanup can precede a queued task.
        return
    payload = endorsement.signed_data
    pdf = endorsement_pdf(endorsement)
    failed = False
    for recipient in ('pilot', 'instructor'):
        with transaction.atomic():
            delivery = EndorsementDelivery.objects.select_for_update().get(endorsement=endorsement, recipient=recipient)
            if delivery.sent_at:
                continue
            delivery.attempts += 1
            delivery.last_attempt = timezone.now()
            try:
                record = 'lesson record' if endorsement.kind == 'LES' else 'endorsement'
                message = EmailMessage(subject=f"Your signed {endorsement.get_kind_display()} {record}",
                    body='Your signed printable PDF is attached. ' + RESPONSIBILITY,
                    to=[payload['document'][recipient + '_email']],
                    headers={'Message-ID': f'<endorsement-{endorsement.pk}-{recipient}@direct2logbook.com>'})
                message.attach(f'endorsement-{endorsement.pk}.pdf', pdf, 'application/pdf')
                if message.send() != 1:
                    raise RuntimeError('Email service did not accept the message')
                delivery.sent_at = timezone.now()
                delivery.failed = False
            except Exception:
                delivery.failed = True
                failed = True
                logger.warning('Endorsement email was not accepted: record %s recipient role %s', pk, recipient)
            delivery.save()
    if failed:
        raise self.retry(countdown=60 * (self.request.retries + 1))


@shared_task
def retry_pending_endorsements():
    cutoff = timezone.now() - timedelta(minutes=10)
    ids = EndorsementDelivery.objects.filter(sent_at__isnull=True).filter(
        Q(last_attempt__isnull=True) |
        Q(last_attempt__lt=cutoff)).values_list('endorsement_id', flat=True).distinct()[:100]
    for pk in ids:
        queue_endorsement_delivery(pk)
