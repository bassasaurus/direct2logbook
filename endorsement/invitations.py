"""Instructor-only signing through an expiring bearer link; legacy codes remain supported."""
from datetime import timedelta
import hashlib
import secrets
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from .delivery import send_training_mail as send_mail
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from .encryption import encrypt_payload, decrypt_payload
from .models import EndorsementInvitation
from .endorsements import EndorsementForm


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def invitation_limits_disabled():
    return bool(settings.DEBUG and getattr(settings,'LOCAL_RESTORE_MODE',False)
                and getattr(settings,'LOCAL_ENDORSEMENT_DISABLE_INVITATION_LIMITS',False))


def send_invitation(user, form, build_url, *, signing_method='email'):
    if signing_method not in ('email', 'account'):
        raise ValidationError('Choose a signing method.')
    if signing_method == 'account':
        require_account_signer(user, form)
    now = timezone.now()
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        existing = EndorsementInvitation.objects.filter(user=user, submission_id=form.cleaned_data['submission_id']).first()
        if existing:
            if existing.revoked_at or existing.expires_at <= now:
                raise ValidationError('This invitation expired or was cancelled. Start a new request.')
            draft = decrypt_payload(existing.encrypted_data, user.pk)['invitation']
            from .verification import details_digest
            if draft.get('_signing_method', 'email') != signing_method:
                raise ValidationError('This request already uses a different signing method. Edit it to change methods.')
            if draft.get('_request_digest', draft.get('_details_digest')) != details_digest(form):
                raise ValidationError('This invitation was already used for different details. Start a new request.')
            return existing
        editing = getattr(form, 'editing_invitation', None)
        if editing:
            editing = EndorsementInvitation.objects.select_for_update().get(pk=editing.pk, user=user)
            if editing.consumed_at or editing.endorsement_id:
                raise ValidationError('This endorsement has already been signed. Preserve it and create a signed replacement.')
            if editing.revoked_at:
                raise ValidationError('This signing request is no longer editable. Start a new request.')
        recent = EndorsementInvitation.objects.filter(user=user, created_at__gt=now-timedelta(hours=1))
        if not invitation_limits_disabled():
            if recent.count()>=5:
                raise ValidationError('Hourly invitation limit reached (five per account). Try again after an earlier invitation is one hour old.')
            if recent.filter(created_at__gt=now-timedelta(seconds=60)).exists():
                raise ValidationError('Wait one minute before sending another invitation.')
        if form.cleaned_data.get('kind') == 'LES' and not form.cleaned_data.get('issuing_instructor'):
            from flights.lesson_state import apply_lesson_dual
            if form.selected_flight:
                from flights.models import Flight
                form.selected_flight = Flight.objects.select_for_update().get(pk=form.selected_flight.pk, user=user)
                apply_lesson_dual(form.selected_flight)
        # Never send a signature, a preaccepted consent, or a reusable password.
        data = {name: value.isoformat() if hasattr(value, 'isoformat') else str(value) if name == 'submission_id' else value
                for name, value in form.cleaned_data.items()
                if name not in ('signature', 'strokes', 'stroke_aspect_ratio', 'signed_at', 'signing_timezone', 'consent', 'verification_id', 'verification_code')}
        import json
        from django.core.serializers.json import DjangoJSONEncoder
        data = json.loads(json.dumps(data, cls=DjangoJSONEncoder))
        data['flight_index'] = form.selected_flight.pk if form.selected_flight else None
        from .verification import details_digest
        data['_signing_method'] = signing_method
        data['_entry_point'] = 'flight' if form.selected_flight else 'training'
        data['_details_digest'] = details_digest(form)
        data['_request_digest'] = data['_details_digest']
        data['_flight_snapshot'] = flight_snapshot(form.selected_flight)
        token = secrets.token_urlsafe(32)
        from .participants import participants_for
        row = EndorsementInvitation.objects.create(user=user, flight=form.selected_flight, **participants_for(user,form.cleaned_data),
            issuing_instructor=bool(form.cleaned_data.get('issuing_instructor')), submission_id=form.cleaned_data['submission_id'],
            token_digest=token_digest(token), encrypted_data=encrypt_payload({'invitation': data}, user.pk),
            expires_at=now+timedelta(hours=24), last_sent_at=None, send_count=0)
        if getattr(form, 'original', None) and form.original.kind not in ('LES', 'GND'):
            from .custody import invalidate_signed_record
            invalidate_signed_record(user, form.original, form.cleaned_data['correction_reason'])
        from .models import EndorsementCorrectionRequest
        requests = EndorsementCorrectionRequest.objects.filter(user=user, resolved_at__isnull=True)
        if getattr(form, 'original', None):
            requests.filter(endorsement=form.original).update(resolved_at=now)
        if getattr(form, 'correction_request', None):
            requests.filter(pk=form.correction_request.pk).update(resolved_at=now)
        if editing:
            editing.revoked_at = now
            editing.save(update_fields=['revoked_at'])
            requests.filter(invitation=editing).update(resolved_at=now)
        from .notifications import queue_notice
        queue_notice(invitation=row)
        if signing_method == 'email':
            schedule_invitation_email(row, data, token, build_url, flight=form.selected_flight)
        return row


