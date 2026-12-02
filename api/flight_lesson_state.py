"""Small, read-only status batches; never download signatures or invitation links."""
from django.views.decorators.cache import never_cache
from django.utils.decorators import method_decorator
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from flights.models import Flight
from flights.lesson_state import with_lesson_state


@method_decorator(never_cache, name='dispatch')
class FlightLessonStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        values = request.query_params.get('ids', '').split(',')
        if len(values) > 100 or any(not value.isascii() or not value.isdigit()
                or len(value) > 18 or int(value) < 1 for value in values):
            raise serializers.ValidationError({'ids': 'Request 1–100 flight IDs.'})
        rows = with_lesson_state(Flight.objects.filter(user=request.user, pk__in=set(map(int, values))))
        return Response({'schema_version': 1, 'flights': [
            {'id': row.pk, 'logbook_number': row.logbook_number, 'dual': row.dual,
             'second_in_command': row.second_in_command, 'solo': row.solo, 'instructor': row.instructor,
             'has_signed_lesson': row.has_signed_lesson, 'lesson_signature_pending': row.lesson_signature_pending,
             'lesson_required': row.lesson_required} for row in rows.order_by('pk')]})
