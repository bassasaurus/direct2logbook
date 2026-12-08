from .participants import received,issued,accessible,is_instructor,can_sign_on_device
from django.utils.http import content_disposition_header
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpResponse, JsonResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods
from django.views.decorators.debug import sensitive_post_parameters
from flights.models import Flight
from endorsement.models import Endorsement
from endorsement.endorsements import EndorsementForm, RESPONSIBILITY, sign_endorsement, capture_request_digest
from endorsement.endorsement_pdf import endorsement_pdf, endorsement_pdf_filename
from endorsement.catalog import signer_date_applies
from endorsement.tasks import queue_endorsement_delivery


def instructor_records_url(section='endorsements'):
    return reverse('instructor_records') + ('?instructor_section='+section if section in ('lessons','ground') else '')


def creation_instructor_mode(request):
    """Remember the creator's chosen side without granting signing permissions."""
    key = f'endorsement_creation_mode_{request.user.pk}'
    if not request.user.profile.cfi_features_enabled:
        request.session.pop(key, None)
        return False
    selected = request.GET.get('mode')
    if selected not in ('request', 'issue'):
        selected = {'1': 'issue', '0': 'request'}.get(request.GET.get('issuing_instructor'))
    if selected:
        request.session[key] = selected
    return request.session.get(key) == 'issue'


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
def endorsement_list(request, instructor_destination=False, catalog_destination=False):
    if instructor_destination and not request.user.profile.cfi_features_enabled:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied('Enable Instructor Features in Settings.')
    if not instructor_destination and not catalog_destination and request.GET.get('tab') == 'catalog':
        return redirect('endorsement_catalog')
    if not instructor_destination and request.GET.get('tab') == 'cfi' and request.user.profile.cfi_features_enabled:
        query=request.GET.copy();query.pop('tab',None)
        return redirect(reverse('instructor_records') + ('?' + query.urlencode() if query else ''))
    from django.core.paginator import Paginator
    owned = accessible(request.user,Endorsement.objects.all()).select_related('flight', 'replacement', 'invalidation', 'test_result').order_by('-completed_date', '-pk')
    page = Paginator(received(request.user,owned).exclude(kind__in=('LES', 'GND')), 50).get_page(request.GET.get('page'))
    def records(page):
        from .solo_rescission import status
        rows = []
        for item in page:
            signed = item.signed_data
            rows.append({'status':status(item,signed), 'endorsement':item, 'document':signed['document'],
                'flight_reference':item.flight_number or signed.get('flight_reference') or item.flight_index})
        return rows
    rows = records(page)
    from .instructor_records import retained_instructor_records
    cfi_page = Paginator(retained_instructor_records(issued(request.user,owned)), 50).get_page(request.GET.get('cfi_page'))
    cfi_records = records(cfi_page)
    issued_lesson_page=Paginator(issued(request.user,owned.filter(kind='LES')),50).get_page(request.GET.get('issued_lessons_page'))
    instructor_section=request.GET.get('instructor_section','endorsements')
    if instructor_section not in ('endorsements','lessons','ground'): instructor_section='endorsements'
    from .instructor_records import InstructorTestResultForm, retention_until, tracks_test_result, test_result_summary, gold_seal_progress
    for row in cfi_records:
        row['retain_until'] = retention_until(row['endorsement'])
        row['tracks_test_result'] = tracks_test_result(row['endorsement'])
        record = row['endorsement']
        result = getattr(record, 'test_result', None)
        row['result_lockable'] = bool(result and result.outcome in ('passed', 'failed') and result.test_date)
        row['result_form'] = InstructorTestResultForm(record=record, auto_id=f'cfi-{record.pk}-%s', initial={
            'outcome':result.outcome if result else 'pending', 'test_date':result.test_date if result else None, 'first_attempt':result.first_attempt if result else False})
    from .catalog import catalog_groups
    on_training = request.resolver_match.url_name == 'training' or instructor_destination or catalog_destination
    lesson_page = Paginator(received(request.user,owned.filter(kind='LES')), 50).get_page(request.GET.get('lessons_page')) if on_training else None
    active_tab = 'cfi' if instructor_destination else request.GET.get('tab', 'endorsements')
    if active_tab == 'cfi' and not request.user.profile.cfi_features_enabled:
        active_tab = 'endorsements'
    if active_tab not in ('endorsements', 'lessons', 'ground', 'simulators', 'cfi', 'certificates'):
        active_tab = 'endorsements'
    from .models import EndorsementInvitation
    from django.utils import timezone
    pending = accessible(request.user,EndorsementInvitation.objects.filter(consumed_at__isnull=True, revoked_at__isnull=True)).order_by('-created_at')
    pending=list(pending)
    for invitation in pending: invitation.can_sign_here=can_sign_on_device(request.user,invitation)
    from .models import EndorsementCorrectionRequest
    from .encryption import decrypt_payload
    corrections = list(EndorsementCorrectionRequest.objects.filter(user=request.user,resolved_at__isnull=True).select_related('endorsement', 'invitation').order_by('-created_at'))
    def instructor_correction(item):
        record = item.endorsement if item.endorsement_id else item.invitation
        return bool(record and record.issuing_instructor)
    ground_corrections = [item for item in corrections if (item.endorsement.kind if item.endorsement_id else decrypt_payload(item.invitation.encrypted_data, request.user.pk)['invitation']['kind']) == 'GND']
    issued_ground_corrections = [item for item in ground_corrections if instructor_correction(item)]
    ground_corrections = [item for item in ground_corrections if not instructor_correction(item)]
    corrections = [item for item in corrections if item not in ground_corrections and item not in issued_ground_corrections]
    cfi_corrections = [item for item in corrections if instructor_correction(item)]
    corrections = [item for item in corrections if not instructor_correction(item)]
    lesson_pending = [item for item in pending if decrypt_payload(item.encrypted_data, item.user_id)['invitation']['kind'] == 'LES']
    issued_lesson_pending = [item for item in lesson_pending if is_instructor(request.user,item)]
    lesson_pending = [item for item in lesson_pending if not is_instructor(request.user,item)]
    pending = [item for item in pending if item not in lesson_pending and item not in issued_lesson_pending]
    ground_pending = [item for item in pending if decrypt_payload(item.encrypted_data, item.user_id)['invitation']['kind'] == 'GND']
    pending = [item for item in pending if item not in ground_pending]
    issued_ground_pending = [item for item in ground_pending if is_instructor(request.user,item)]
    ground_pending = [item for item in ground_pending if not is_instructor(request.user,item)]
    cfi_pending = [item for item in pending if is_instructor(request.user,item)]
    pending = [item for item in pending if not is_instructor(request.user,item)]
    from .certificate_progress import certificate_progress, certificate_completion, PROGRESS_CATEGORIES
    from .certificate_requirements import normalize_selection
    from .certificate_category_progress import category_context
    progress_category, progress_class, progress_pathway = normalize_selection(
        request.GET.get('category', 'A'), request.GET.get('aircraft_class', ''), request.GET.get('pathway', ''))
    progress = certificate_progress(request.user, progress_category, aircraft_class=progress_class, pathway=progress_pathway) if on_training else {}
    completion = certificate_completion(progress)
    progress_context = category_context(progress, completion, progress_category, progress_class, progress_pathway) if on_training else {}
    from .ground_training import ground_context
    from .simulator_training import simulator_context
    return render(request, 'endorsement/endorsement_list.html', {
        **(simulator_context(request) if on_training and not instructor_destination and not catalog_destination else {}),
        **(ground_context(request, owned, records) if on_training else {}), 'ground_pending':ground_pending, 'ground_corrections':ground_corrections,
        'issued_ground_pending':issued_ground_pending, 'issued_ground_corrections':issued_ground_corrections,
        'training_now':timezone.now(), 'catalog_groups':catalog_groups('training') if on_training else [],
        'lessons':records(lesson_page) if lesson_page is not None else [], 'lesson_page':lesson_page,
        'lessons_paginated':lesson_page.has_other_pages() if lesson_page is not None else False,
        'active_training_tab':active_tab, 'instructor_destination':instructor_destination, 'catalog_destination':catalog_destination,
        **progress_context, 'progress_class':progress_class, 'progress_pathway':progress_pathway,
        'certificate_completion':completion, 'certificate_progress':progress, 'progress_category':progress_category, 'progress_categories':PROGRESS_CATEGORIES,
        'progress_open':request.GET.get('open', ''),
        'instructor_section':instructor_section,'issued_lesson_pending':issued_lesson_pending,'issued_lessons':records(issued_lesson_page),'issued_lesson_page':issued_lesson_page,
        'cfi_records':cfi_records, 'cfi_page':cfi_page, 'cfi_pending':cfi_pending, 'cfi_corrections':cfi_corrections,
        'cfi_paginated':cfi_page.has_other_pages(), 'test_result_summary':test_result_summary(request.user), 'gold_seal_progress':gold_seal_progress(request.user),
        'pending_invitations': pending, 'lesson_pending': lesson_pending, 'correction_requests':corrections,
        'instructor_mode':catalog_destination and creation_instructor_mode(request),
        'endorsements': rows, 'page_obj': page, 'is_paginated': page.has_other_pages(),
        'page_title': 'New Endorsement' if catalog_destination else 'Instructor Records' if instructor_destination else 'Training' if on_training else 'Endorsements', 'title': 'D-> | New Endorsement' if catalog_destination else 'D-> | Instructor Records' if instructor_destination else 'D-> | Training',
        'home_link': reverse('home') if catalog_destination or not on_training else None,
        'parent_link': reverse('training') if catalog_destination or not on_training else reverse('home'),
        'parent_name': 'Training' if catalog_destination or not on_training else 'Home'})