def invitation_form(invitation, signature_data=None, *, details_only=False):
    draft = decrypt_payload(invitation.encrypted_data, invitation.user_id)['invitation']
    from flights.models import Flight
    flight = Flight.objects.select_related('aircraft_type', 'registration').filter(pk=draft['flight_index'], user=invitation.user).first()
    if draft.get('flight_index') and (not flight or flight_snapshot(flight) != draft.get('_flight_snapshot')):
        # Changing the associated training after invitation requires a fresh review.
        draft['flight_index'] = ''
    # The public request may only supply signing actions, never replace the draft.
    if signature_data:
        for key in ('strokes', 'stroke_aspect_ratio', 'signed_at', 'signing_timezone', 'consent', 'verification_id', 'verification_code'):
            draft[key] = signature_data.get(key, '')
    # Previously issued invitations may still reference a flight for a formal
    # endorsement. Preserve that reviewed draft; new entry points enforce the
    # current Training / Lesson Details split before creating invitations.
    form = EndorsementForm(draft, user=invitation.user, details_only=details_only)
    if form.is_valid():
        from .verification import details_digest
        if draft.get('_details_digest') != details_digest(form):
            # Retain already-issued lesson links when only the copy-delivery consent changed.
            # The instructor reviews the new consent before signing; its full text is audited.
            old_consent = ('I am the person named above. I am authorized to make this certification, '
                'have reviewed all details and limitations, and intend to sign it. Send a copy to the pilot and me.')
            legacy_lesson = form.cleaned_data.get('kind') == 'LES' and draft.get('_details_digest') == details_digest(form, consent_text=old_consent)
            if not legacy_lesson:
                form.add_error(None, 'Training details changed. Ask the pilot for a new invitation.')
    return form


def flight_snapshot(flight):
    if flight is None:
        return None
    fields = ('date', 'route', 'duration', 'aircraft_type_id', 'registration_id', 'remarks',
        'simulator', 'device_type', 'device_id', 'training_program', 'night', 'instrument',
        'simulated_instrument', 'pilot_in_command', 'second_in_command', 'dual', 'instructor',
        'solo', 'cross_country', 'hold', 'intercepting_tracking', 'landings_day', 'landings_night', 'night_full_stop_count')
    snapshot = {**{name: str(getattr(flight, name)) for name in fields},
        'aircraft': str(flight.aircraft_type), 'registration': str(flight.registration),
        'approaches': [list(row) for row in flight.approach_set.order_by('pk').values_list('approach_type', 'number')]}
    details = list(flight.approach_set.order_by('pk').values('approach_type', 'number', 'airport', 'runway'))
    if any(row['airport'] or row['runway'] for row in details):
        snapshot['approach_identification'] = details
    return snapshot


