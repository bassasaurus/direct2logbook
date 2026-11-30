"""Private instructor review links; requests never edit signed snapshots."""
from django import forms
from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from .models import Endorsement, EndorsementInvitation, EndorsementCorrectionRequest

SALT = 'signature.instructor-review.v1'
MAX_AGE = 7 * 24 * 60 * 60


class CorrectionRequestForm(forms.Form):
    reason = forms.CharField(max_length=1000, strip=True, label='What Needs Correcting?',
        widget=forms.Textarea(attrs={'class':'form-control', 'rows':3, 'required':True}))


def review_path(*, endorsement=None, invitation_data=None, token=None):
    if endorsement:
        data = {'endorsement':endorsement.pk, 'fingerprint':endorsement.fingerprint}
    else:
        from .invitations import token_digest
        data = {'invitation':str(invitation_data['submission_id']), 'digest':token_digest(token)}
    return reverse('instructor_endorsement_review', args=[signing.dumps(data, salt=SALT)])


def public_url(path):
    return (getattr(settings, 'ENDORSEMENT_PUBLIC_BASE_URL', '') or 'https://direct2logbook.com').rstrip('/') + path


def load_source(token):
    data = signing.loads(token, salt=SALT, max_age=MAX_AGE)
    if 'endorsement' in data:
        item = Endorsement.objects.select_related('user').get(pk=data['endorsement'], fingerprint=data['fingerprint'])
        return item, None
    item = EndorsementInvitation.objects.select_related('user').get(submission_id=data['invitation'], token_digest=data['digest'])
    if item.consumed_at or item.expires_at <= timezone.now() or (item.revoked_at and not hasattr(item, 'correction_request')):
        raise signing.BadSignature('Invitation unavailable')
    return None, item


@transaction.atomic
def request_correction(endorsement, invitation, reason):
    source = endorsement or invitation
    get_user_model().objects.select_for_update().get(pk=source.user_id)
    source = type(source).objects.select_for_update().get(pk=source.pk)
    if invitation and (source.consumed_at or source.expires_at <= timezone.now()):
        raise ValidationError('This invitation is no longer available.')
    target = {'endorsement':source} if endorsement else {'invitation':source}
    existing = EndorsementCorrectionRequest.objects.filter(**target).first()
    if existing:
        return existing
    if invitation and source.revoked_at:
        raise ValidationError('This invitation is no longer available.')
    row = EndorsementCorrectionRequest.objects.create(user_id=source.user_id, reason=reason, **target)
    if invitation:
        source.revoked_at = timezone.now()
        source.save(update_fields=['revoked_at'])
    from .tasks import queue_correction_request
    transaction.on_commit(lambda: queue_correction_request(row.pk))
    return row
