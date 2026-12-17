"""Small account preference endpoint, separate from aircraft record defaults."""
from django.db import transaction
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from flights.operating_rules import FLIGHT_RULE_CHOICES
from profile.models import Profile


class FlightDefaultsSerializer(serializers.Serializer):
    operating_rule = serializers.ChoiceField(choices=FLIGHT_RULE_CHOICES, allow_blank=True)


class FlightDefaultsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({'operating_rule': Profile.objects.get(user=request.user).default_operating_rule})

    @transaction.atomic
    def patch(self, request):
        if not isinstance(request.data, dict) or set(request.data) != {'operating_rule'}:
            raise serializers.ValidationError('Supply one operating rule.')
        form = FlightDefaultsSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        profile = Profile.objects.select_for_update().get(user=request.user)
        profile.default_operating_rule = form.validated_data['operating_rule']
        profile.setup_defaults_status = 'saved'
        profile.save(update_fields=['default_operating_rule', 'setup_defaults_status'])
        return Response(form.validated_data)
