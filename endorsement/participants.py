"""Role-specific access to one immutable training record; encryption stays with its origin."""
from django.db.models import Q


def verified_account(email):
    from allauth.account.models import EmailAddress
    ids=list(EmailAddress.objects.filter(email__iexact=email,verified=True,user__is_active=True)
             .values_list('user_id',flat=True).distinct()[:2])
    return ids[0] if len(ids)==1 else None


def participants_for(user,document):
    issuing=bool(document.get('issuing_instructor'))
    student=verified_account(document.get('pilot_email','')) if issuing else user.pk
    instructor=user.pk if issuing else verified_account(document.get('instructor_email',''))
    return {'student_user_id':student,'instructor_user_id':instructor,'student_linked':student is not None,'instructor_linked':instructor is not None}


def received(user,queryset):
    return queryset.filter(Q(student_user=user) | Q(student_user__isnull=True,user=user,issuing_instructor=False))


def issued(user,queryset):
    return queryset.filter(Q(instructor_user=user) | Q(instructor_user__isnull=True,user=user,issuing_instructor=True))


def accessible(user,queryset):
    return queryset.filter(Q(user=user) | Q(student_user=user) | Q(instructor_user=user))


def is_instructor(user,record):
    return record.instructor_user_id==user.pk or (not record.instructor_user_id and record.user_id==user.pk and record.issuing_instructor)


def can_sign_on_device(user,invitation):
    if not user.is_authenticated or getattr(user,'is_impersonate',False) or not user.profile.cfi_features_enabled:
        return False
    if not is_instructor(user,invitation): return False
    from .encryption import decrypt_payload
    email=decrypt_payload(invitation.encrypted_data,invitation.user_id)['invitation'].get('instructor_email','')
    return verified_account(email)==user.pk or (invitation.user_id==user.pk and invitation.issuing_instructor and email.casefold()==user.email.casefold())


def reconcile_account(user):
    """Attach verified participants without copying or rewriting any signed payload."""
    from allauth.account.models import EmailAddress
    emails={email.casefold():user.pk for email in EmailAddress.objects.filter(user=user,verified=True).values_list('email',flat=True)
            if verified_account(email)==user.pk}
    return _reconcile_verified(emails)


def reconcile_verified_accounts():
    """Backfill all verified accounts in one scan, rather than one scan per user."""
    from allauth.account.models import EmailAddress
    owners={}
    for email,user_id in EmailAddress.objects.filter(verified=True,user__is_active=True).values_list('email','user_id'):
        owners.setdefault(email.casefold(),set()).add(user_id)
    return _reconcile_verified({email:next(iter(ids)) for email,ids in owners.items() if len(ids)==1})


def _reconcile_verified(emails):
    from .models import Endorsement,EndorsementInvitation
    from .encryption import decrypt_payload,SignatureDecryptionError
    if not emails: return 0
    linked=0
    missing=Q(student_user__isnull=True,student_linked=False)|Q(instructor_user__isnull=True,instructor_linked=False)
    for model,key in ((Endorsement,'endorsement'),(EndorsementInvitation,'invitation')):
        for row in model.objects.filter(missing).iterator(chunk_size=200):
            try:
                document=row.signed_data['document'] if key=='endorsement' else decrypt_payload(row.encrypted_data,row.user_id)['invitation']
            except SignatureDecryptionError:
                import logging
                logging.getLogger(__name__).warning('Training participant reconciliation skipped unreadable record %s.',row.pk)
                continue
            for role,email_field in (('student','pilot_email'),('instructor','instructor_email')):
                field=role+'_user_id';owner=emails.get(document.get(email_field,'').casefold())
                if owner is not None and getattr(row,field) is None and not getattr(row,role+'_linked'):
                    linked+=model.objects.filter(pk=row.pk,**{role+'_user__isnull':True,role+'_linked':False}).update(**{field:owner,role+'_linked':True})
    return linked
