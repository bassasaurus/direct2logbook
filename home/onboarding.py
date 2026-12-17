"""Account-owned setup preferences and progress derived from saved records."""
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_POST
from profile.models import Profile


def setup_context(user, *, has_aircraft, has_tailnumber, has_flight, show=False):
    profile = user.profile
    path = profile.setup_path
    # Existing accounts are not forced through onboarding after an upgrade.
    if not show and (profile.setup_dismissed or (not path and (has_aircraft or has_flight))):
        return {'visible': False}
    from flights.models import Imported
    has_balances = Imported.objects.filter(user=user).exists()
    if not show and not path and has_balances:
        return {'visible': False}
    steps = []
    def step(label, done, url, optional=False, kind=None):
        steps.append({'label': label, 'done': done, 'url': url, 'optional': optional, 'kind': kind})
    if path == 'import':
        from csv_app.models import CSVImportBatch
        step('Import and Review Your Logbook', CSVImportBatch.objects.filter(user=user, status='completed').exists(), reverse('csv_inspect'), kind='import')
    elif path == 'balances':
        step('Add an Aircraft Type', has_aircraft, reverse('aircraft_create'), kind='aircraft')
        step('Enter Previous Aircraft Totals', has_balances, reverse('imported_create'), kind='balances')
    elif path == 'fresh':
        step('Add an Aircraft Type', has_aircraft, reverse('aircraft_create'), kind='aircraft')
        step('Add a Registration', has_tailnumber, reverse('tailnumber_create'), optional=True, kind='registration')
        step('Set Flight Defaults', profile.setup_defaults_status in ('saved', 'skipped'), reverse('settings') + '?setup=1#defaults', optional=True)
        steps[-1].update(kind='defaults', skipped=profile.setup_defaults_status == 'skipped')
        step('Log Your First Flight or Simulator Session', has_flight, reverse('flight_create'), kind='flight')
    elif path == 'instructor':
        step('Enable Instructor Features and Save Your Details', profile.cfi_features_enabled, reverse('settings') + '#cfi-features-heading', kind='instructor')
        from endorsement.models import Endorsement
        step('Sign Your First Training Record', Endorsement.objects.filter(instructor_user=user).exists(), reverse('instructor_records') if profile.cfi_features_enabled else reverse('settings') + '#cfi-features-heading', kind='training')
    if path:
        step('Download the Mobile App', False, '', optional=True)
        steps[-1].update(kind='mobile', coming_soon=True)
    required = [item for item in steps if not item['optional']]
    return {'visible': True, 'path': path, 'steps': steps,
            'completed': sum(item['done'] for item in required), 'total': len(required),
            'complete': bool(required) and all(item['done'] for item in required)}


def setup_changes(action, path=''):
    if action == 'choose':
        if path not in dict(Profile._meta.get_field('setup_path').choices):
            raise ValueError('Choose a setup path.')
        changes = {'setup_path': path, 'setup_dismissed': False}
    elif action == 'skip_defaults':
        changes = {'setup_defaults_status': 'skipped'}
    elif action in ('dismiss', 'restore'):
        changes = {'setup_dismissed': action == 'dismiss'}
    else:
        raise ValueError('Choose a setup action.')
    return changes


@login_required
@require_POST
def update_setup(request):
    if getattr(request.user, 'is_impersonate', False):
        return HttpResponseForbidden()
    try:
        changes = setup_changes(request.POST.get('action'), request.POST.get('path', ''))
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    Profile.objects.filter(user=request.user).update(**changes)
    return redirect(reverse('home') + '#setup-checklist')
