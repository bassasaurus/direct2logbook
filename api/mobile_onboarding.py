"""Account-owned mobile onboarding backed by the website's setup checklist."""
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView
from flights.models import Aircraft, TailNumber, Flight
from home.onboarding import setup_context, setup_changes
from profile.models import Profile


def snapshot(user, *, show=False):
    user._state.fields_cache.pop('profile', None)
    progress = setup_context(user, has_aircraft=Aircraft.objects.filter(user=user).exists(),
        has_tailnumber=TailNumber.objects.filter(user=user).exists(),
        has_flight=Flight.objects.filter(user=user).exists(), show=show)
    # Downloading the app is already complete; it isn't a mobile checklist step.
    progress['steps'] = [step for step in progress.get('steps', []) if step.get('kind') != 'mobile']
    return progress


@method_decorator(never_cache, name='dispatch')
class MobileOnboardingView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(snapshot(request.user, show=request.query_params.get('show') == '1'))

    def post(self, request):
        if getattr(request.user, 'is_impersonate', False):
            raise PermissionDenied('Support access is read-only.')
        if not isinstance(request.data, dict) or set(request.data) - {'action', 'path'}:
            raise serializers.ValidationError('Supply a setup action and, when choosing, a path.')
        try:
            changes = setup_changes(request.data.get('action'), request.data.get('path', ''))
        except ValueError as error:
            raise serializers.ValidationError(str(error)) from error
        Profile.objects.filter(user=request.user).update(**changes)
        # setup_context reads through user.profile; discard any cached old profile.
        request.user._state.fields_cache.pop('profile', None)
        return Response(snapshot(request.user, show=request.data.get('action') != 'dismiss'))