@login_required
@never_cache
def create_endorsement(request, flight_id=None, corrects_id=None, correction_request_id=None, edit_invitation_id=None):
    flight = get_object_or_404(Flight.objects.select_related('aircraft_type', 'user'), pk=flight_id, user=request.user) if flight_id else None
    from .catalog import CATALOG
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
        from .models import EndorsementInvitation
        from .encryption import decrypt_payload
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
        from .models import EndorsementCorrectionRequest
        from .encryption import decrypt_payload
        correction_request = get_object_or_404(EndorsementCorrectionRequest.objects.select_related('invitation__flight'),
            pk=correction_request_id, user=request.user, invitation__isnull=False)
        if correction_request.resolved_at:
            return redirect('training')
        initial.update(decrypt_payload(correction_request.invitation.encrypted_data,request.user.pk)['invitation'])
        flight = correction_request.invitation.flight

    from .catalog import available_for_new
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
    from .catalog_api import catalog_response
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
        from .record_names import training_record_title
        endorsement_title = training_record_title(flight.logbook_number if flight else None)
    from .catalog import catalog_groups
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
                from .invitations import send_invitation
                here = request.POST.get('signing_method') == 'here'
                if here and not can_sign_here:
                    raise ValidationError('Sign On This Device is available only for your own instructor endorsements with Instructor Features enabled.')
                invitation = send_invitation(request.user, form, request.build_absolute_uri, signing_method='account' if here else 'email')
                if here:
                    return redirect('endorsement_sign_here', pk=invitation.pk)
                messages.success(request, 'Signing invitation emailed to the instructor. No endorsement is signed yet.')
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
    from .draft_preview import draft_preview
    draft = draft_preview(form)
    try:
        instructor_display_date = form.fields['instructor_end_date'].to_python(form['instructor_end_date'].value())
    except forms.ValidationError:
        instructor_display_date = None
    from .instructor_records import instructor_defaults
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
def endorsement_detail(request, pk):
    endorsement = get_object_or_404(accessible(request.user,Endorsement.objects.all()), pk=pk)
    from endorsement.rendering import render_signature
    data = endorsement.signed_data
    from .solo_rescission import status
    from .expiry import signing_zone
    from django.utils.dateparse import parse_datetime
    return render(request, 'endorsement/endorsement_detail.html', {'endorsement': endorsement, 'signed': data,
        'can_manage':endorsement.user_id==request.user.pk, 'endorsement_status':status(endorsement, data), 'expiry_timezone':signing_zone(data),
        'show_signer_date':signer_date_applies(data['document']), 'signed_at': parse_datetime(data['signed_at']), 'signature_image': render_signature(data['strokes'], data['aspect_ratio']), 'responsibility': RESPONSIBILITY,
        'page_title': 'Ground Training' if endorsement.kind == 'GND' else 'Endorsement', 'title': 'D-> | Ground Training' if endorsement.kind == 'GND' else 'D-> | Endorsement',
        'home_link': reverse('home'), 'parent_link': reverse('training'), 'parent_name': 'Training'})


