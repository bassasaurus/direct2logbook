"""Withdrawal of the original instructor's solo authorization, with fresh email proof."""
from datetime import date, timedelta
import secrets
from django import forms
from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from .models import Endorsement, EndorsementInvalidation, EndorsementInvalidationDelivery, EndorsementRescissionChallenge
from .invitations import token_digest
from .correction_requests import public_url

# These authorize solo operations; knowledge and completed-training evidence do not.
SOLO_AUTHORIZATIONS = frozenset(('A05','A06','A07','A08','A10','A11','A12','A13','A15','A16','A34','A61','A65','A76'))
SALT = 'signature.solo-rescission.v1'


class RescissionRequestForm(forms.Form):
    reason = forms.CharField(max_length=2000, strip=True, label='Reason for Rescinding Solo Authorization',
        widget=forms.Textarea(attrs={'class':'form-control','rows':3,'required':True}))


class RescissionConfirmationForm(forms.Form):
    confirm = forms.BooleanField(label='I am the instructor who signed this endorsement. I withdraw this solo authorization and understand that both the pilot and I will be notified.')


def rescission_path(endorsement):
    token = signing.dumps({'id':endorsement.pk,'fingerprint':endorsement.fingerprint},salt=SALT)
    return reverse('instructor_solo_rescission',args=[token])


def load_rescission(token):
    # The signed authorization, rather than a fixed link age, controls availability.
    data=signing.loads(token,salt=SALT)
    item=Endorsement.objects.select_related('user').get(pk=data['id'],fingerprint=data['fingerprint'],kind__in=SOLO_AUTHORIZATIONS)
    from .expiry import is_expired
    if is_expired(item.signed_data):
        raise signing.SignatureExpired('This solo authorization has expired.')
    return item


@transaction.atomic
def send_confirmation(endorsement, reason):
    get_user_model().objects.select_for_update().get(pk=endorsement.user_id)
    item=Endorsement.objects.select_for_update().get(pk=endorsement.pk,kind__in=SOLO_AUTHORIZATIONS)
    from .expiry import is_expired
    if is_expired(item.signed_data):
        raise ValidationError('This solo authorization has expired.')
    if hasattr(item,'invalidation') or Endorsement.objects.filter(supersedes=item).exists():
        raise ValidationError('This authorization is already invalidated or replaced.')
    recent=item.rescission_challenges.filter(created_at__gt=timezone.now()-timedelta(days=1))
    if recent.count()>=5 or recent.filter(created_at__gt=timezone.now()-timedelta(minutes=1)).exists():
        raise ValidationError('Wait before requesting another confirmation email.')
    token=secrets.token_urlsafe(32)
    row=EndorsementRescissionChallenge.objects.create(endorsement=item,token_digest=token_digest(token),reason=reason,
        expires_at=timezone.now()+timedelta(minutes=15))
    data=item.signed_data['document']
    url=public_url(reverse('instructor_solo_rescission_confirm',args=[token]))
    from .email_presentation import action_email
    html=action_email([f"Confirm withdrawal of the solo authorization for {data['pilot_name']}.",reason,
        'Nothing is rescinded until you review and confirm. This private link expires in 15 minutes.'],[('Rescind',url)])
    from .record_names import record_title
    sent=send_mail(record_title(data, 'Confirm Rescission'),
        f"Review your withdrawal request for {data['pilot_name']}:\n\n{reason}\n\nConfirm on your own device: {url}\n\nThis private link expires in 15 minutes. Nothing is rescinded until you confirm. If you did not request this, ignore the email.",
        settings.DEFAULT_FROM_EMAIL,[data['instructor_email']],fail_silently=False,html_message=html)
    if sent!=1:raise ValidationError('Confirmation email could not be sent. Try again.')
    return row


@transaction.atomic
def confirm_rescission(challenge):
    get_user_model().objects.select_for_update().get(pk=challenge.endorsement.user_id)
    row=EndorsementRescissionChallenge.objects.select_for_update().select_related('endorsement').get(pk=challenge.pk)
    item=row.endorsement
    if row.consumed_at:
        return item.invalidation
    if row.expires_at<=timezone.now():raise ValidationError('This confirmation expired. Request a new email.')
    if item.kind not in SOLO_AUTHORIZATIONS:raise ValidationError('Only solo authorizations can be rescinded here.')
    from .expiry import is_expired
    if is_expired(item.signed_data):
        raise ValidationError('This solo authorization has expired.')
    if hasattr(item,'invalidation') or Endorsement.objects.filter(supersedes=item).exists():
        raise ValidationError('This authorization is already invalidated or replaced.')
    event=EndorsementInvalidation.objects.create(endorsement=item,actor_id=None,source='instructor_void',reason=row.reason)
    for recipient in ('pilot','instructor'):
        EndorsementInvalidationDelivery.objects.create(invalidation=event,recipient=recipient)
    row.consumed_at=timezone.now();row.save(update_fields=['consumed_at'])
    from .tasks import queue_invalidation_warnings
    transaction.on_commit(queue_invalidation_warnings)
    return event


def status(endorsement, payload=None):
    event=getattr(endorsement,'invalidation',None)
    if event and endorsement.kind in ('LES', 'GND'):return 'previous'
    if event and event.source=='instructor_void':return 'rescinded'
    if event:return 'invalidated'
    data=(payload or endorsement.signed_data)['document']
    from .expiry import is_expired
    if is_expired(payload or endorsement.signed_data):return 'expired'
    return 'signed'
