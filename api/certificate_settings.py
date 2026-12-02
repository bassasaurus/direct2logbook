"""Encrypted pilot-certificate prefill shared with web Settings."""
from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from profile.forms import PilotCertificateForm
from profile.models import Profile


def preferences(profile):
    return {'pilot_certificate_number': profile.pilot_certificate_number}


@method_decorator(never_cache, name='dispatch')
class PilotCertificateSettingsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(preferences(Profile.objects.get(user=request.user)))

    @transaction.atomic
    def patch(self, request):
        if not isinstance(request.data, dict) or set(request.data) != {'pilot_certificate_number'}:
            raise serializers.ValidationError('Supply Pilot Certificate Number only.')
        if not isinstance(request.data['pilot_certificate_number'], str):
            raise serializers.ValidationError({'pilot_certificate_number':'Enter Certificate Number as text.'})
        profile = Profile.objects.select_for_update().get(user=request.user)
        form = PilotCertificateForm(request.data, instance=profile)
        if not form.is_valid():
            raise serializers.ValidationError({name:list(errors) for name,errors in form.errors.items()})
        return Response(preferences(form.save()))
