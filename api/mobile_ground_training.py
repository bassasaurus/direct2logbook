"""Ground-only lists, history and totals; signing uses the shared invitation service."""
from decimal import Decimal
from django.core.paginator import Paginator
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from endorsement.models import Endorsement, EndorsementInvitation, GroundTrainingRecord
from endorsement.encryption import decrypt_payload
from .mobile_endorsements import snapshot
from .mobile_lessons import correction


def ground_row(item):
    document=item.signed_data['document'];previous=hasattr(item,'replacement') or hasattr(item,'invalidation')
    changes=correction(item)
    return {'id':item.pk,'kind':'GND','kind_label':'Ground Training','completed_date':item.completed_date,
        'duration':document['details']['detail_2'],'subjects':document['details']['detail_1'],
        'student':document['pilot_name'],'instructor':document['instructor_name'],'issuing':item.issuing_instructor,
        'status':'Previous Version' if previous else 'Signed','can_open':True,
        'can_replace':not hasattr(item,'replacement'),'correction_reason':changes.reason if changes else ''}


@method_decorator(never_cache,name='dispatch')
class MobileGroundTrainingView(APIView):
    permission_classes=[IsAuthenticated]

    def get(self,request):
        current=GroundTrainingRecord.objects.filter(endorsement__user=request.user,endorsement__kind='GND',
            endorsement__invalidation__isnull=True,endorsement__replacement__isnull=True,endorsement__completed_date__lte=timezone.localdate())
        totals={name:current.filter(endorsement__issuing_instructor=issuing).aggregate(total=Sum('duration'))['total'] or Decimal('0') for name,issuing in [('received',False),('given',True)]}
        records=Endorsement.objects.filter(user=request.user,kind='GND').select_related('replacement','invalidation','correction_request').order_by('-completed_date','-pk')
        page=Paginator(records,50).get_page(request.query_params.get('page'))
        pending=[]
        for invitation in EndorsementInvitation.objects.filter(user=request.user,consumed_at__isnull=True,endorsement__isnull=True).select_related('correction_request').order_by('-created_at'):
            draft=decrypt_payload(invitation.encrypted_data,request.user.pk)['invitation']
            if draft['kind']!='GND':continue
            changes=correction(invitation)
            if invitation.revoked_at and not changes:continue
            pending.append({'id':invitation.pk,'kind':'GND','kind_label':'Ground Training','issuing':invitation.issuing_instructor,
                'pilot_name':draft['pilot_name'],'status':'Correction Requested' if changes else 'Invitation Expired' if invitation.expires_at<=timezone.now() else 'Awaiting Instructor Signature',
                'awaiting_signature':not changes and not invitation.revoked_at and invitation.expires_at>timezone.now(),
                'can_edit':True,'can_resend':not invitation.revoked_at and not invitation.account_signing,
                'can_sign_here':not invitation.revoked_at and invitation.account_signing and invitation.expires_at>timezone.now() and request.user.profile.cfi_features_enabled,
                'correction_reason':changes.reason if changes else ''})
        return Response({'records':[ground_row(item) for item in page],'invitations':pending,'totals':totals,'page':page.number,'pages':page.paginator.num_pages})


@method_decorator(never_cache,name='dispatch')
class MobileGroundTrainingRecordView(APIView):
    permission_classes=[IsAuthenticated]

    def get(self,request,pk):
        item=get_object_or_404(Endorsement.objects.select_related('replacement','invalidation','correction_request'),pk=pk,user=request.user,kind='GND')
        result=snapshot(item)
        result.update(ground_row(item),can_open=True,previous=[])
        previous=item.supersedes
        while previous:
            result['previous'].append(ground_row(previous));previous=previous.supersedes
        return Response(result)
