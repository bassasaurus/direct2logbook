from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from flights.models import Flight
from signature.models import Endorsement
from signature.endorsements import EndorsementForm, sign_endorsement, capture_request_digest
from signature.endorsement_pdf import endorsement_pdf
from signature.tasks import queue_endorsement_delivery


def snapshot(item):
    payload = item.signed_data
    from signature.rendering import render_signature
    return {'id': item.pk, 'submission_id': str(item.submission_id), 'flight_index': item.flight_index,
            'flight_id': item.flight_id, 'kind': item.kind, 'completed_date': item.completed_date.isoformat(),
            'fingerprint': item.fingerprint, 'body': payload['body'],
            'signature': render_signature(payload['strokes'], payload['aspect_ratio']), 'document': payload['document'],
            'signed_at': payload['signed_at'],
            'deliveries': [{'recipient': row.recipient, 'accepted_at': row.sent_at, 'failed': row.failed} for row in item.deliveries.all()]}


@method_decorator(never_cache, name='dispatch')
class MobileEndorsementsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, flight_id):
        flight = get_object_or_404(Flight, pk=flight_id, user=request.user)
        items = Endorsement.objects.filter(user=request.user, flight=flight).prefetch_related('deliveries')
        return Response({'endorsements': [snapshot(item) for item in items]})

    def post(self, request, flight_id):
        if not isinstance(request.data, dict):
            return Response({'detail': 'Supply endorsement details.'}, status=400)
        from uuid import UUID
        try:
            submission = UUID(str(request.data.get('submission_id', '')))
            previous = Endorsement.objects.filter(user=request.user, submission_id=submission).first()
            if previous:
                if previous.request_fingerprint != capture_request_digest(request.data, flight_id):
                    return Response({'detail': 'Signing request already used for different details.'}, status=409)
                return Response({'endorsement': snapshot(previous)})
        except (ValueError, TypeError, ValidationError):
            return Response({'detail': 'Invalid signing request. Review the details and signature.'}, status=400)
        flight = get_object_or_404(Flight.objects.select_related('aircraft_type', 'user'), pk=flight_id, user=request.user)
        if not isinstance(request.data, dict):
            return Response({'detail': 'Supply endorsement details.'}, status=400)
        form = EndorsementForm(request.data, flight=flight)
        if not form.is_valid():
            return Response({'errors': form.errors.get_json_data()}, status=400)
        try:
            saved = sign_endorsement(request.user, flight, form)
        except ValidationError as error:
            return Response({'detail': error.messages[0]}, status=409)
        return Response({'endorsement': snapshot(saved)})


@method_decorator(never_cache, name='dispatch')
class MobileEndorsementPDFView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request, pk):
        item = get_object_or_404(Endorsement, pk=pk, user=request.user)
        response = HttpResponse(endorsement_pdf(item), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="endorsement-{pk}.pdf"'
        return response


class MobileEndorsementRetryView(APIView):
    permission_classes = [IsAuthenticated]
    def post(self, request, pk):
        item = get_object_or_404(Endorsement, pk=pk, user=request.user)
        queue_endorsement_delivery(item.pk)
        return Response({'endorsement': snapshot(item)})
