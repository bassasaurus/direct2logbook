from endorsement.participants import received, issued, accessible,can_sign_on_device
from django.utils.http import content_disposition_header
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from flights.models import Flight
from endorsement.models import Endorsement
from endorsement.forms import EndorsementForm, capture_request_digest
from endorsement.signing_service import sign_endorsement
from endorsement.endorsement_pdf import endorsement_pdf, endorsement_pdf_filename
from endorsement.tasks import queue_endorsement_delivery


def snapshot(item):
    payload = item.signed_data
    invalidation = getattr(item, 'invalidation', None)
    from endorsement.rendering import render_signature
    from endorsement.solo_rescission import status
    record_status=status(item,payload)
    return {'status':record_status,'can_open':record_status != 'expired','can_download_pdf':record_status != 'expired',
            'status_label':{'signed':'Signed','expired':'Expired','rescinded':'Rescinded','invalidated':'Invalid','previous':'Previous Version'}[record_status],
            'id': item.pk, 'submission_id': str(item.submission_id), 'flight_index': item.flight_index,
            'flight_reference': payload.get('flight_reference'), 'flight_id': item.flight_id, 'kind': item.kind, 'kind_label':item.display_title, 'completed_date': item.completed_date.isoformat(),
            'supersedes_id': item.supersedes_id, 'replaced_by_id': Endorsement.objects.filter(supersedes=item).values_list('pk', flat=True).first(),
            'invalidation': {'reason':invalidation.reason, 'source':invalidation.source, 'created_at':invalidation.created_at, 'actor_id':invalidation.actor_id} if invalidation else None,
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
        from endorsement.models import EndorsementInvitation
        from django.utils import timezone
        invitations = EndorsementInvitation.objects.filter(user=request.user, flight=flight,
            consumed_at__isnull=True, revoked_at__isnull=True, expires_at__gt=timezone.now())
        return Response({'endorsements': [snapshot(item) for item in items],
            'invitations': [{'id': row.pk, 'status': 'awaiting_instructor', 'expires_at': row.expires_at} for row in invitations]})

    def post(self, request, flight_id=None):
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
        flight = get_object_or_404(Flight.objects.select_related('aircraft_type', 'user'), pk=flight_id, user=request.user) if flight_id else None
        if not isinstance(request.data, dict):
            return Response({'detail': 'Supply endorsement details.'}, status=400)
        form = EndorsementForm(request.data, flight=flight, user=request.user)
        if not form.is_valid():
            return Response({'errors': form.errors.get_json_data()}, status=400)
        try:
            saved = sign_endorsement(request.user, flight, form)
        except ValidationError as error:
            return Response({'detail': error.messages[0]}, status=409)
        return Response({'endorsement': snapshot(saved)})


@method_decorator(never_cache, name='dispatch')
class MobileTrainingEndorsementsView(MobileEndorsementsView):
    """Account-owned endorsements; a linked flight is optional."""
    def get(self, request):
        from django.core.paginator import Paginator
        items = received(request.user,Endorsement.objects.all()).exclude(kind__in=('LES', 'GND')).prefetch_related('deliveries').order_by('-completed_date', '-pk')
        page = Paginator(items, 50).get_page(request.GET.get('page'))
        invitations = pending_endorsements(request.user,issuing=False)
        return Response({'endorsements': [snapshot(item) for item in page], 'invitations':invitations,
                         'page': page.number, 'pages': page.paginator.num_pages})


@method_decorator(never_cache, name='dispatch')
class MobileEndorsementPDFView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request, pk):
        item = get_object_or_404(accessible(request.user,Endorsement.objects.all()), pk=pk)
        from endorsement.solo_rescission import status
        if status(item,item.signed_data)=='expired':
            return Response({'detail':'This endorsement has expired. PDF viewing and sharing are unavailable.'},status=403)
        response = HttpResponse(endorsement_pdf(item), content_type='application/pdf')
        response['Content-Disposition'] = content_disposition_header(True, endorsement_pdf_filename(item))
        return response