@login_required
@never_cache
def download_endorsement(request, pk):
    endorsement = get_object_or_404(accessible(request.user,Endorsement.objects.all()), pk=pk)
    response = HttpResponse(endorsement_pdf(endorsement), content_type='application/pdf')
    response['Content-Disposition'] = content_disposition_header(True, endorsement_pdf_filename(endorsement))
    response['Cache-Control'] = 'no-store'
    return response


@login_required
@require_POST
def resend_endorsement(request, pk):
    endorsement = get_object_or_404(Endorsement, pk=pk, user=request.user)
    if endorsement.kind in ('LES', 'GND'):
        return redirect('endorsement_detail', pk=pk)
    # Retry pending recipients only; successfully accepted copies are not resent.
    queue_endorsement_delivery(endorsement.pk)
    messages.success(request, 'Pending endorsement copies queued for delivery.')
    return redirect('endorsement_detail', pk=pk)


@login_required
@never_cache
def endorsement_audit(request, pk):
    item = get_object_or_404(accessible(request.user,Endorsement.objects.all()), pk=pk)
    data = item.signed_data
    invalidation = getattr(item, 'invalidation', None)
    response = JsonResponse({'endorsement_id': item.pk, 'fingerprint': item.fingerprint,
        'invalidation': {'reason':invalidation.reason, 'source':invalidation.source, 'actor_id':invalidation.actor_id, 'created_at':invalidation.created_at} if invalidation else None,
        'audit': data.get('signing_audit'), 'legacy_unverified': 'signing_audit' not in data,
        'supersedes_id': item.supersedes_id,
        'replaced_by_id': Endorsement.objects.filter(supersedes=item).values_list('pk', flat=True).first()})
    response['Content-Disposition'] = f'attachment; filename="endorsement-{pk}-audit.json"'
    return response


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def invalidate_endorsement(request, pk, create_replacement=False, correct_flight=False):
    from django import forms
    from .custody import invalidate_signed_record
    class InvalidationForm(forms.Form):
        reason = forms.CharField(required=not correct_flight, max_length=500 if create_replacement else 2000, label='Changes (Optional)' if correct_flight else 'Reason',
            widget=forms.Textarea(attrs={'class':'form-control', 'rows':3}))
    item = get_object_or_404(Endorsement, pk=pk, user=request.user)
    if correct_flight and (item.kind != 'LES' or not item.flight_id):
        raise Http404('A linked lesson is required to correct a flight.')
    if correct_flight and Endorsement.objects.filter(supersedes=item).exists():
        return redirect('endorsement_detail', pk=item.replacement.pk)
    flight_correction_url = (reverse('flight_update', args=[item.flight_id]) + f'?lesson_correction={item.pk}') if correct_flight else None
    if item.is_test_endorsement and not create_replacement:
        return redirect('endorsement_correct', corrects_id=pk)
    if hasattr(item, 'invalidation'):
        if correct_flight:
            return redirect(flight_correction_url)
        if create_replacement:
            return redirect('endorsement_correct', corrects_id=pk)
        return redirect('endorsement_detail', pk=pk)
    form = InvalidationForm(request.POST if request.method == 'POST' else None,
        initial={'reason':item.correction_request.reason[:500] if create_replacement else item.correction_request.reason} if hasattr(item,'correction_request') else None)
    if request.method == 'POST' and form.is_valid():
        invalidate_signed_record(request.user, item, form.cleaned_data['reason'] or 'Flight correction: previous lesson version preserved.')
        messages.success(request, 'Previous lesson version saved. You can now correct the flight.' if item.kind == 'LES' else 'Endorsement invalidated. The original signed record is preserved; both signatories will be notified.')
        if correct_flight:
            return redirect(flight_correction_url)
        if create_replacement:
            return redirect('endorsement_correct', corrects_id=pk)
        return redirect('endorsement_detail', pk=pk)
    title = 'Correct / Replace' if item.is_test_endorsement else 'Invalidate and Create Replacement' if create_replacement else 'Invalidate Endorsement'
    if correct_flight:
        title = 'Correct Flight'
    elif create_replacement and item.kind == 'LES':
        title = 'Correct Lesson Details'
    return render(request, 'endorsement/endorsement_invalidate.html', {'form':form, 'endorsement':item, 'correct_flight':correct_flight,
        'create_replacement':create_replacement, 'page_title':title,
        'parent_link':reverse('endorsement_detail', args=[pk]), 'parent_name':'Endorsement', 'home_link':reverse('home')})