def invitation_email(data, token, build_url, *, resent=False, flight=None):
    path = reverse('endorsement_sign_invitation', args=[token])
    public_base = getattr(settings, 'ENDORSEMENT_PUBLIC_BASE_URL', '').rstrip('/')
    url = public_base + path if public_base else build_url(path)
    from .catalog import display_label
    from .correction_requests import review_path
    correction_path = review_path(invitation_data=data, token=token)
    correction_url = public_base + correction_path if public_base else build_url(correction_path)
    from .email_presentation import action_email
    introduction = f"{data['pilot_name']} has requested your signature for {display_label(data['kind'])}."
    if data['kind'] in ('LES', 'GND'):
        from logbook.date_formats import display_date
        from .record_names import training_record_title
        lesson = 'ground training' if data['kind'] == 'GND' else training_record_title(flight.logbook_number if flight else None)
        introduction = f"{data['pilot_name']} has requested your signature for {lesson} on {display_date(data['completed_date'])}."
    html=action_email([introduction,
        'Review the details before signing. If anything needs correcting, request changes from the pilot.',
        'These private links expire in 24 hours. No account is required. Do not forward them.'],
        [('Sign Now',url),('Request Changes',correction_url)])
    from .record_names import record_title
    plain = (introduction + '\n\n'
        f'Review and sign on your own device: {url}\n\n'
        f'If any details are incorrect, request a correction from the pilot: {correction_url}\n\n'
        'This private link expires in 24 hours. Do not forward it. No account is required. '
        'Review all details and sign only if you performed the stated training/check and are authorized to certify it.')
    if data['kind'] in ('LES', 'GND'):
        plain = (introduction + '\n\n'
            'Review the details before signing. If anything needs correcting, request changes from the pilot.\n\n'
            'These private links expire in 24 hours. No account is required. Do not forward them.\n\n'
            f'Sign Now: {url}\nRequest Changes: {correction_url}')
    return dict(subject=record_title(data, 'Awaiting Signature (Resent)' if resent else 'Awaiting Signature',
                    flight_number=flight.logbook_number if flight else None),
                message=plain, from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[data['instructor_email']], fail_silently=False, html_message=html)


def schedule_invitation_email(invitation, data, token, build_url, *, resent=False, flight=None):
    from .models import EndorsementInvitationDelivery
    from .tasks import queue_invitation_delivery
    delivery = EndorsementInvitationDelivery.objects.create(invitation=invitation,
        token_digest=token_digest(token), resent=resent,
        expires_at=timezone.now() + timedelta(hours=24),
        encrypted_data=encrypt_payload({'email': invitation_email(data, token, build_url,
            resent=resent, flight=flight)}, invitation.user_id))
    transaction.on_commit(lambda: queue_invitation_delivery(delivery.pk))
    return delivery


@transaction.atomic
def resend_invitation(user, invitation, build_url):
    if invitation.account_signing:
        raise ValidationError('Use Sign Here, or Edit to choose Mobile Device.')
    get_user_model().objects.select_for_update().get(pk=user.pk)
    row = EndorsementInvitation.objects.select_for_update().get(pk=invitation.pk,user=user)
    if row.revoked_at or row.consumed_at:
        raise ValidationError('This invitation is no longer available.')
    now=timezone.now()
    if not invitation_limits_disabled() and now-(row.last_sent_at or row.created_at)<timedelta(seconds=60):
        raise ValidationError('Wait one minute before resending.')
    if not invitation_limits_disabled() and row.send_count>=5:
        raise ValidationError('Maximum five emails per invitation. Create a new request if needed.')
    review=invitation_form(row,details_only=True)
    if not review.is_valid():
        raise ValidationError('Endorsement details changed. Create a new invitation.')
    pending = row.email_deliveries.filter(sent_at__isnull=True, cancelled_at__isnull=True).first()
    if pending and pending.expires_at <= now:
        pending.cancelled_at = now
        pending.encrypted_data = ''
        pending.save(update_fields=['cancelled_at', 'encrypted_data'])
        pending = None
    if pending:
        from .tasks import queue_invitation_delivery
        transaction.on_commit(lambda: queue_invitation_delivery(pending.pk))
        return row  # Retry the same email without rotating its token or duplicating intent.
    data=decrypt_payload(row.encrypted_data,user.pk)['invitation']
    token=secrets.token_urlsafe(32)
    # Keep the previous token and expiry until the replacement email is accepted.
    schedule_invitation_email(row, data, token, build_url, resent=True, flight=review.selected_flight)
    return row


def require_account_signer(user, form, invitation=None):
    if getattr(user, 'is_impersonate', False):
        raise ValidationError('Signing is unavailable during support access.')
    if invitation is not None:
        from .participants import can_sign_on_device
        if not can_sign_on_device(user,invitation):
            raise ValidationError('Sign in to the linked instructor account with its verified email.')
        return
    if not user.is_authenticated or not user.profile.cfi_features_enabled or not form.cleaned_data.get('issuing_instructor') or form.cleaned_data.get('instructor_email', '').casefold() != user.email.casefold():
        raise ValidationError('Sign Here is available only for your own instructor endorsements with Instructor Features enabled.')
