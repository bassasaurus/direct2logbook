"""Endorsement HTTP views: common."""
from django.urls import reverse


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

