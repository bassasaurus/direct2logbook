"""Endorsement HTTP views: corrections."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from django.views.decorators.debug import sensitive_post_parameters
from endorsement.models import Endorsement
from .creation import create_endorsement
from .records import invalidate_endorsement


@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET', 'POST'])
def instructor_endorsement_review(request, token):
    from django.core import signing
    from ..correction_requests import load_source, request_correction, CorrectionRequestForm
    from ..models import EndorsementInvitation, EndorsementCorrectionRequest
    from ..encryption import decrypt_payload
    from ..catalog import short_label
    try:
        endorsement, invitation = load_source(token)
    except (signing.BadSignature, Endorsement.DoesNotExist, EndorsementInvitation.DoesNotExist, ValueError, KeyError, TypeError):
        raise Http404('This review link expired or is no longer available.')
    target = {'endorsement':endorsement} if endorsement else {'invitation':invitation}
    existing = EndorsementCorrectionRequest.objects.filter(**target).first()
    if endorsement:
        document = endorsement.signed_data['document']
        body = endorsement.signed_data['body']
    else:
        draft = decrypt_payload(invitation.encrypted_data,invitation.user_id)['invitation']
        from ..invitations import invitation_form
        form_review = invitation_form(invitation,details_only=True)
        if not existing and not form_review.is_valid():
            raise Http404('This invitation needs review. Ask the pilot for a new invitation.')
        document = draft
        body = draft.get('expected_body','')
    form = CorrectionRequestForm(request.POST if request.method=='POST' else None)
    if request.method=='POST' and not existing and form.is_valid():
        try:
            request_correction(endorsement, invitation, form.cleaned_data['reason'])
            return redirect('instructor_endorsement_review',token=token)
        except ValidationError as error:
            form.add_error(None,error)
    response = render(request,'endorsement/instructor_review.html',{
        'document':document,'body':body,'endorsement_title':endorsement.display_title if endorsement else invitation.endorsement_title,
        'correction_request':existing,'form':form,'signed':bool(endorsement),
        'page_title':'Review Endorsement','title':'D-> | Review Endorsement'})
    response['Referrer-Policy']='same-origin'
    response['X-Robots-Tag']='noindex, nofollow, noarchive'
    return response


@login_required
@never_cache
@require_http_methods(['GET','POST'])
def pilot_endorsement_correction(request, pk):
    from ..models import EndorsementCorrectionRequest
    item = get_object_or_404(EndorsementCorrectionRequest.objects.select_related('endorsement','invitation'),pk=pk,user=request.user)
    if item.endorsement_id:
        return create_endorsement(request,corrects_id=item.endorsement_id)
    return create_endorsement(request,correction_request_id=item.pk)


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def correct_lesson_flight(request, pk):
    return invalidate_endorsement(request, pk, correct_flight=True)

