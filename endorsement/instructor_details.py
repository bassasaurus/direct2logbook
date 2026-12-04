"""Complete a requested endorsement's signer details before freezing its signing review."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from .encryption import decrypt_payload, encrypt_payload
from .endorsements import EndorsementForm

SIGNER_FIELDS = ('instructor_name', 'instructor_certificate', 'issuer_role',
                 'instructor_date_type', 'instructor_end_date')


def pending(invitation):
    return bool(decrypt_payload(invitation.encrypted_data, invitation.user_id)['invitation'].get('instructor_details_pending'))


def details_form(invitation, values=None, actor=None):
    draft = decrypt_payload(invitation.encrypted_data, invitation.user_id)['invitation']
    if values is None:
        initial = dict(draft)
        initial["instructor_details_pending"] = False
        if actor is not None and actor.is_authenticated:
            from .participants import can_sign_on_device
            if can_sign_on_device(actor, invitation):
                from .instructor_records import instructor_defaults
                initial.update({key:value for key,value in instructor_defaults(actor).items() if key in SIGNER_FIELDS})
        return EndorsementForm(user=invitation.user, initial=initial, details_only=True)
    if set(values)-set(SIGNER_FIELDS):
        raise ValidationError('Supply instructor details only.')
    draft.update(values)
    draft['instructor_details_pending'] = False
    return EndorsementForm(draft, user=invitation.user, details_only=True)


@transaction.atomic
def complete_details(invitation, values):
    from .models import EndorsementInvitation
    row = EndorsementInvitation.objects.select_for_update().get(pk=invitation.pk)
    if row.revoked_at or row.consumed_at or row.expires_at <= timezone.now():
        raise ValidationError('This signing invitation is no longer available.')
    draft = decrypt_payload(row.encrypted_data, row.user_id)['invitation']
    if not draft.get('instructor_details_pending'):
        # Retried preparation cannot modify a review that was already frozen.
        if any(str(draft.get(key) or '') != str(value or '') for key,value in values.items()):
            raise ValidationError('Instructor details are already confirmed. Review the current request.')
        return row
    from .invitations import invitation_form
    review = invitation_form(row, details_only=True)
    if not review.is_valid():
        raise ValidationError('Training details changed. Ask the pilot for a new invitation.')
    form = details_form(row, values)
    if not form.is_valid():
        raise ValidationError(form.errors.as_data())
    for key in SIGNER_FIELDS:
        value = form.cleaned_data.get(key, '')
        draft[key] = value.isoformat() if hasattr(value, 'isoformat') else value
    draft['instructor_details_pending'] = False
    from .verification import details_digest
    draft['_details_digest'] = details_digest(form)
    row.encrypted_data = encrypt_payload({'invitation':draft}, row.user_id)
    row.save(update_fields=['encrypted_data'])
    return row
