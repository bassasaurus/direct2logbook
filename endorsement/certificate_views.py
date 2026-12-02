"""Owner-scoped manual confirmations; never change signed or logged records."""
from urllib.parse import urlencode
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseBadRequest, JsonResponse
from django.template.loader import render_to_string
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from .certificate_requirements import PROGRESS_CATEGORIES, MANUAL_CHOICES, allowed_requirements
from .models import CertificateRequirementCompletion
from .certificate_progress import certificate_progress, certificate_completion


@login_required
@require_POST
def complete_requirement(request):
    category = request.POST.get('category')
    requirement = request.POST.get('requirement')
    aircraft_class = request.POST.get('aircraft_class', '')
    pathway = request.POST.get('pathway', '')
    action = request.POST.get('action')
    if category not in dict(PROGRESS_CATEGORIES) or requirement not in allowed_requirements(category, aircraft_class, pathway) or action not in ('complete','clear'):
        return HttpResponseBadRequest('Choose a valid requirement and category.')
    owner = dict(user=request.user, aircraft_category=category, aircraft_class=aircraft_class, pathway=pathway, requirement=requirement)
    certificate = requirement.split(':', 1)[0]
    wants_json = 'application/json' in request.headers.get('Accept', '')
    # A rendering/calculation failure must not leave a saved but unconfirmed change.
    with transaction.atomic():
        if action == 'complete':
            CertificateRequirementCompletion.objects.update_or_create(
                **owner, defaults={'completed_on': timezone.localdate()})
        else:
            CertificateRequirementCompletion.objects.filter(**owner).delete()
        if wants_json:
            progress = certificate_progress(request.user, category, aircraft_class=aircraft_class, pathway=pathway)
            row = next(row for row in progress[certificate]
                       if row['key'] == requirement)
            html = render_to_string('endorsement/certificate_progress_row.html',
                                    {'row': row, 'progress_category': category, 'progress_class': aircraft_class, 'progress_pathway': pathway}, request=request)
            response = JsonResponse({'requirement': requirement, 'html': html, 'certificate': certificate,
                                     'complete': certificate_completion(progress)[certificate]})
            response['Cache-Control'] = 'no-store'
    if wants_json:
        return response
    query = urlencode({'tab':'certificates', 'category':category, 'aircraft_class':aircraft_class, 'pathway':pathway, 'open':certificate})
    return redirect(reverse('training') + '?' + query + '#certificate-' + certificate)
