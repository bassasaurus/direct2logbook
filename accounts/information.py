"""Authenticated account-information copy for empty-account cleanup recipients."""
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .inactivity import has_saved_records
from .activity import record_activity


@login_required
@require_GET
@never_cache
def download(request):
    user = request.user
    if getattr(request, 'support_access_active', False) or getattr(user, 'is_impersonate', False):
        return JsonResponse({'error': 'Support access cannot download private account information.'}, status=403)
    # This endpoint is specifically for empty-account notices. Logbook/training
    # exports remain in their existing workflows if the user has since added data.
    if has_saved_records(user):
        return JsonResponse({'error': 'Your saved records protect this account from automatic deletion. Use the logbook and training export options for those records.'}, status=409)
    record_activity(user)
    from allauth.account.models import EmailAddress
    from allauth.socialaccount.models import SocialAccount
    from api.models import DeviceSession
    from flights.models import AllTotal, LogbookSequence, Aircraft, TailNumber, AircraftTotal, Power, Regs, Weight, AircraftAttributeTotal
    from .models import AccountActivity
    from payments.models import BillingProvisioning
    from profile.models import Profile
    profile = Profile.objects.filter(user=user).first()
    data = {
        'account': {name: getattr(user, name) for name in ('id', 'username', 'first_name', 'last_name', 'email', 'date_joined', 'last_login', 'is_active')},
        'profile': {field.name: getattr(profile, field.name) for field in profile._meta.concrete_fields
                    if field.name not in ('id', 'user', 'encrypted_signature')} if profile else None,
        'email_addresses': list(EmailAddress.objects.filter(user=user).values('email', 'verified', 'primary')),
        'connected_accounts': list(SocialAccount.objects.filter(user=user).values('provider', 'uid', 'last_login', 'date_joined')),
        'device_sessions': list(DeviceSession.objects.filter(user=user).values('id', 'device_model', 'platform', 'os_version', 'app_version', 'created_at', 'last_seen_at', 'expires_at', 'revoked_at')),
        'activity': list(AccountActivity.objects.filter(user=user).values('last_seen_at', 'timezone_name', 'notice_sent_at', 'reminder_sent_at', 'final_notice_sent_at', 'delete_after')),
        'aircraft': list(Aircraft.objects.filter(user=user).values()),
        'registrations': list(TailNumber.objects.filter(user=user).values()),
        'summary_records': {model._meta.model_name:list(model.objects.filter(user=user).values())
                            for model in (AircraftTotal, Power, Regs, Weight, AircraftAttributeTotal)},
        'totals': list(AllTotal.objects.filter(user=user).values()),
        'logbook_sequence': list(LogbookSequence.objects.filter(user=user).values()),
        'groups': list(user.groups.values_list('name', flat=True)),
        'billing_history': list(BillingProvisioning.objects.filter(user=user).values(
            'status', 'created_at', 'updated_at', 'stripe_customer_id', 'stripe_subscription_id')),
        'note': 'Passwords, authentication tokens, private signing keys, and internal operational/audit records are not included.',
    }
    response = JsonResponse(data, json_dumps_params={'indent': 2})
    response['Content-Disposition'] = 'attachment; filename="Direct2Logbook - Account Information.json"'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
