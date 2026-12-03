"""Read-only support sessions. Only reviewed display routes may run as a user."""
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.cache import patch_cache_control, patch_vary_headers
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from impersonate.middleware import ImpersonateMiddleware
from impersonate.views import impersonate

from .models import SupportAccessSession

SESSION_KEY = 'support_access_session'
# Fail closed: new endpoints, API calls, private signing links, exports, billing,
# account management and even GET action/confirmation pages are excluded.
DISPLAY_ROUTES = frozenset({
    'index', 'home', 'flight_list', 'flight_detail', 'remarks',
    'flight_routes', 'flight_by_year', 'flight_by_month', 'flight_by_day',
    'aircraft_list', 'aircraft_detail', 'tailnumber_list', 'tailnumber_detail',
    'imported_list', 'imported_detail', 'geojson_airports', 'geojson_routes',
    'training', 'endorsement_list', 'endorsement_detail', 'profile', 'settings',
    'manage_reminders',
})


def session_digest(request):
    return salted_hmac('support-access-session', request.session.session_key or '').hexdigest()


def targets(request):
    return get_user_model().objects.filter(is_active=True, is_superuser=False).exclude(pk=request.user.pk)


class SupportAccessForm(forms.Form):
    reason = forms.CharField(label='Support Reason', max_length=300, min_length=10,
        help_text='Describe the support issue. Do not include passwords, certificate numbers, or private links.',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'aria-describedby': 'reason-help reason-errors'}))


def close_session(request, record, reason):
    if record:
        SupportAccessSession.objects.filter(pk=record.pk, ended_at__isnull=True).update(
            ended_at=timezone.now(), end_reason=reason)
    for key in (SESSION_KEY, '_impersonate', '_impersonate_start', '_impersonate_prev_path'):
        request.session.pop(key, None)


@never_cache
@require_http_methods(['GET', 'POST'])
def start(request, user_id):
    if not request.user.is_authenticated or not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    target = get_object_or_404(targets(request), pk=user_id)
    form = SupportAccessForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        request.session.cycle_key()
        now = timezone.now()
        with transaction.atomic():
            record = SupportAccessSession.objects.create(
                administrator=request.user, target=target, reason=form.cleaned_data['reason'],
                session_digest=session_digest(request), started_at=now,
                expires_at=now + timedelta(seconds=settings.IMPERSONATE['MAX_DURATION']))
            # Only this CSRF-protected wrapper exposes the package's start view.
            # Its own GET start/list/search URLs are deliberately not installed.
            response = impersonate(request, target.pk)
            request.session[SESSION_KEY] = str(record.pk)
        return response
    return render(request, 'accounts/support_access_start.html', {'form': form, 'target': target,
        'page_title': 'Read-Only Support Access', 'title': 'D-> | Support Access'})


@never_cache
@require_POST
def stop(request):
    if not request.user.is_authenticated:
        raise PermissionDenied
    close_session(request, getattr(request, 'support_access', None), 'stopped')
    return redirect('admin:auth_user_changelist')


class SupportAccessMiddleware(ImpersonateMiddleware):
    def process_request(self, request):
        request.support_access = None
        active = '_impersonate' in request.session or SESSION_KEY in request.session
        request.support_access_active = active
        if not active:
            return super().process_request(request)
        actor = request.user
        record = None
        record_id = request.session.get(SESSION_KEY)
        # UUID validation also handles malformed legacy/forged session values.
        try:
            record = SupportAccessSession.objects.select_related('target').filter(
                pk=record_id, session_digest=session_digest(request), ended_at__isnull=True).first()
        except (forms.ValidationError, ValueError, TypeError):
            pass
        valid = (actor.is_authenticated and actor.is_active and actor.is_superuser and record
            and record.administrator_id == actor.pk
            and record.target and record.target.is_active and not record.target.is_superuser
            and record.target_id == request.session.get('_impersonate'))
        if not valid:
            close_session(request, record, 'access_revoked')
            return HttpResponseForbidden('Support access is no longer authorized.')
        if timezone.now() >= record.expires_at:
            close_session(request, record, 'expired')
            return redirect('admin:auth_user_changelist') if request.method == 'GET' else HttpResponseForbidden('Support access expired.')
        request.support_access = record
        try:
            match = resolve(request.path_info)
        except Resolver404:
            match = None
        # Exit is a CSRF-protected POST run as the original administrator, not
        # the target. It must be handled before the package's read-only check.
        if match and match.url_name == 'support_access_stop' and not match.namespace:
            return None
        if request.method not in ('GET', 'HEAD') or not match or match.namespace or match.url_name not in DISPLAY_ROUTES:
            return HttpResponseForbidden('Read-only support access: this action is unavailable. Exit support access to continue.')
        response = super().process_request(request)
        # Never fall back silently to acting as the administrator.
        if response is None and not getattr(request.user, 'is_impersonate', False):
            close_session(request, record, 'access_revoked')
            return HttpResponseForbidden('Support access is no longer authorized.')
        return response

    def process_response(self, request, response):
        if getattr(request, 'support_access_active', False):
            patch_cache_control(response, private=True, no_store=True, no_cache=True, must_revalidate=True)
            patch_vary_headers(response, ('Cookie',))
        return response
