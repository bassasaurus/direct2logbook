"""Explicit batch provisioning for verified accounts with no billing identifiers.

Importing this module does not provision accounts. Existing or partially created
billing accounts must be inspected through the billing reconciliation workflow.
"""
from django.db.models import F

from payments.services import provision_trial
from profile.models import Profile


def update_profiles():
    """Provision eligible trials through the guarded service; return their count.

    Stop on a provisioning error so an uncertain Stripe outcome is reviewed
    before the batch continues. The service owns locking, idempotency, settings,
    UTC dates and persistence; no separate billing implementation lives here.
    """
    profiles = Profile.objects.filter(
        free_access=False,
        customer_id='',
        subscription_id='',
        user__is_active=True,
        user__early_access_enrollment__isnull=True,
        user__emailaddress__verified=True,
        user__emailaddress__email__iexact=F('user__email'),
    ).select_related('user').distinct().order_by('pk')

    updated = 0
    for profile in profiles.iterator():
        provision_trial(profile.user)
        updated += 1
    return updated
