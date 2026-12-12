from django.contrib.auth.models import User, Group
from django.db import transaction
from django.db.models import Prefetch
from django.db.models.functions import Lower
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from api.ordering import natural_registration_order
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework import viewsets
from rest_framework import permissions
from rest_framework.response import Response
from api.serializers import UserSerializer, GroupSerializer, FlightSerializer, AircraftSerializer, TailNumberSerializer
from flights.models import Flight, Aircraft, TailNumber, Approach, Holding
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import action, permission_classes, api_view, authentication_classes
from rest_framework.authentication import TokenAuthentication
from django.http import HttpResponse, JsonResponse
from rest_framework.mixins import CreateModelMixin

from rest_framework.pagination import LimitOffsetPagination


class Unpaginated(LimitOffsetPagination):
    def get_next_link(self):
        return None

    def get_previous_link(self):
        return None

    def paginate_queryset(self, queryset, request, view=None):
        self.count = self.get_count(queryset)
        self.limit = self.get_limit(request)
        self.offset = self.get_offset(request)
        self.request = request
        self.display_page_controls = False

        return list(queryset)


class UserViewSet(viewsets.ReadOnlyModelViewSet):

    def get_queryset(self):

        user = self.request.user
        return User.objects.filter(pk=user.pk).order_by('pk')

    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]


# class GroupViewSet(viewsets.ModelViewSet):

#     queryset = Group.objects.all()
#     serializer_class = GroupSerializer
#     permission_classes = [permissions.IsAuthenticated]


class OwnedRecordsViewSet(viewsets.ModelViewSet):
    """Only the server chooses ownership, on both creation and update."""
    permission_classes = [IsAuthenticated]

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    def perform_update(self, serializer):
        serializer.save(user=self.request.user)


class FlightViewSet(OwnedRecordsViewSet):
    serializer_class = FlightSerializer

    def perform_destroy(self, instance):
        from flights.saving import delete_flight
        delete_flight(user=self.request.user, flight_id=instance.pk)

    def get_queryset(self):

        user = self.request.user
        from flights.lesson_state import with_lesson_state
        queryset = with_lesson_state(Flight.objects.filter(user=user))
        if getattr(self, 'action', None) in ('list', 'retrieve'):
            queryset = queryset.select_related('aircraft_type', 'registration').prefetch_related(
                Prefetch('approach_set', queryset=Approach.objects.order_by('pk'), to_attr='_api_approaches'),
                Prefetch('holding_set', queryset=Holding.objects.order_by('pk'), to_attr='_api_holding'),
            )
        return queryset.order_by('-date', '-logbook_number', '-pk')


class ProtectedReferenceViewSet(OwnedRecordsViewSet):
    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        return queryset.select_for_update() if self.action == 'destroy' else queryset

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        if not instance.can_delete():
            return Response({'detail': 'This record is in use and cannot be deleted.'},
                            status=status.HTTP_409_CONFLICT)
        self.perform_destroy(instance)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AircraftViewSet(ProtectedReferenceViewSet):

    def get_queryset(self):

        user = self.request.user
        return Aircraft.objects.filter(user=user).order_by(Lower('aircraft_type'), 'pk')

    serializer_class = AircraftSerializer
    permission_classes = [IsAuthenticated]

    pagination_class = Unpaginated

    @action(detail=True, url_path='deletion-eligibility')
    @method_decorator(never_cache)
    def deletion_eligibility(self, request, pk=None):
        return Response({'can_delete': self.get_object().can_delete()})


class TailNumberViewSet(ProtectedReferenceViewSet):

    permission_classes = [IsAuthenticated]
    serializer_class = TailNumberSerializer
    pagination_class = Unpaginated

    def get_queryset(self):
        user = self.request.user
        return natural_registration_order(TailNumber.objects.filter(user=user))
