import hashlib
import json

from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from api.models import MobileSyncReceipt
from api.sync_receipts import replay_receipt
from api.revisions import flight_revision
from api.serializers import FlightSerializer
from flights.models import Approach, Flight


class OperationSerializer(serializers.Serializer):
    operation_id = serializers.UUIDField()
    action = serializers.ChoiceField(choices=['create', 'update', 'delete'])
    flight_id = serializers.IntegerField(min_value=1, required=False)
    base_revision = serializers.CharField(max_length=64, required=False)
    data = serializers.DictField(required=False)
    review_duplicates = serializers.BooleanField(required=False)
    duplicate_review_token = serializers.CharField(required=False, allow_blank=True, max_length=2048)

    def validate(self, attrs):
        if attrs['action'] != 'create' and not all(key in attrs for key in ('flight_id', 'base_revision')):
            raise serializers.ValidationError('Updates and deletes require a flight ID and base revision.')
        if attrs['action'] != 'delete' and 'data' not in attrs:
            raise serializers.ValidationError('Flight data is required.')
        return attrs


class MobileSessionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({'account_id': request.user.pk, 'sync_protocol': 1, 'aircraft_sync': True,
                         'tailnumber_sync': True, 'route_airport_validation': True, 'default_aircraft_sync': True, 'simulator_devices': True, 'flight_operating_rules': True, 'duplicate_review': True})


class MobileFlightSyncView(APIView):
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        operation = OperationSerializer(data=request.data)
        operation.is_valid(raise_exception=True)
        values = operation.validated_data
        fingerprint = hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()
        # Serialize operations per owner, including two concurrent first attempts
        # with the same UUID. Lock the flight too when editing/deleting it.
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        previous = MobileSyncReceipt.objects.filter(
            user=request.user, operation_id=values['operation_id'],
        ).first()
        if previous:
            return replay_receipt(previous, fingerprint)

        flight = None
        if values['action'] != 'create':
            flight = Flight.objects.select_for_update().filter(pk=values['flight_id'], user=request.user).first()
            if flight is None:
                return Response({'code': 'flight_missing', 'detail': 'Flight is no longer available.'}, status=409)
            compatible_revision = (values['action'] == 'update' and 'operating_rule' not in values.get('data', {}) and flight_revision(flight, include_operating_rule=False) == values['base_revision'])
            if flight_revision(flight) != values['base_revision'] and not compatible_revision:
                return Response({'code': 'flight_conflict', 'detail': 'Flight changed on the server.',
                                 'server_flight': FlightSerializer(flight, context={'request': request}).data}, status=409)

        if values['action'] == 'delete':
            flight_id = flight.pk
            flight.delete()
            result = {'operation_id': str(values['operation_id']), 'deleted_id': flight_id}
        else:
            data = dict(values['data'])
            # A full mobile snapshot replaces its approach set, unlike legacy PATCH.
            if isinstance(data.get('approaches'), list):
                data['approaches'] = [
                    {key: value for key, value in row.items() if key not in ('id', 'flight_object')}
                    if isinstance(row, dict) else row for row in data['approaches']
                ]
            serializer = FlightSerializer(flight, data=data, context={
                'request': request, 'replace_approaches': True,
            })
            serializer.is_valid(raise_exception=True)
            if flight is None and values.get('review_duplicates'):
                from api.duplicate_review import review_duplicates
                review = review_duplicates(request.user, serializer.validated_data,
                                           values.get('duplicate_review_token'), request)
                if review is not None:
                    return review
            if flight is not None:
                Approach.objects.filter(flight_object=flight).delete()
            flight = serializer.save(user=request.user)
            result = {'operation_id': str(values['operation_id']),
                      'flight': FlightSerializer(flight, context={'request': request}).data}
        # Persist the same JSON-compatible values returned over the wire. DRF's
        # decimal fields can leave Decimal objects in serializer.data, while
        # JSONField's encoder does not support them. Normalize before both the
        # receipt and response so first delivery and replay have identical types.
        result = json.loads(JSONRenderer().render(result))
        MobileSyncReceipt.objects.create(user=request.user, operation_id=values['operation_id'],
                                         request_hash=fingerprint, response=result)
        return Response(result)
