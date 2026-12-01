"""Database-serialized login budgets, shared by every application worker."""
import math
from collections.abc import Mapping
from datetime import timedelta

from allauth.account.adapter import get_adapter
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.exceptions import Throttled

from api.models import LoginAttemptWindow

WINDOW = timedelta(minutes=5)


def reserve_attempt(kind, identifier, limit, now):
    key = salted_hmac('api-login-' + kind, identifier, algorithm='sha256').hexdigest()
    # A unique key plus row locking also serializes simultaneous first attempts.
    with transaction.atomic():
        row, _ = LoginAttemptWindow.objects.select_for_update().get_or_create(
            key=key, defaults={'started_at': now})
        if now >= row.started_at + WINDOW:
            row.started_at, row.attempts = now, 0
        if row.attempts >= limit:
            return max(1, math.ceil((row.started_at + WINDOW - now).total_seconds()))
        row.attempts += 1
        row.save(update_fields=['started_at', 'attempts'])
    return None


class LimitedTokenAuthView(ObtainAuthToken):
    # Do not authenticate supplied Basic/Token headers on the password-login route.
    authentication_classes = []

    def post(self, request, *args, **kwargs):
        now = timezone.now()
        # Reuse the web login's configured proxy boundary. On production's
        # private Unix socket, Nginx appends the trusted rightmost XFF address.
        address = get_adapter().get_client_ip(request)
        wait = reserve_attempt('address', address, 30, now)
        if wait:
            raise Throttled(wait=wait, detail='Too many sign-in attempts. Try again shortly.')
        username = request.data.get('username', '') if isinstance(request.data, Mapping) else ''
        if isinstance(username, str) and username.strip():
            wait = reserve_attempt('account', username.strip().casefold(), 5, now)
            if wait:
                raise Throttled(wait=wait, detail='Too many sign-in attempts. Try again shortly.')
        # Bound stale identifier storage without a new service or scheduled job.
        stale = list(LoginAttemptWindow.objects.filter(started_at__lt=now - timedelta(days=1))
                     .values_list('pk', flat=True)[:100])
        LoginAttemptWindow.objects.filter(pk__in=stale, started_at__lt=now - timedelta(days=1)).delete()
        if isinstance(request.data, Mapping) and 'device' in request.data:
            from api.device_sessions import issue_device_session
            from rest_framework.response import Response
            serializer = self.serializer_class(data=request.data, context={'request': request})
            serializer.is_valid(raise_exception=True)
            return Response(issue_device_session(serializer.validated_data['user'], request.data['device']))
        return super().post(request, *args, **kwargs)
