"""Endorsement HTTP views: catalog."""
from ..participants import received, issued, accessible, is_instructor, can_sign_on_device
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from endorsement.models import Endorsement
from .common import creation_instructor_mode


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
        from ..solo_rescission import status
        rows = []
        for item in page:
            signed = item.signed_data
            rows.append({'status':status(item,signed), 'endorsement':item, 'document':signed['document'],
                'flight_reference':item.flight_number or signed.get('flight_reference') or item.flight_index})
        return rows
    rows = records(page)
    from ..instructor_records import retained_instructor_records
    cfi_page = Paginator(retained_instructor_records(issued(request.user,owned)), 50).get_page(request.GET.get('cfi_page'))
    cfi_records = records(cfi_page)
    issued_lesson_page=Paginator(issued(request.user,owned.filter(kind='LES')),50).get_page(request.GET.get('issued_lessons_page'))
    instructor_section=request.GET.get('instructor_section','endorsements')
    if instructor_section not in ('endorsements','lessons','ground'): instructor_section='endorsements'
    from ..instructor_records import InstructorTestResultForm, retention_until, tracks_test_result, test_result_summary, gold_seal_progress
    for row in cfi_records:
        row['retain_until'] = retention_until(row['endorsement'])
        row['tracks_test_result'] = tracks_test_result(row['endorsement'])
        record = row['endorsement']
        result = getattr(record, 'test_result', None)
        row['result_lockable'] = bool(result and result.outcome in ('passed', 'failed') and result.test_date)
        row['result_form'] = InstructorTestResultForm(record=record, auto_id=f'cfi-{record.pk}-%s', initial={
            'outcome':result.outcome if result else 'pending', 'test_date':result.test_date if result else None, 'first_attempt':result.first_attempt if result else False})
    from ..catalog import catalog_groups
    on_training = request.resolver_match.url_name == 'training' or instructor_destination or catalog_destination
    lesson_page = Paginator(received(request.user,owned.filter(kind='LES')), 50).get_page(request.GET.get('lessons_page')) if on_training else None
    active_tab = 'cfi' if instructor_destination else request.GET.get('tab', 'endorsements')
    if active_tab == 'cfi' and not request.user.profile.cfi_features_enabled:
        active_tab = 'endorsements'
    if active_tab not in ('endorsements', 'lessons', 'ground', 'simulators', 'cfi', 'certificates'):
        active_tab = 'endorsements'
    from ..models import EndorsementInvitation
    from django.utils import timezone
    pending = accessible(request.user,EndorsementInvitation.objects.filter(consumed_at__isnull=True, revoked_at__isnull=True)).order_by('-created_at')
    pending=list(pending)
    for invitation in pending: invitation.can_sign_here=can_sign_on_device(request.user,invitation)
    from ..models import EndorsementCorrectionRequest
    from ..encryption import decrypt_payload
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
    from ..certificate_progress import certificate_progress, certificate_completion, PROGRESS_CATEGORIES
    from ..certificate_requirements import normalize_selection
    from ..certificate_category_progress import category_context
    progress_category, progress_class, progress_pathway = normalize_selection(
        request.GET.get('category', 'A'), request.GET.get('aircraft_class', ''), request.GET.get('pathway', ''))
    progress = certificate_progress(request.user, progress_category, aircraft_class=progress_class, pathway=progress_pathway) if on_training else {}
    completion = certificate_completion(progress)
    progress_context = category_context(progress, completion, progress_category, progress_class, progress_pathway) if on_training else {}
    from ..ground_training import ground_context
    from ..simulator_training import simulator_context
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

