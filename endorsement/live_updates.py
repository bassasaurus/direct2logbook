"""Small account-scoped change tokens; no signed documents or private links leave this endpoint."""
import json
from django.db.models import Count,Max,Sum,Q
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.core.serializers.json import DjangoJSONEncoder
from .models import Endorsement,EndorsementInvitation,EndorsementCorrectionRequest
from .participants import received,issued

SECTIONS={
    'received_endorsements':(False,'endorsements'),'received_lessons':(False,'LES'),'received_ground':(False,'GND'),
    'issued_endorsements':(True,'endorsements'),'issued_lessons':(True,'LES'),'issued_ground':(True,'GND'),
}


def training_revision(user,section):
    issuing,kind=SECTIONS[section]
    scope=issued if issuing else received
    records=scope(user,Endorsement.objects.all())
    records=records.exclude(kind__in=('LES','GND')) if kind=='endorsements' else records.filter(kind=kind)
    if issuing and kind=='endorsements':
        from .instructor_records import retained_instructor_records
        records=retained_instructor_records(records)
    now=timezone.now()
    signed=records.aggregate(count=Count('pk'),last=Max('pk'),ids=Sum('pk'),created=Max('created_at'),
        invalidated=Max('invalidation__created_at'),replaced=Sum('replacement__pk'),flights=Sum('flight_id'),
        expired=Count('lifecycle',filter=Q(lifecycle__expires_at__lte=now)),test_result=Max('test_result__updated_at'))
    # Invitation kinds live in encrypted drafts. A new request of another kind
    # may trigger one harmless list refresh; checking never decrypts the drafts.
    invitations=scope(user,EndorsementInvitation.objects.filter(consumed_at__isnull=True,endorsement__isnull=True))
    pending=invitations.aggregate(count=Count('pk'),last=Max('pk'),ids=Sum('pk'),sent=Max('last_sent_at'),
        sends=Sum('send_count'),revoked=Max('revoked_at'),expires=Max('expires_at'),
        expired=Count('pk',filter=Q(expires_at__lte=now)))
    corrections=EndorsementCorrectionRequest.objects.filter(Q(endorsement__in=records)|Q(invitation__in=invitations)).aggregate(
        count=Count('pk'),last=Max('pk'),resolved=Max('resolved_at'))
    value=json.dumps([user.pk,section,bool(user.profile.cfi_features_enabled),signed,pending,corrections],cls=DjangoJSONEncoder,sort_keys=True)
    return salted_hmac('training.live-lists.v1',value,algorithm='sha256').hexdigest()
