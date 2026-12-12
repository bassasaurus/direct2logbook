"""Endorsement HTTP views: invitations."""
from ..participants import accessible
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods
from endorsement.models import Endorsement
from .common import instructor_records_url


@login_required
@require_POST
def revoke_invitation(request, pk):
    from ..models import EndorsementInvitation
    from django.utils import timezone
    invitation = get_object_or_404(EndorsementInvitation, pk=pk, user=request.user)
    EndorsementInvitation.objects.filter(pk=invitation.pk, consumed_at__isnull=True).update(revoked_at=timezone.now())
    messages.success(request, 'Signing invitation cancelled.')
    from ..encryption import decrypt_payload
    kind = decrypt_payload(invitation.encrypted_data, request.user.pk)['invitation']['kind']
    return redirect(instructor_records_url('ground' if kind=='GND' else 'lessons' if kind=='LES' else 'endorsements') if invitation.issuing_instructor else reverse('training') + ('?tab=ground' if kind == 'GND' else '?tab=endorsements'))


@login_required
@require_POST
def resend_signing_invitation(request,pk):
    from ..models import EndorsementInvitation
    from ..invitations import resend_invitation
    row=get_object_or_404(EndorsementInvitation,pk=pk,user=request.user)
    success=False
    try:
        resend_invitation(request.user,row,request.build_absolute_uri)
        message='Invitation queued for email delivery. Use the newest email link when it arrives.'
        success=True
    except ValidationError as error:
        message=error.messages[0]
    except Exception:
        message='Email could not be sent. Please try again.'
    if 'application/json' in request.headers.get('Accept',''):
        return JsonResponse({'message':message},status=200 if success else 400)
    (messages.success if success else messages.error)(request,message)
    from ..encryption import decrypt_payload
    kind = decrypt_payload(row.encrypted_data, request.user.pk)['invitation']['kind']
    return redirect(instructor_records_url('ground' if kind=='GND' else 'lessons' if kind=='LES' else 'endorsements') if row.issuing_instructor else reverse('training') + ('?tab=ground' if kind == 'GND' else '?tab=lessons' if kind == 'LES' else '?tab=endorsements'))


@login_required
@never_cache
@require_http_methods(['GET'])
def invitation_status(request):
    """Account-owned receipts only: never return the bearer link or draft."""
    from ..models import EndorsementInvitation
    from django.utils import timezone
    ids = request.GET.getlist('id')
    if len(ids) > 200 or any(not value.isdecimal() or len(value) > 18 for value in ids):
        return JsonResponse({'error': 'Invalid invitation selection.'}, status=400)
    rows = accessible(request.user,EndorsementInvitation.objects.filter(pk__in=ids)).select_related('endorsement').only(
        'pk', 'consumed_at', 'revoked_at', 'expires_at', 'endorsement_id', 'endorsement__user_id')
    updates = []
    for row in rows:
        state = 'pending'
        if row.consumed_at:
            state = 'signed' if row.endorsement_id and accessible(request.user,Endorsement.objects.filter(pk=row.endorsement_id)).exists() else 'unavailable'
        elif row.revoked_at:
            state = 'cancelled'
        elif row.expires_at <= timezone.now():
            state = 'expired'
        item = {'id': row.pk, 'state': state}
        if state == 'signed':
            item['url'] = reverse('endorsement_detail', args=[row.endorsement_id])
        updates.append(item)
    return JsonResponse({'invitations': updates})

