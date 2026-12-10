from celery import shared_task
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.template.loader import render_to_string

from accounts.social_providers import SOCIAL_PROVIDER_NAMES

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from smtplib import SMTPException


@shared_task(ignore_result=True, autoretry_for=(SMTPException, OSError, RuntimeError),
             retry_backoff=True, retry_jitter=True, max_retries=3)
def send_signup_admin_notification(user_id, admin_url):
    recipient = getattr(settings, 'SIGNUP_NOTIFICATION_EMAIL', 'admin@direct2logbook.com')
    user = get_user_model().objects.filter(pk=user_id).first()
    if not recipient or user is None:
        return
    verified = EmailAddress.objects.filter(user=user, email=user.email, verified=True).exists()
    body = render_to_string('account/email/signup_admin.txt', {
        'name':user.get_full_name() or 'Not Provided', 'email':user.email,
        'joined':user.date_joined, 'verified':verified, 'admin_url':admin_url,
    })
    if send_mail('Direct2Logbook — New User Signup', body, settings.DEFAULT_FROM_EMAIL,
                 [recipient], fail_silently=False) != 1:
        raise RuntimeError('Mail backend did not submit signup notification')


@shared_task(ignore_result=True, max_retries=0)
def send_google_welcome(user_id, home_url, provider='google'):
    # Retain the existing Celery task name for already queued Google messages.
    if provider not in SOCIAL_PROVIDER_NAMES:
        return
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    if user is None or not EmailAddress.objects.filter(
        user=user, email=user.email, verified=True,
    ).exists():
        return
    from .models import EarlyAccessEnrollment
    enrollment = EarlyAccessEnrollment.objects.filter(user=user).first()
    body = render_to_string('account/email/google_welcome.txt', {
        'first_name': user.first_name, 'home_url': home_url,
        'provider_name': SOCIAL_PROVIDER_NAMES[provider],
        'early_access_phase': enrollment.phase if enrollment else '',
    })
    sent = send_mail('Welcome to Direct2Logbook', body, settings.DEFAULT_FROM_EMAIL,
                     [user.email], fail_silently=False)
    if sent != 1:
        raise RuntimeError('Mail backend did not submit social sign-in welcome email')


@shared_task(ignore_result=True, max_retries=0)
def send_google_connected(user_id, account_id, connections_url):
    account = SocialAccount.objects.select_related('user').filter(
        pk=account_id, user_id=user_id, provider__in=SOCIAL_PROVIDER_NAMES, user__is_active=True,
    ).first()
    if account is None:
        return
    user = account.user
    body = render_to_string('account/email/google_connected.txt', {
        'first_name': user.first_name, 'connections_url': connections_url,
        'provider_name': SOCIAL_PROVIDER_NAMES[account.provider],
    })
    sent = send_mail(f'{SOCIAL_PROVIDER_NAMES[account.provider]} sign-in linked to your Direct2Logbook account', body,
                    settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False)
    if sent != 1:
        raise RuntimeError('Mail backend did not submit social sign-in connection email')


@shared_task(bind=True, ignore_result=True, max_retries=6)
def cleanup_deleted_account(self, cleanup_id, using='default'):
    from .deletion import clean_external_resources
    try:
        clean_external_resources(cleanup_id, using)
    except Exception as error:
        raise self.retry(exc=RuntimeError(type(error).__name__), countdown=300)


from celery import shared_task


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def send_early_access_launch_notices(self):
    from .early_access import send_launch_notices
    try:
        return send_launch_notices()
    except Exception as error:
        raise self.retry(exc=error)