class MobileEndorsementRetryView(APIView):
    permission_classes = [IsAuthenticated]
    def post(self, request, pk):
        item = get_object_or_404(accessible(request.user,Endorsement.objects.all()), pk=pk)
        queue_endorsement_delivery(item.pk)
        return Response({'endorsement': snapshot(item)})


@method_decorator(never_cache, name='dispatch')
class MobileEndorsementInvitationView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, flight_id=None):
        flight = get_object_or_404(Flight.objects.select_related('aircraft_type', 'user'), pk=flight_id, user=request.user) if flight_id else None
        if not isinstance(request.data, dict):
            return Response({'detail': 'Supply endorsement details.'}, status=400)
        form = EndorsementForm(request.data, flight=flight, user=request.user, details_only=True, origin='flight' if flight else 'training')
        if not form.is_valid():
            return Response({'errors': form.errors.get_json_data()}, status=400)
        from endorsement.invitations import send_invitation
        try:
            row = send_invitation(request.user, form, request.build_absolute_uri)
        except ValidationError as error:
            return Response({'detail': error.messages[0]}, status=400)
        except Exception:
            return Response({'detail': 'Invitation could not be emailed. Please try again.'}, status=503)
        return Response({'invitation_id': row.pk, 'status': 'awaiting_instructor', 'expires_at': row.expires_at})


@method_decorator(never_cache, name='dispatch')
class MobileEndorsementCatalogView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from endorsement.catalog_api import catalog_response
        flight = get_object_or_404(Flight,pk=request.GET['flight_id'],user=request.user) if request.GET.get('flight_id') else None
        return Response(catalog_response(request.user, flight))

    def post(self, request):
        from endorsement.catalog_api import preview_response
        if not isinstance(request.data, dict):
            return Response({'detail':'Supply endorsement details.'}, status=400)
        flight = get_object_or_404(Flight,pk=request.data['origin_flight_id'],user=request.user) if request.data.get('origin_flight_id') else None
        result, _ = preview_response(request.user, request.data, flight)
        return Response(result)


class MobileEndorsementInvitationResendView(APIView):
    permission_classes=[IsAuthenticated]
    def post(self,request,pk):
        from endorsement.models import EndorsementInvitation
        from endorsement.invitations import resend_invitation
        row=get_object_or_404(EndorsementInvitation,pk=pk,user=request.user)
        try:
            resend_invitation(request.user,row,request.build_absolute_uri)
        except ValidationError as error:
            return Response({'detail':error.messages[0]},status=400)
        except Exception:
            return Response({'detail':'Email could not be sent. Try again.'},status=503)
        return Response({'status':'awaiting_instructor','invitation_id':row.pk,'expires_at':row.expires_at})


def pending_endorsements(user, *, issuing):
    """Django owns availability, correction state and invitation actions."""
    from endorsement.models import EndorsementInvitation
    from endorsement.encryption import decrypt_payload
    from endorsement.catalog import short_label
    from django.utils import timezone
    from .mobile_lessons import correction
    rows = (issued if issuing else received)(user,EndorsementInvitation.objects.filter(consumed_at__isnull=True,endorsement__isnull=True)).select_related('correction_request').order_by('-created_at')
    result = []
    for row in rows:
        changes = correction(row)
        if row.revoked_at and not changes: continue
        draft = decrypt_payload(row.encrypted_data,row.user_id)['invitation']
        if draft['kind'] in ('LES', 'GND'): continue
        result.append({'id':row.pk,'kind':draft['kind'],'kind_label':short_label(draft['kind']),
            'pilot_name':draft['pilot_name'],'status':'Correction Requested' if changes else
                'Expired' if row.expires_at<=timezone.now() else 'Awaiting Instructor Signature',
            'correction_reason':changes.reason if changes else '', 'can_edit':row.user_id==user.pk and not row.flight_id,
            'can_resend':row.user_id==user.pk and not row.revoked_at and not row.account_signing,
            'can_sign_here':can_sign_on_device(user,row) and not row.revoked_at and row.expires_at>timezone.now()})
    return result
