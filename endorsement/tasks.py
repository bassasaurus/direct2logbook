"""Independent, retryable PDF delivery to each signatory."""
import logging
from datetime import timedelta
from celery import shared_task
from django.core.mail import EmailMultiAlternatives as EmailMessage
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from endorsement.models import Endorsement, EndorsementDelivery
from endorsement.endorsements import RESPONSIBILITY
from endorsement.endorsement_pdf import endorsement_pdf, endorsement_pdf_filename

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


@shared_task(name='signature.tasks.deliver_endorsement', bind=True, max_retries=5)
def deliver_endorsement(self, pk):
    endorsement = Endorsement.objects.filter(pk=pk).first()
    if endorsement is None or endorsement.kind in ('LES', 'GND'):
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
                record = 'lesson record' if endorsement.kind in ('LES', 'GND') else 'endorsement'
                from .correction_requests import public_url, review_path
                review_note = ('\n\nReview the signed details or request a correction from the pilot: '
                               + public_url(review_path(endorsement=endorsement))
                               + '\nThis private review link expires in 7 days. Do not forward it.') if recipient == 'instructor' else ''
                from .solo_rescission import SOLO_AUTHORIZATIONS, rescission_path
                if recipient=='instructor' and endorsement.kind in SOLO_AUTHORIZATIONS:
                    review_note += '\n\nManage or withdraw this solo authorization: ' + public_url(rescission_path(endorsement)) + '\nThe Rescind link remains available throughout this solo authorization. Withdrawal requires a fresh confirmation email to your original instructor address.'
                message = EmailMessage(subject=endorsement_pdf_filename(endorsement)[:-4],
                    body='Your signed printable PDF is attached. ' + RESPONSIBILITY + review_note,
                    to=[payload['document'][recipient + '_email']],
                    headers={'Message-ID': f'<endorsement-{endorsement.pk}-{recipient}@direct2logbook.com>'})
                from .email_presentation import action_email
                actions=[]
                if recipient=='instructor':
                    actions.append(('Request Changes',public_url(review_path(endorsement=endorsement))))
                    if endorsement.kind in SOLO_AUTHORIZATIONS:
                        actions.append(('Rescind',public_url(rescission_path(endorsement))))
                paragraphs = ['Your signed printable PDF is attached.', RESPONSIBILITY]
                if recipient == 'instructor' and endorsement.kind in SOLO_AUTHORIZATIONS:
                    paragraphs.append('The Rescind link remains available throughout this solo authorization. Withdrawal requires a fresh confirmation email to your original instructor address.')
                message.attach_alternative(action_email(paragraphs,actions),'text/html')
                message.attach(endorsement_pdf_filename(endorsement), pdf, 'application/pdf')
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


@shared_task(name='signature.tasks.retry_pending_endorsements')
def retry_pending_endorsements():
    cutoff = timezone.now() - timedelta(minutes=10)
    ids = EndorsementDelivery.objects.filter(sent_at__isnull=True).exclude(endorsement__kind__in=('LES', 'GND')).filter(
        Q(last_attempt__isnull=True) |
        Q(last_attempt__lt=cutoff)).values_list('endorsement_id', flat=True).distinct()[:100]
    for pk in ids:
        queue_endorsement_delivery(pk)


@shared_task(name='signature.tasks.deliver_lesson_invalidation_warnings')
def deliver_lesson_invalidation_warnings():
    """Sweep the transactional outbox; a failed recipient never blocks the other."""
    from .models import EndorsementInvalidationDelivery
    cutoff = timezone.now() - timedelta(minutes=1)
    ids = list(EndorsementInvalidationDelivery.objects.filter(sent_at__isnull=True).exclude(invalidation__endorsement__kind__in=('LES', 'GND')).filter(
        Q(last_attempt__isnull=True) | Q(last_attempt__lt=cutoff)
    ).order_by('pk').values_list('pk', flat=True)[:100])
    for pk in ids:
        with transaction.atomic():
            delivery = EndorsementInvalidationDelivery.objects.select_for_update(skip_locked=True).filter(
                pk=pk, sent_at__isnull=True).first()
            if delivery is None:
                continue
            delivery.attempts += 1
            delivery.last_attempt = timezone.now()
            try:
                event = delivery.invalidation
                endorsement = event.endorsement
                document = endorsement.signed_data['document']
                record = 'Lesson Details' if endorsement.kind in ('LES', 'GND') else 'Endorsement'
                reference = f'Flight {endorsement.flight_index}' if endorsement.kind in ('LES', 'GND') else f'{endorsement.get_kind_display()} {endorsement.pk}'
                message = EmailMessage(
                    subject=endorsement_pdf_filename(endorsement)[:-4] + (f' - Flight {endorsement.flight_index}' if endorsement.kind in ('LES', 'GND') else ''),
                    body=(f'Your signed {record} ({reference}) has been invalidated. '
                          f'Reason: {event.reason}\n\n'
                          'The original signed record is retained. Any corrected replacement requires '
                          'a new instructor signature. Previously downloaded copies do not reflect this change.'),
                    to=[document[delivery.recipient + '_email']],
                    headers={'Message-ID': f'<endorsement-invalidated-{event.pk}-{delivery.recipient}@direct2logbook.com>'})
                if event.source=='instructor_void':
                    message.attach(endorsement_pdf_filename(endorsement),endorsement_pdf(endorsement),'application/pdf')
                if message.send() != 1:
                    raise RuntimeError('Email service did not accept the warning')
                delivery.sent_at = timezone.now()
                delivery.failed = False
            except Exception:
                delivery.failed = True
                logger.exception('Lesson invalidation warning failed: delivery %s', pk)
            delivery.save()


