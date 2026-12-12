"""Endorsement HTTP views: instructor."""
from ..participants import issued
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from endorsement.models import Endorsement


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def instructor_test_result(request, pk):
    if not request.user.profile.cfi_features_enabled: raise Http404('Enable Instructor Features in Settings.')
    from ..instructor_records import InstructorTestResultForm, tracks_test_result
    endorsement = get_object_or_404(issued(request.user,Endorsement.objects.all()), pk=pk)
    if not tracks_test_result(endorsement):
        raise Http404('This endorsement does not track a test result.')
    current = getattr(endorsement, 'test_result', None)
    form = InstructorTestResultForm(request.POST or None, record=endorsement, initial={
        'outcome': current.outcome if current else 'pending', 'test_date': current.test_date if current else None, 'first_attempt': current.first_attempt if current else False})
    if request.method == 'POST' and form.is_valid():
        from ..instructor_records import save_test_result
        save_test_result(endorsement,form.cleaned_data)
        if request.headers.get('Accept') == 'application/json':
            from ..instructor_records import retention_until, test_result_summary, gold_seal_progress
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

