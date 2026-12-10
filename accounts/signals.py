import logging
from functools import partial

from allauth.account.models import EmailAddress
from allauth.account.signals import user_signed_up
from allauth.socialaccount.signals import social_account_added
from django.conf import settings
from django.db import transaction
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.urls import reverse
from kombu.exceptions import OperationalError

from .tasks import send_google_welcome, send_google_connected, send_signup_admin_notification
from .social_providers import SOCIAL_PROVIDER_NAMES

logger = logging.getLogger(__name__)


def publish_signup_admin_notification(user_id, admin_url):
    try:
        send_signup_admin_notification.apply_async(args=(user_id, admin_url), retry=False)
    except Exception:
        logger.exception('Could not queue admin signup notification for user_id=%s', user_id)


@receiver(user_signed_up, dispatch_uid='accounts.admin_signup_notification')
def notify_admin_of_signup(sender, request, user, **kwargs):
    admin_url = request.build_absolute_uri(reverse('admin:auth_user_change', args=[user.pk]))
    transaction.on_commit(partial(publish_signup_admin_notification, user.pk, admin_url), using=user._state.db)


def publish_google_welcome(user_id, home_url, provider='google'):
    try:
        args = (user_id, home_url) if provider == 'google' else (user_id, home_url, provider)
        send_google_welcome.apply_async(args=args, retry=False)
    except OperationalError:
        logger.exception('Could not queue social sign-in welcome email for user_id=%s', user_id)


@receiver(user_signed_up, dispatch_uid='accounts.google_signup_welcome')
def google_signup_welcome(sender, request, user, sociallogin=None, **kwargs):
    if sociallogin is None or sociallogin.account.provider not in SOCIAL_PROVIDER_NAMES:
        return
    if not EmailAddress.objects.filter(user=user, email=user.email, verified=True).exists():
        return
    transaction.on_commit(
        partial(publish_google_welcome, user.pk, request.build_absolute_uri(reverse('home')), sociallogin.account.provider),
        using=user._state.db,
    )


def publish_google_connected(user_id, account_id, connections_url):
    try:
        send_google_connected.apply_async(args=(user_id, account_id, connections_url), retry=False)
    except OperationalError:
        logger.exception('Could not queue social sign-in connection email for user_id=%s', user_id)


@receiver(social_account_added, dispatch_uid='accounts.google_connected_email')
def google_connected_email(sender, request, sociallogin, **kwargs):
    account = sociallogin.account
    if account.provider not in SOCIAL_PROVIDER_NAMES:
        return
    transaction.on_commit(
        partial(publish_google_connected, account.user_id, account.pk,
                request.build_absolute_uri(reverse('socialaccount_connections'))),
        using=account._state.db,
    )


@receiver(pre_delete, sender=settings.AUTH_USER_MODEL,
          dispatch_uid='accounts.prepare_account_deletion')
def prepare_deleted_user(sender, instance, using, **kwargs):
    from .deletion import prepare_account_deletion
    prepare_account_deletion(instance, using)


from django.db.models.signals import post_save


@receiver(post_save, sender=settings.AUTH_USER_MODEL, dispatch_uid='accounts.start_activity_clock')
def start_activity_clock(sender, instance, created, raw=False, using='default', **kwargs):
    if created and not raw:
        from .models import AccountActivity
        AccountActivity.objects.using(using).get_or_create(user_id=instance.pk)


@receiver(user_signed_up, dispatch_uid='accounts.enroll_early_access')
def enroll_early_access_signup(sender, user, **kwargs):
    from .early_access import enroll_signup
    enroll_signup(user)