def queue_correction_request(pk):
    try:
        with deliver_correction_requests.app.connection_for_write(connect_timeout=2) as connection:
            deliver_correction_requests.apply_async(args=[pk], connection=connection, retry=False, timeout=2)
    except Exception:
        logger.warning('Instructor correction request delivery queue unavailable for request %s', pk)


@shared_task(name='signature.tasks.deliver_correction_requests')
def deliver_correction_requests(pk=None):
    from .models import EndorsementCorrectionRequest
    from .correction_requests import public_url
    from django.urls import reverse
    cutoff = timezone.now() - timedelta(minutes=1)
    rows = EndorsementCorrectionRequest.objects.filter(notified_at__isnull=True)
    if pk is not None:
        rows = rows.filter(pk=pk)
    else:
        rows = rows.filter(Q(last_attempt__isnull=True) | Q(last_attempt__lt=cutoff))
    for key in list(rows.order_by('pk').values_list('pk', flat=True)[:100]):
        with transaction.atomic():
            row = EndorsementCorrectionRequest.objects.select_for_update(skip_locked=True).filter(pk=key, notified_at__isnull=True).first()
            if not row:
                continue
            row.attempts += 1
            row.last_attempt = timezone.now()
            try:
                from .encryption import decrypt_payload
                data = row.endorsement.signed_data['document'] if row.endorsement_id else decrypt_payload(row.invitation.encrypted_data,row.user_id)['invitation']
                if data.get('kind') == 'LES':
                    continue
                url = public_url(reverse('pilot_endorsement_correction',args=[row.pk]))
                from .record_names import record_title
                message = EmailMessage(subject=record_title(data, 'Correction Requested'),
                    body=f"{data['instructor_name']} requested a correction:\n\n{row.reason}\n\nReview and prepare the corrected details: {url}\n\nA new instructor signature is required. Signed originals stay locked and retained.",
                    to=[data['pilot_email']], headers={'Message-ID':f'<endorsement-correction-{row.pk}@direct2logbook.com>'})
                from .email_presentation import action_email
                message.attach_alternative(action_email([
                    f"{data['instructor_name']} requested a correction:", row.reason,
                    'A new instructor signature is required. Signed originals stay locked and retained.',
                ], [('Review Corrections', url)]), 'text/html')
                if message.send() != 1:
                    raise RuntimeError('Email service did not accept the correction request')
                row.notified_at = timezone.now()
            except Exception:
                logger.warning('Instructor correction request email failed: request %s', key)
            row.save(update_fields=['attempts','last_attempt','notified_at'])


def queue_invalidation_warnings():
    try:
        with deliver_lesson_invalidation_warnings.app.connection_for_write(connect_timeout=2) as connection:
            deliver_lesson_invalidation_warnings.apply_async(connection=connection,retry=False,timeout=2)
    except Exception:
        logger.warning('Invalidation warning queue unavailable; pending notices retained.')


@shared_task(name='signature.tasks.check_endorsement_expiry')
def check_endorsement_expiry(endorsement_id=None):
    """Index immutable expiry instants and notify after signing-location midnight."""
    from datetime import date
    from .models import EndorsementLifecycle
    if getattr(settings,'LOCAL_RESTORE_MODE',False) and endorsement_id is None:
        return  # A restored production copy must never bulk-email copied users.
    source=Endorsement.objects.all()
    if endorsement_id is not None:source=source.filter(pk=endorsement_id)
    for item in source.filter(lifecycle__isnull=True).order_by('pk')[:100]:
        value=item.signed_data['document'].get('authorization_expires')
        from .expiry import expiration_instant, signing_zone
        zone = signing_zone(item.signed_data)
        EndorsementLifecycle.objects.get_or_create(endorsement=item,
            defaults={'expires_on':date.fromisoformat(value) if value else None,
                      'signing_timezone':zone, 'expires_at':expiration_instant(value, zone)})
    due=EndorsementLifecycle.objects.filter(expires_at__lte=timezone.now(),notified_at__isnull=True,
        endorsement__invalidation__isnull=True,endorsement__replacement__isnull=True)
    if endorsement_id is not None:due=due.filter(endorsement_id=endorsement_id)
    for key in list(due.order_by('endorsement_id').values_list('endorsement_id',flat=True)[:100]):
        with transaction.atomic():
            row=EndorsementLifecycle.objects.select_for_update(skip_locked=True).filter(
                endorsement_id=key,notified_at__isnull=True).first()
            if not row:continue
            row.attempts+=1;row.last_attempt=timezone.now()
            try:
                from .correction_requests import public_url
                from django.urls import reverse
                from logbook.date_formats import display_date
                item=row.endorsement;data=item.signed_data['document']
                message=EmailMessage(subject=endorsement_pdf_filename(item)[:-4],
                    body=f"The authorization recorded in your endorsement expired {display_date(row.expires_on)}.\n\nThe signed record is retained. Review it with your instructor before relying on it for further solo activity.\n\n{public_url(reverse('endorsement_detail',args=[item.pk]))}",
                    to=[data['pilot_email']],headers={'Message-ID':f'<endorsement-expired-{item.pk}@direct2logbook.com>'})
                message.attach(endorsement_pdf_filename(item),endorsement_pdf(item),'application/pdf')
                if message.send()!=1:raise RuntimeError('Email service did not accept expiry notice')
                row.notified_at=timezone.now()
            except Exception:
                logger.warning('Expiry notice delivery failed: endorsement %s',key)
            row.save(update_fields=['attempts','last_attempt','notified_at'])
