import logging
from functools import partial

from allauth.account.models import EmailAddress
from allauth.account.signals import email_confirmed, user_signed_up
from django.db import transaction
from django.dispatch import receiver
from kombu.exceptions import OperationalError

from payments.models import BillingProvisioning
from payments.tasks import provision_trial_task


logger = logging.getLogger("django.payments")


def publish_trial_provisioning(user_id):
    """Leave verified accounts intact if the broker cannot accept the task."""
    try:
        provision_trial_task.apply_async(args=(user_id,), retry=False)
    except OperationalError:
        # A publish error does not prove the broker never received the task.
        # Keep recovery manual; the service guards existing/uncertain attempts.
        logger.exception(
            "Could not queue trial provisioning for user_id=%s. "
            "Email verification remains saved. Delivery may be uncertain; "
            "inspect billing provisioning before manual recovery.",
            user_id,
        )


@receiver(email_confirmed, dispatch_uid="payments.queue_trial_after_email_confirmation")
def queue_trial_after_email_confirmation(sender, request, email_address, **kwargs):
    """Queue billing only after the verified email transaction commits."""
    if not email_address.verified:
        return

    from accounts.models import EarlyAccessEnrollment
    if EarlyAccessEnrollment.objects.filter(user_id=email_address.user_id).exists():
        return

    # Persist queue intent before commit, so a lost publication can be monitored.
    BillingProvisioning.objects.using(email_address._state.db).get_or_create(user_id=email_address.user_id)
    transaction.on_commit(
        partial(publish_trial_provisioning, email_address.user_id),
        using=email_address._state.db,
    )


@receiver(user_signed_up, dispatch_uid="payments.queue_trial_after_verified_google_signup")
def queue_trial_after_verified_google_signup(sender, request, user, sociallogin=None, **kwargs):
    """Trusted social providers may verify email without a confirmation link."""
    if sociallogin is None or sociallogin.account.provider not in ('google', 'apple', 'facebook'):
        return
    if not EmailAddress.objects.filter(user=user, email=user.email, verified=True).exists():
        return
    from accounts.early_access import enroll_signup
    from accounts.models import EarlyAccessEnrollment
    enroll_signup(user)
    if EarlyAccessEnrollment.objects.filter(user=user).exists():
        return
    BillingProvisioning.objects.using(user._state.db).get_or_create(user_id=user.pk)
    transaction.on_commit(partial(publish_trial_provisioning, user.pk), using=user._state.db)