@login_required
@require_POST
def revoke_invitation(request, pk):
    from .models import EndorsementInvitation
    from django.utils import timezone
    invitation = get_object_or_404(EndorsementInvitation, pk=pk, user=request.user)
    EndorsementInvitation.objects.filter(pk=invitation.pk, consumed_at__isnull=True).update(revoked_at=timezone.now())
    messages.success(request, 'Signing invitation cancelled.')
    from .encryption import decrypt_payload
    kind = decrypt_payload(invitation.encrypted_data, request.user.pk)['invitation']['kind']
    return redirect(instructor_records_url('ground' if kind=='GND' else 'lessons' if kind=='LES' else 'endorsements') if invitation.issuing_instructor else reverse('training') + ('?tab=ground' if kind == 'GND' else '?tab=endorsements'))


@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET', 'POST'])
def sign_invitation(request, token):
    from .models import EndorsementInvitation
    from .invitations import token_digest
    invitation = get_object_or_404(EndorsementInvitation.objects.select_related('user'), token_digest=token_digest(token))
    if invitation.account_signing:
        raise Http404('Use your instructor account to sign this endorsement.')
    return _signing_response(request, invitation, token=token)


@login_required
@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET', 'POST'])
def sign_here(request, pk):
    from .models import EndorsementInvitation
    invitation = get_object_or_404(issued(request.user,EndorsementInvitation.objects.select_related('user')), pk=pk)
    if not can_sign_on_device(request.user,invitation):
        raise Http404('This signing request is not available here.')
    return _signing_response(request, invitation, account_signing=True)


