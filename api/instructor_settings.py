"""Account-owned instructor preferences shared by web and mobile Settings."""
from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from profile.forms import CfiFeaturesForm
from profile.models import Profile

FIELDS = ('cfi_features_enabled', 'instructor_kind', 'instructor_certificate_number', 'instructor_date_type', 'instructor_end_date')


def preferences(profile):
    return {name: getattr(profile, name) for name in FIELDS}


def modern_client(request):
    return request.headers.get('X-Instructor-Settings-Version') == '2'


def response_preferences(profile, request):
    data = preferences(profile)
    if modern_client(request):
        data.update(schema_version=2, attestation_required=not profile.cfi_features_enabled,
            attestation_text=CfiFeaturesForm.base_fields['instructor_attestation'].label)
    return data


@method_decorator(never_cache, name='dispatch')
class InstructorSettingsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(response_preferences(Profile.objects.get(user=request.user), request))

    @transaction.atomic
    def patch(self, request):
        modern = modern_client(request)
        allowed = set(FIELDS) | ({'instructor_attestation'} if modern else set())
        if not isinstance(request.data, dict) or not request.data or set(request.data) - allowed:
            raise serializers.ValidationError('Supply instructor settings only.')
        if 'cfi_features_enabled' in request.data and type(request.data['cfi_features_enabled']) is not bool:
            raise serializers.ValidationError({'cfi_features_enabled':'Choose enabled or disabled.'})
        if any(name in request.data and not isinstance(request.data[name], str) for name in FIELDS[1:-1]) or ('instructor_end_date' in request.data and request.data['instructor_end_date'] is not None and not isinstance(request.data['instructor_end_date'], str)):
            raise serializers.ValidationError('Enter instructor type and certificate number as text.')
        if 'instructor_attestation' in request.data and type(request.data['instructor_attestation']) is not bool:
            raise serializers.ValidationError({'instructor_attestation': 'Confirm the instructor attestation.'})
        profile = Profile.objects.select_for_update().get(user=request.user)
        form = CfiFeaturesForm({**preferences(profile), **request.data}, instance=profile, preserve_disabled_settings=modern, require_attestation=modern)
        if not form.is_valid():
            raise serializers.ValidationError({name:list(errors) for name, errors in form.errors.items()})
        profile = form.save()
        return Response(response_preferences(profile, request))
