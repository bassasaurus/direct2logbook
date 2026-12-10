"""Phase-based access is separate from paid billing and permanent free-access flags."""
from datetime import timedelta
import logging
from allauth.account.models import EmailAddress
from django.utils import timezone
from .models import EarlyAccessEnrollment, ReleasePhase


def enroll_signup(user):
    policy = ReleasePhase.objects.filter(pk=1).first()
    if policy and policy.phase in ('alpha', 'beta') and not user.is_staff and not user.is_superuser:
        EarlyAccessEnrollment.objects.get_or_create(user=user, defaults={'phase': policy.phase})


def early_access_status(user_id, *, now=None):
    enrollment = EarlyAccessEnrollment.objects.filter(user_id=user_id).first()
    if not enrollment:
        return None
    policy = ReleasePhase.objects.filter(pk=1).first()
    deadline = policy.public_started_at + timedelta(days=30) if policy and policy.public_started_at else None
    verified = EmailAddress.objects.filter(user_id=user_id, verified=True).exists()
    return {'phase': enrollment.phase, 'ends_at': deadline,
            'active': verified and (deadline is None or (now or timezone.now()) < deadline)}


def queue_launch_notices():
    try:
        from .tasks import send_early_access_launch_notices
        send_early_access_launch_notices.apply_async(retry=False)
    except Exception:
        logging.getLogger(__name__).exception('Could not queue beta launch notices. Retry from Release Phase Admin.')


def send_launch_notices():
    from django.core.mail import send_mail
    from django.db import transaction
    policy = ReleasePhase.objects.filter(pk=1).first()
    if not policy or not policy.public_started_at:
        return 0
    deadline = policy.public_started_at + timedelta(days=30)
    sent = 0
    for pk in EarlyAccessEnrollment.objects.filter(launch_notice_sent_at__isnull=True).values_list('pk', flat=True).iterator():
        with transaction.atomic():
            record = EarlyAccessEnrollment.objects.select_for_update().select_related('user').get(pk=pk)
            if record.launch_notice_sent_at or not record.user.is_active:
                continue
            email = EmailAddress.objects.filter(user=record.user, verified=True, primary=True).values_list('email', flat=True).first()
            if not email:
                continue
            body = (f'Direct2Logbook has launched. Thank you for helping us test it.\n\n'
                    f'Your free alpha/beta access continues until {deadline:%b %d, %Y at %H:%M UTC}. '
                    'To keep logging after that, choose a subscription in your account. '
                    'You will not be charged unless you subscribe.\n\n'
                    'You can continue to view and export your existing records afterward.\n\n'
                    'Review Your Account: https://direct2logbook.com/accounts/profile/')
            if send_mail('Direct2Logbook — Your Beta Access and Public Launch', body, None, [email], fail_silently=False) != 1:
                raise RuntimeError('Launch notice delivery was not confirmed.')
            record.launch_notice_sent_at = timezone.now()
            record.save(update_fields=['launch_notice_sent_at'])
            sent += 1
    return sent


def early_access_read_only(user):
    from profile.access import has_logbook_access
    profile = getattr(user, 'profile', None)
    return bool(early_access_status(user.pk) and not has_logbook_access(profile))


def blocks_record_write(user, method, path):
    if method in ('GET', 'HEAD', 'OPTIONS') or not early_access_read_only(user):
        return False
    return path.startswith(('/api/flights/', '/api/aircraft/', '/api/tailnumbers/',
        '/api/mobile/flight-sync/', '/api/mobile/aircraft-sync/', '/api/mobile/tailnumber-sync/',
        '/api/mobile/flights/', '/api/mobile/certificate-progress/', '/api/mobile/lessons/', '/api/mobile/endorsements/', '/api/mobile/ground-training/',
        '/api/mobile/instructor/', '/training/', '/endorsements/', '/flights/', '/csv/')) and path != '/csv/output/'


class EarlyAccessReadOnlyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.http import JsonResponse
        if request.user.is_authenticated and blocks_record_write(request.user, request.method, request.path):
            return JsonResponse({'detail':'Your beta access has ended. Subscribe to add or change records. Viewing and export remain available.'}, status=403)
        return self.get_response(request)
