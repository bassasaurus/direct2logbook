"""Read-only billing checks for abandoned-account cleanup."""
import stripe
from django.conf import settings

from payments.models import BillingProvisioning
from payments.stripe_sdk import stripe_data
from profile.models import Profile


TERMINAL_STATUSES = frozenset({'canceled', 'incomplete_expired'})


def billing_protects_account(user, now):
    profile = Profile.objects.filter(user=user).first()
    record = BillingProvisioning.objects.filter(user=user).first()
    from .early_access import early_access_status
    early = early_access_status(user.pk, now=now)
    if early and early['active']:
        return True
    if profile and profile.free_access:
        return True
    if record and (record.status == BillingProvisioning.Status.PROCESSING or record.outcome_uncertain):
        return True
    # Preserve paid access through the recorded period, including cancellation
    # scheduled for period-end. Old flags alone are not proof of a live plan.
    if profile and profile.subscription_id and profile.end_date and profile.end_date >= now.date():
        return True
    customers = {getattr(profile, 'customer_id', ''), getattr(record, 'stripe_customer_id', '')} - {''}
    subscriptions = {getattr(profile, 'subscription_id', ''), getattr(record, 'stripe_subscription_id', '')} - {''}
    if customers or subscriptions:
        return stripe_has_open_subscription(customers, subscriptions)
    # An unexplained active flag without any provider identifiers needs review.
    return bool(profile and (profile.active or (
        (profile.monthly or profile.yearly) and not (profile.canceled or profile.expired)
        and (not profile.end_date or profile.end_date >= now.date())
    )))


def stripe_has_open_subscription(customers, subscriptions):
    """Only confirmed terminal/missing subscriptions allow cleanup.

    No Stripe resource or database row is modified. Provider/network errors and
    unrecognized statuses propagate so the job preserves the account and alerts.
    Past-due, trialing, paused and incomplete plans remain protected too.
    """
    for subscription_id in sorted(subscriptions):
        try:
            subscription = stripe_data(stripe.Subscription.retrieve(
                subscription_id, api_key=settings.STRIPE_SECRET_KEY))
        except stripe.InvalidRequestError as error:
            if error.code != 'resource_missing':
                raise
        else:
            if subscription.get('status') not in TERMINAL_STATUSES:
                return True
    for customer_id in sorted(customers):
        try:
            result = stripe.Subscription.list(customer=customer_id, status='all', limit=100,
                                              api_key=settings.STRIPE_SECRET_KEY)
        except stripe.InvalidRequestError as error:
            if error.code != 'resource_missing':
                raise
        else:
            # Pagination failures are not evidence that the customer is absent.
            for subscription in result.auto_paging_iter():
                if stripe_data(subscription).get('status') not in TERMINAL_STATUSES:
                    return True
    return False
