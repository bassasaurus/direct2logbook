"""Explicit invitation-worker helpers for existing signing workflow fixtures.

Django TestCase keeps its outer transaction open. These fixtures drain only
new invitation emails after each simulated request, as existing tests do for
signed PDF deliveries. Real commit/rollback behavior is tested separately with
TransactionTestCase in test_invitation_delivery.
"""
from django.test import Client
from rest_framework.test import APIClient


def deliver_pending_invitations():
    from .models import EndorsementInvitationDelivery
    from .tasks import deliver_invitation
    ids = list(EndorsementInvitationDelivery.objects.filter(sent_at__isnull=True,
        cancelled_at__isnull=True, attempts=0).values_list('pk', flat=True))
    for pk in ids:
        from celery.exceptions import Retry
        try:
            deliver_invitation(pk)
        except Retry:
            pass  # Worker retries do not change the already-saved HTTP response.


class InvitationEmailClient(Client):
    def request(self, **request):
        response = super().request(**request)
        deliver_pending_invitations()
        return response


class InvitationEmailAPIClient(APIClient):
    def request(self, **request):
        response = super().request(**request)
        deliver_pending_invitations()
        return response


def send_invitation(*args, **kwargs):
    from .invitations import send_invitation as create
    row = create(*args, **kwargs)
    deliver_pending_invitations()
    row.refresh_from_db()
    return row


def resend_invitation(*args, **kwargs):
    from .invitations import resend_invitation as resend
    row = resend(*args, **kwargs)
    deliver_pending_invitations()
    row.refresh_from_db()
    return row
