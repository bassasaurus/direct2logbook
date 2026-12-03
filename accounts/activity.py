"""Track real web/mobile use; support access never resets a student's clock."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from flights.local_dates import current_zone
from .models import AccountActivity


def record_activity(user):
    if not user or not user.is_authenticated or getattr(user, 'is_impersonate', False):
        return
    now = timezone.now()
    zone = current_zone()
    state = AccountActivity.objects.filter(user_id=user.pk).first()
    if state and state.last_seen_at > now - timedelta(minutes=5) and not state.notice_sent_at and state.timezone_name == zone:
        return
    # Same locking order as cleanup: account, then activity. Missing clocks
    # start now; an old last_login alone cannot trigger account removal.
    with transaction.atomic():
        if not get_user_model().objects.select_for_update().filter(pk=user.pk).exists():
            return
        AccountActivity.objects.update_or_create(user_id=user.pk, defaults={
            'last_seen_at': now, 'timezone_name': zone, 'notice_sent_at': None,
            'delete_after': None, 'notice_email_digest': '',
            'reminder_sent_at': None, 'final_notice_sent_at': None,
        })


class AccountActivityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(request, 'support_access_active', False):
            record_activity(getattr(request, 'user', None))
        return self.get_response(request)
