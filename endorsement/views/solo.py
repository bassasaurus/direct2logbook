"""Endorsement HTTP views: solo."""
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from django.views.decorators.debug import sensitive_post_parameters
from endorsement.models import Endorsement


@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET','POST'])
def instructor_solo_rescission(request,token):
    from django.core import signing
    from ..solo_rescission import load_rescission,send_confirmation,RescissionRequestForm
    try:item=load_rescission(token)
    except (signing.BadSignature,Endorsement.DoesNotExist,KeyError,ValueError,TypeError):
        raise Http404('This solo authorization link is unavailable.')
    form=RescissionRequestForm(request.POST if request.method=='POST' else None)
    sent=False
    if request.method=='POST' and form.is_valid():
        try:send_confirmation(item,form.cleaned_data['reason']);sent=True
        except ValidationError as error:form.add_error(None,error)
    response=render(request,'endorsement/solo_rescission.html',{'form':form,'sent':sent,'endorsement':item,
        'document':item.signed_data['document'],'body':item.signed_data['body'],'page_title':'Withdraw Solo Authorization'})
    response['Referrer-Policy']='same-origin';response['X-Robots-Tag']='noindex, nofollow, noarchive'
    return response


@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET','POST'])
def instructor_solo_rescission_confirm(request,token):
    from ..models import EndorsementRescissionChallenge
    from ..invitations import token_digest
    from ..solo_rescission import confirm_rescission,RescissionConfirmationForm
    from django.utils import timezone
    row=get_object_or_404(EndorsementRescissionChallenge.objects.select_related('endorsement'),token_digest=token_digest(token))
    if not row.consumed_at and row.expires_at<=timezone.now():raise Http404('This confirmation expired. Request a new email.')
    form=RescissionConfirmationForm(request.POST if request.method=='POST' else None)
    finished=bool(row.consumed_at)
    if request.method=='POST' and not finished and form.is_valid():
        try:
            confirm_rescission(row)
            return redirect('instructor_solo_rescission_confirm',token=token)
        except ValidationError as error:form.add_error(None,error)
    response=render(request,'endorsement/solo_rescission_confirm.html',{'form':form,'finished':finished,
        'reason':row.reason,'endorsement':row.endorsement,'page_title':'Confirm Solo Authorization Withdrawal'})
    response['Referrer-Policy']='same-origin';response['X-Robots-Tag']='noindex, nofollow, noarchive'
    return response

