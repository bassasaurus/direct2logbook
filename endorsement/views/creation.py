"""Endorsement HTTP views: creation."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import JsonResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from flights.models import Flight
from endorsement.models import Endorsement
from endorsement.forms import EndorsementForm, capture_request_digest
from endorsement.documents import RESPONSIBILITY
from .common import instructor_records_url
from .common import creation_instructor_mode
from .records import invalidate_endorsement


@login_required
@require_POST
def remember_creation_role(request):
    mode = request.POST.get('mode')
    if mode not in ('request', 'issue'):
        return JsonResponse({'detail': 'Choose Student or Instructor.'}, status=400)
    if mode == 'issue' and not request.user.profile.cfi_features_enabled:
        return JsonResponse({'detail': 'Enable Instructor Features in Settings.'}, status=403)
    request.session[f'endorsement_creation_mode_{request.user.pk}'] = mode
    return JsonResponse({'mode': mode})


@login_required
@never_cache
def create_endorsement(request, flight_id=None, corrects_id=None, correction_request_id=None, edit_invitation_id=None):
    flight = get_object_or_404(Flight.objects.select_related('aircraft_type', 'user'), pk=flight_id, user=request.user) if flight_id else None
    from ..catalog import CATALOG
    initial = {'kind': request.GET['kind']} if request.GET.get('kind') in CATALOG else {}
    fresh_endorsement = not (flight_id or corrects_id or correction_request_id or edit_invitation_id) and initial.get('kind') not in ('LES', 'GND')
    selected_instructor = creation_instructor_mode(request) if fresh_endorsement and request.method == 'GET' else request.GET.get('issuing_instructor') == '1' and request.user.profile.cfi_features_enabled
    if selected_instructor:
        initial['issuing_instructor'] = True
        if not initial.get('kind') and request.user.profile.instructor_kind == 'ground_instructor':
            initial['kind'] = 'A36'
    original = get_object_or_404(Endorsement, pk=corrects_id, user=request.user) if corrects_id else None
    editing_invitation = None
    if edit_invitation_id:
        from ..models import EndorsementInvitation
        from ..encryption import decrypt_payload
        editing_invitation = get_object_or_404(EndorsementInvitation.objects.select_related('flight'),
            pk=edit_invitation_id, user=request.user)
        if editing_invitation.endorsement_id:
            return redirect('endorsement_detail', pk=editing_invitation.endorsement_id)
        if editing_invitation.consumed_at or (editing_invitation.revoked_at and request.method != 'POST'):
            raise Http404('This signing request is no longer editable.')
        initial.update(decrypt_payload(editing_invitation.encrypted_data, request.user.pk)['invitation'])
        flight = editing_invitation.flight
    correction_request = None
    if correction_request_id:
        from ..models import EndorsementCorrectionRequest
        from ..encryption import decrypt_payload
        correction_request = get_object_or_404(EndorsementCorrectionRequest.objects.select_related('invitation__flight'),
            pk=correction_request_id, user=request.user, invitation__isnull=False)
        if correction_request.resolved_at:
            return redirect('training')
        initial.update(decrypt_payload(correction_request.invitation.encrypted_data,request.user.pk)['invitation'])
        flight = correction_request.invitation.flight

    from ..catalog import available_for_new
    selected_kind = request.POST.get('kind') or request.GET.get('kind')
    if not original and selected_kind in CATALOG and not available_for_new(selected_kind):
        raise Http404('This endorsement is available only in historical records.')
    if original:
        if Endorsement.objects.filter(supersedes=original).exists():
            return redirect('endorsement_detail', pk=original.replacement.pk)
        if original.kind not in ('LES', 'GND') and not hasattr(original, 'invalidation'):
            return invalidate_endorsement(request, original.pk, create_replacement=True)
        document = original.signed_data['document']
        initial.update({key: value for key, value in document.items() if key in EndorsementForm.base_fields})
        initial.update(document.get('details', {}))
        initial.update(supersedes=original.pk, flight_index=original.flight_id,
                       correction_reason=original.invalidation.reason[:500] if hasattr(original, 'invalidation') else '')
    if original and original.flight_id:
        flight = original.flight
    origin = ('flight' if flight else 'training') if not (original or correction_request or editing_invitation) else None
    is_ground = (request.POST.get('kind') or initial.get('kind')) == 'GND'
    if is_ground:
        origin = 'ground'
    if not (original or correction_request or editing_invitation) and not initial.get('issuing_instructor'):
        initial['instructor_details_pending'] = True
    posted = request.POST.copy() if request.method == 'POST' else None
    if posted is not None and not (original or correction_request or editing_invitation):
        posted['instructor_details_pending'] = '' if EndorsementForm.base_fields['issuing_instructor'].clean(posted.get('issuing_instructor')) else '1'
    form = EndorsementForm(posted, flight=flight, user=request.user, initial=initial, details_only=True, origin=origin)
    form.correction_request = correction_request
    form.editing_invitation = editing_invitation
    if editing_invitation and not request.POST:
        form.initial.update({key: value for key, value in initial.items() if key != 'submission_id'})
    from ..catalog_api import catalog_response
    catalog = catalog_response(request.user, flight if not (original or correction_request or editing_invitation) else None,
        include_kind='GND' if is_ground else original.kind if original else initial.get('kind') if correction_request or editing_invitation else None)
    if is_ground:
        catalog['catalog'] = [row for row in catalog['catalog'] if row['kind'] == 'GND']
    if original and original.kind == 'LES':
        catalog = catalog_response(request.user, flight)
    from django import forms
    form.fields['kind'].widget = forms.HiddenInput()
    instructor_features_enabled = bool(request.user.profile.cfi_features_enabled)
    instructor_mode = form.fields['issuing_instructor'].clean(form['issuing_instructor'].value())
    can_sign_here = bool(instructor_features_enabled and instructor_mode)
    if instructor_features_enabled:
        form.fields['signing_method'] = forms.ChoiceField(required=False,
            choices=[('here', 'Sign On This Device'), ('mobile', 'Send a Signing Link')], initial='mobile',
            widget=forms.RadioSelect(attrs={'class':'form-check-input float-none mt-0 ms-0'}))
        form.initial.setdefault('signing_method', 'mobile')
    endorsement_title = next((row['label'] for row in catalog['catalog'] if row['kind']==form['kind'].value()), 'Endorsement')
    if form['kind'].value() == 'LES':
        from ..record_names import training_record_title
        endorsement_title = training_record_title(flight.logbook_number if flight else None)
    from ..catalog import catalog_groups
    groups = catalog_groups('training' if original and original.kind not in ('LES', 'GND') else 'flight' if flight else 'training')
    if request.method == 'POST':
        if instructor_mode and not instructor_features_enabled:
            form.add_error('issuing_instructor', 'Enable Instructor Features in Settings.')
        # A lost-response retry must still open the original signed copy, even
        # if its optional linked flight has since changed or been removed.
        try:
            submission = form.fields['submission_id'].clean(request.POST.get('submission_id'))
            previous = Endorsement.objects.filter(user=request.user, submission_id=submission).first()
            if previous:
                if previous.request_fingerprint != capture_request_digest(request.POST, flight_id):
                    raise ValidationError('This signing request was already used for different details. Review and sign again.')
                return redirect('endorsement_detail', pk=previous.pk)
            if form.is_valid():
                if original and (not form.original or form.original.pk != original.pk):
                    raise ValidationError('The replacement must reference this signed record.')
                from ..invitations import send_invitation
                here = request.POST.get('signing_method') == 'here'
                if here and not can_sign_here:
                    raise ValidationError('Sign On This Device is available only for your own instructor endorsements with Instructor Features enabled.')
                invitation = send_invitation(request.user, form, request.build_absolute_uri, signing_method='account' if here else 'email')
                if here:
                    return redirect('endorsement_sign_here', pk=invitation.pk)
                messages.success(request, 'Signing invitation queued for email delivery. No endorsement is signed yet.')
                if form.cleaned_data.get('issuing_instructor'):
                    return redirect(instructor_records_url('ground' if is_ground else 'lessons' if form.cleaned_data['kind']=='LES' else 'endorsements') + ('#issued-ground-training' if is_ground else ''))
                if is_ground:
                    return redirect(reverse('training') + '?tab=ground')
                if form.cleaned_data['kind']=='LES':
                    return redirect(reverse('training')+'?tab=lessons')
                return redirect('flight_detail', pk=flight.pk) if flight else redirect(reverse('training')+'?tab=endorsements')
        except ValidationError as error:
            form.add_error(None, error)
        except Exception:
            form.add_error(None, 'Invitation could not be emailed. Your details are still here; try again.')
    from ..draft_preview import draft_preview
    draft = draft_preview(form)
    try:
        instructor_display_date = form.fields['instructor_end_date'].to_python(form['instructor_end_date'].value())
    except forms.ValidationError:
        instructor_display_date = None
    from ..instructor_records import instructor_defaults
    person_prefills = None
    if instructor_features_enabled:
        person_prefills = {
            'instructor': {**instructor_defaults(request.user), 'pilot_name': '', 'pilot_email': '', 'pilot_certificate': '', 'pilot_grade': ''},
            'student': {'pilot_name': request.user.get_full_name(), 'pilot_email': request.user.email,
                        'pilot_certificate': request.user.profile.pilot_certificate_number, 'pilot_grade': '',
                        'instructor_name': '', 'instructor_email': '', 'instructor_certificate': '',
                        'instructor_date_type': 'RE', 'instructor_end_date': '',
                        'issuer_role': form['issuer_role'].value() if 'issuer_role' in form.fields else 'flight_instructor'},
        }
    return render(request, 'endorsement/endorsement_form.html', {'show_creation_role':fresh_endorsement, 'is_ground':is_ground, 'draft_preview':draft, 'instructor_features_enabled':instructor_features_enabled, 'person_prefills':person_prefills, 'instructor_display_date':instructor_display_date, 'instructor_mode':instructor_mode, 'can_sign_here':can_sign_here, 'form': form, 'flight': flight, 'responsibility': RESPONSIBILITY,
        'catalog': catalog, 'endorsement_title':endorsement_title, 'endorsement_designator':next((row['faa_designator'] for row in catalog['catalog'] if row['kind']==form['kind'].value()), ''), 'catalog_groups':groups, 'correcting': original, 'editing_invitation': editing_invitation, 'page_title':endorsement_title, 'title':'D-> | '+endorsement_title,
        'home_link': reverse('home'), 'parent_link': reverse('flight_detail',args=[flight.pk]) if flight else reverse('training'), 'parent_name': 'Flight Detail' if flight else 'Training'})


@login_required
@never_cache
@require_POST
def preview_endorsement(request):
    from ..catalog_api import preview_response
    import json
    try:
        data = json.loads(request.body)
    except (ValueError, TypeError):
        return JsonResponse({'detail':'Supply endorsement details.'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'detail':'Supply endorsement details.'}, status=400)
    flight = get_object_or_404(Flight, pk=data['origin_flight_id'], user=request.user) if data.get('origin_flight_id') else None
    result, _ = preview_response(request.user, data, flight)
    return JsonResponse(result)