def _signing_response(request, invitation, *, token=None, account_signing=False):
    from .invitations import invitation_form
    from .endorsements import CONSENT, consent_for
    from django.utils import timezone
    from .encryption import decrypt_payload
    signing_kind = decrypt_payload(invitation.encrypted_data, invitation.user_id)['invitation']['kind']
    is_ground = signing_kind == 'GND'
    account_signing=account_signing or can_sign_on_device(request.user,invitation)
    if request.method=='GET' and request.GET.get('download')=='pdf' and invitation.consumed_at and invitation.endorsement_id:
        if not account_signing and invitation.expires_at<=timezone.now(): raise Http404('This private download link expired.')
        response=HttpResponse(endorsement_pdf(invitation.endorsement),content_type='application/pdf')
        response['Content-Disposition']=content_disposition_header(True,endorsement_pdf_filename(invitation.endorsement))
        response['Cache-Control']='no-store'
        response['X-Robots-Tag']='noindex, nofollow, noarchive'
        return response
    response_context = {'is_ground':is_ground, 'account_signing':account_signing, 'consent_text': CONSENT, 'responsibility': RESPONSIBILITY,
                        'page_title': 'Instructor Signature', 'title': 'D-> | Instructor Signature'}
    if invitation.consumed_at:
        response_context['finished'] = True
        response_context['is_lesson'] = invitation.endorsement.kind in ('LES', 'GND') if invitation.endorsement_id else False
        response_context['invalidation'] = getattr(invitation.endorsement, 'invalidation', None) if invitation.endorsement_id else None
    elif invitation.revoked_at or invitation.expires_at <= timezone.now():
        raise Http404('This signing invitation is no longer available.')
    else:
        from .instructor_details import pending, details_form, complete_details, SIGNER_FIELDS
        if pending(invitation):
            values = {key:request.POST.get(key, '') for key in SIGNER_FIELDS} if request.method == 'POST' else None
            credentials = details_form(invitation, values, actor=request.user)
            if request.method == 'POST':
                try:
                    complete_details(invitation, values)
                    return redirect(request.path)
                except ValidationError as error:
                    response_context['error'] = 'Complete the instructor details before reviewing your signature.'
                    if not credentials.is_bound or credentials.is_valid():
                        credentials.add_error(None, error.messages[0])
            response_context.update(needs_instructor_details=True, instructor_details_form=credentials,
                instructor_detail_fields=[credentials[key] for key in SIGNER_FIELDS if key in credentials.fields])
            response = render(request, 'endorsement/instructor_sign.html', response_context)
            response['Cache-Control'] = 'no-store'
            response['Referrer-Policy'] = 'same-origin'
            response['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
            return response
        review = invitation_form(invitation, details_only=True)
        if not review.is_valid():
            response_context['unavailable'] = True
        else:
            from .catalog import short_label, faa_designator, signer_date_applies
            response_context.update(endorsement_title=invitation.endorsement_title, endorsement_designator=faa_designator(review.cleaned_data['kind']), consent_text=consent_for(review), show_signer_date=signer_date_applies(review.document()), document=review.document(), body=review.cleaned_data['expected_body'],
                flight=review.selected_flight, correction_reason=review.cleaned_data.get('correction_reason'))
            response_context['signature_form'] = EndorsementForm()
            if request.method == 'POST':
                response_context['verification_id'] = request.POST.get('verification_id', '')
                form = invitation_form(invitation, request.POST)
                response_context['signature_form'] = form
                if form.is_valid():
                    try:
                        sign_endorsement(invitation.user, None, form, invitation=invitation, signing_actor=request.user if account_signing else None)
                        response_context['finished'] = True
                    except ValidationError as error:
                        response_context['error'] = error.messages[0]
                else:
                    response_context['error'] = 'Draw your signature and confirm before signing.'
    wants_json = 'application/json' in request.headers.get('Accept', '')
    signed_destination = instructor_records_url('ground' if is_ground else 'lessons' if signing_kind == 'LES' else 'endorsements')
    if wants_json:
        response = JsonResponse({'signed':bool(response_context.get('finished')),
            'redirect_url':signed_destination if response_context.get('finished') and account_signing else None,
            'error':response_context.get('error') or ('Invitation needs review. Ask the pilot for a new invitation.' if response_context.get('unavailable') else '')},
            status=422 if request.method == 'POST' and not response_context.get('finished') else 200)
    elif request.method == 'POST' and response_context.get('finished'):
        # A refresh must repeat a GET, never the signature POST.
        response = redirect(signed_destination) if account_signing else redirect('endorsement_sign_invitation', token=token)
    else:
        response = render(request, 'endorsement/instructor_sign.html', response_context)
    # Keep same-origin form provenance for CSRF, while withholding private
    # invitation paths from cross-origin resources and links.
    response['Referrer-Policy'] = 'same-origin'
    response['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
    return response


@login_required
@never_cache
@require_POST
def preview_endorsement(request):
    from .catalog_api import preview_response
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


@login_required
@require_POST
def resend_signing_invitation(request,pk):
    from .models import EndorsementInvitation
    from .invitations import resend_invitation
    row=get_object_or_404(EndorsementInvitation,pk=pk,user=request.user)
    success=False
    try:
        resend_invitation(request.user,row,request.build_absolute_uri)
        message='Invitation resent. Use the newest email link.'
        success=True
    except ValidationError as error:
        message=error.messages[0]
    except Exception:
        message='Email could not be sent. Please try again.'
    if 'application/json' in request.headers.get('Accept',''):
        return JsonResponse({'message':message},status=200 if success else 400)
    (messages.success if success else messages.error)(request,message)
    from .encryption import decrypt_payload
    kind = decrypt_payload(row.encrypted_data, request.user.pk)['invitation']['kind']
    return redirect(instructor_records_url('ground' if kind=='GND' else 'lessons' if kind=='LES' else 'endorsements') if row.issuing_instructor else reverse('training') + ('?tab=ground' if kind == 'GND' else '?tab=lessons' if kind == 'LES' else '?tab=endorsements'))


@login_required
@never_cache
@require_http_methods(['GET'])
def invitation_status(request):
    """Account-owned receipts only: never return the bearer link or draft."""
    from .models import EndorsementInvitation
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


@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET', 'POST'])
def instructor_endorsement_review(request, token):
    from django.core import signing
    from .correction_requests import load_source, request_correction, CorrectionRequestForm
    from .models import EndorsementInvitation, EndorsementCorrectionRequest
    from .encryption import decrypt_payload
    from .catalog import short_label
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
        from .invitations import invitation_form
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
    from .models import EndorsementCorrectionRequest
    item = get_object_or_404(EndorsementCorrectionRequest.objects.select_related('endorsement','invitation'),pk=pk,user=request.user)
    if item.endorsement_id:
        return create_endorsement(request,corrects_id=item.endorsement_id)
    return create_endorsement(request,correction_request_id=item.pk)


@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET','POST'])
def instructor_solo_rescission(request,token):
    from django.core import signing
    from .solo_rescission import load_rescission,send_confirmation,RescissionRequestForm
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
    from .models import EndorsementRescissionChallenge
    from .invitations import token_digest
    from .solo_rescission import confirm_rescission,RescissionConfirmationForm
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


@login_required
@never_cache
@require_http_methods(['GET'])
def endorsement_status(request):
    """Account-owned lifecycle states, without decrypting signed documents."""
    from django.utils import timezone
    ids = request.GET.getlist('id')
    if len(ids) > 100 or any(not value.isdecimal() or len(value) > 18 for value in ids):
        return JsonResponse({'error':'Invalid endorsement selection.'}, status=400)
    rows = accessible(request.user,Endorsement.objects.filter(pk__in=ids)).select_related('invalidation','lifecycle')
    now = timezone.now()
    results = []
    for row in rows:
        event = getattr(row, 'invalidation', None)
        lifecycle = getattr(row, 'lifecycle', None)
        state = 'previous' if row.kind in ('LES', 'GND') and event else 'rescinded' if event and event.source == 'instructor_void' else 'invalidated' if event else 'expired' if lifecycle and lifecycle.expires_at and lifecycle.expires_at <= now else 'signed'
        results.append({'id':row.pk, 'state':state})
    return JsonResponse({'endorsements':results})


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def instructor_test_result(request, pk):
    if not request.user.profile.cfi_features_enabled: raise Http404('Enable Instructor Features in Settings.')
    from .instructor_records import InstructorTestResultForm, tracks_test_result
    endorsement = get_object_or_404(issued(request.user,Endorsement.objects.all()), pk=pk)
    if not tracks_test_result(endorsement):
        raise Http404('This endorsement does not track a test result.')
    current = getattr(endorsement, 'test_result', None)
    form = InstructorTestResultForm(request.POST or None, record=endorsement, initial={
        'outcome': current.outcome if current else 'pending', 'test_date': current.test_date if current else None, 'first_attempt': current.first_attempt if current else False})
    if request.method == 'POST' and form.is_valid():
        from .instructor_records import save_test_result
        save_test_result(endorsement,form.cleaned_data)
        if request.headers.get('Accept') == 'application/json':
            from .instructor_records import retention_until, test_result_summary, gold_seal_progress
            from logbook.date_formats import display_date
            endorsement.refresh_from_db()
            return JsonResponse({'saved':True, 'retain_until':display_date(retention_until(endorsement)),
                                 'test_result_summary':test_result_summary(request.user), 'gold_seal_progress':gold_seal_progress(request.user)})
        return redirect(reverse('instructor_records'))
    if request.method == 'POST' and request.headers.get('Accept') == 'application/json':
        return JsonResponse({'errors':form.errors.get_json_data()}, status=422)
    return render(request, 'endorsement/instructor_test_result.html', {'form':form, 'endorsement':endorsement,
        'page_title':'Student Test Result', 'title':'D-> | Student Test Result',
        'parent_name':'Training', 'parent_link':reverse('instructor_records'), 'home_link':reverse('home')},
        status=422 if request.method == 'POST' else 200)


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def correct_lesson_flight(request, pk):
    return invalidate_endorsement(request, pk, correct_flight=True)
