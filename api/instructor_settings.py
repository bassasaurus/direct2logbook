"""Account-owned instructor preferences shared by web and mobile Settings."""
from django.db import transaction
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from profile.forms import CfiFeaturesForm
from profile.models import Profile

FIELDS = ('cfi_features_enabled', 'instructor_kind', 'instructor_certificate_number', 'instructor_date_type', 'instructor_end_date')


def preferences(profile):
    return {name: getattr(profile, name) for name in FIELDS}


class InstructorSettingsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(preferences(Profile.objects.get(user=request.user)))

    @transaction.atomic
    def patch(self, request):
        if not isinstance(request.data, dict) or not request.data or set(request.data) - set(FIELDS):
            raise serializers.ValidationError('Supply instructor settings only.')
        if 'cfi_features_enabled' in request.data and type(request.data['cfi_features_enabled']) is not bool:
            raise serializers.ValidationError({'cfi_features_enabled':'Choose enabled or disabled.'})
        if any(name in request.data and not isinstance(request.data[name], str) for name in FIELDS[1:-1]) or ('instructor_end_date' in request.data and request.data['instructor_end_date'] is not None and not isinstance(request.data['instructor_end_date'], str)):
            raise serializers.ValidationError('Enter instructor type and certificate number as text.')
        profile = Profile.objects.select_for_update().get(user=request.user)
        form = CfiFeaturesForm({**preferences(profile), **request.data}, instance=profile, preserve_disabled_settings=False, require_attestation=False)
        if not form.is_valid():
            raise serializers.ValidationError({name:list(errors) for name, errors in form.errors.items()})
        profile = form.save()
        return Response(preferences(profile))
