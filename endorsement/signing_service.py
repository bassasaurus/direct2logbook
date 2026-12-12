"""Authorized, transactional signing, immutable storage, reminders, and delivery."""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from endorsement.encryption import encrypt_payload
from .forms import capture_request_digest
from .documents import CONSENT_VERSION, consent_for, digest, signing_payload


def sign_endorsement(user, flight, form, *, invitation=None, signing_actor=None):
    if getattr(user, 'is_impersonate', False) or getattr(signing_actor, 'is_impersonate', False):
        raise ValidationError('Signing is unavailable during support access.')
    from .models import Endorsement
    from .verification import check_challenge
    if (flight is not None and flight.user_id != user.pk) or (form.user is not None and form.user.pk != user.pk):
        raise ValidationError('Flight does not belong to this account.')
    if not Endorsement.objects.filter(user=user, submission_id=form.cleaned_data['submission_id']).exists():
        if invitation is None or invitation.user_id != user.pk:
            raise ValidationError('Send an email invitation for the instructor to sign on their own device.')
        try:
            if form.cleaned_data.get('verification_id'):
                check_challenge(user, form)
        except ValidationError:
            # A concurrent identical submission may have committed and consumed
            # its code since the first lookup. Return that receipt, not an error.
            previous = Endorsement.objects.filter(user=user, submission_id=form.cleaned_data['submission_id']).first()
            if previous and previous.request_fingerprint == capture_request_digest(form.data, form.request_flight_index):
                return previous
            raise
    return _sign_endorsement(user, flight, form, invitation=invitation, signing_actor=signing_actor)


@transaction.atomic
def _sign_endorsement(user, flight, form, *, invitation=None, signing_actor=None):
    from endorsement.models import Endorsement, EndorsementDelivery
    if (flight is not None and flight.user_id != user.pk) or (form.user is not None and form.user.pk != user.pk):
        raise ValidationError('Flight does not belong to this account.')
    # Serialize concurrent retries and reminder updates for this account.
    get_user_model().objects.select_for_update().get(pk=user.pk)
    flight = form.selected_flight
    if flight is not None:
        from flights.models import Flight
        try:
            flight = Flight.objects.select_for_update(of=('self',)).select_related('aircraft_type', 'registration').get(pk=flight.pk, user=user)
        except Flight.DoesNotExist:
            raise ValidationError('Linked training is no longer available. Ask the pilot for a new invitation.') from None
    if flight is not None and flight.user_id != user.pk:
        raise ValidationError('Flight does not belong to this account.')
    index = flight.pk if flight else None
    payload = signing_payload(form, flight)
    fingerprint = digest(payload)
    request_fingerprint = capture_request_digest(form.data, form.request_flight_index)
    previous = Endorsement.objects.filter(user=user, submission_id=form.cleaned_data['submission_id']).first()
    if previous:
        if previous.request_fingerprint != request_fingerprint:
            raise ValidationError('This signing request was already used for different details. Review and sign again.')
        return previous
    from .models import EndorsementInvitation
    invitation = EndorsementInvitation.objects.select_for_update().get(pk=invitation.pk, user=user)
    if invitation.revoked_at or invitation.consumed_at or invitation.expires_at <= timezone.now() or invitation.submission_id != form.cleaned_data['submission_id']:
        raise ValidationError('This signing invitation is no longer available.')
    from .invitations import invitation_form, flight_snapshot
    review = invitation_form(invitation, details_only=True)
    if not review.is_valid():
        raise ValidationError('Linked training changed. Ask the pilot for a new invitation.')
    from .verification import details_digest
    if details_digest(review) != details_digest(form):
        raise ValidationError('Signing details differ from the invitation.')
    account_signed=invitation.account_signing or signing_actor is not None
    if account_signed:
        from .invitations import require_account_signer
        if signing_actor is None: raise ValidationError('Sign in to the instructor account.')
        require_account_signer(signing_actor,form,invitation)
    from .verification import consume_challenge
    payload['signing_audit'] = consume_challenge(user, form) if form.cleaned_data.get('verification_id') else {
        'method':'authenticated_instructor_account' if account_signed else 'email_invitation_link',
        'email':form.cleaned_data['instructor_email'],
        'verified_at':timezone.now().isoformat(),
        'invitation_expires_at':invitation.expires_at.isoformat(),
        'details_digest':details_digest(form),
    }
    if account_signed:
        payload['signing_audit']['account_user_id'] = signing_actor.pk
    received_at = timezone.now()
    client_signed_at = payload['signed_at']
    payload['signing_audit'].update(training_record=flight_snapshot(flight), invitation_id=invitation.pk, invitation_sent_at=None if invitation.account_signing else (invitation.last_sent_at or invitation.created_at).isoformat(), consent_text=consent_for(form), consent_version=CONSENT_VERSION,
        consent_accepted=True, client_signed_at=client_signed_at,
        signing_timezone=form.cleaned_data.get('signing_timezone') or 'UTC',
        server_received_at=received_at.isoformat(),
        supersedes_id=form.cleaned_data.get('supersedes'),
        correction_reason=form.cleaned_data.get('correction_reason', ''))
    fingerprint = digest(payload)
    original = getattr(form, 'original', None)
    if original:
        # The account lock serializes corrections as well as lost-response retries.
        original = Endorsement.objects.select_for_update().get(pk=original.pk, user=user)
        if Endorsement.objects.filter(supersedes=original).exists():
            raise ValidationError('This endorsement already has a correction.')
        from .custody import invalidate_signed_record
        invalidate_signed_record(user, original, form.cleaned_data['correction_reason'] or 'Replaced by a newly signed lesson version.')
    from .participants import participants_for
    endorsement = Endorsement.objects.create(user=user, **participants_for(user,form.cleaned_data), flight=flight, flight_index=index, supersedes=original,
        issuing_instructor=bool(form.cleaned_data.get('issuing_instructor')),
        submission_id=form.cleaned_data['submission_id'], kind=payload['document']['kind'], completed_date=form.cleaned_data['completed_date'],
        encrypted_data=encrypt_payload({'endorsement': payload}, user.pk), fingerprint=fingerprint, request_fingerprint=request_fingerprint)
    if endorsement.kind == 'GND':
        from .models import GroundTrainingRecord
        GroundTrainingRecord.objects.create(endorsement=endorsement, duration=form.cleaned_data['detail_2'])
    from .models import EndorsementLifecycle
    from datetime import date
    expiry=payload['document'].get('authorization_expires')
    from .expiry import expiration_instant, signing_zone
    zone = signing_zone(payload)
    EndorsementLifecycle.objects.create(endorsement=endorsement, expires_on=date.fromisoformat(expiry) if expiry else None,
        signing_timezone=zone, expires_at=expiration_instant(expiry, zone))
    invitation.consumed_at = timezone.now()
    invitation.endorsement = endorsement
    invitation.save(update_fields=['consumed_at', 'endorsement'])
    recipients=('pilot','instructor') if endorsement.kind not in ('LES','GND') else ('pilot',) if endorsement.issuing_instructor and not endorsement.student_user_id else ()
    if recipients:
        for recipient in recipients:
            EndorsementDelivery.objects.create(endorsement=endorsement, recipient=recipient,requested_copy=endorsement.kind in ('LES','GND'))
    if original:
        reset_corrected_reminder(user, original)
    update_reminder(user, endorsement)
    from endorsement.tasks import queue_endorsement_delivery
    if recipients:
        transaction.on_commit(lambda: queue_endorsement_delivery(endorsement.pk))
    from .notifications import queue_notice
    queue_notice(endorsement=endorsement)
    return endorsement


def update_reminder(user, endorsement):
    if endorsement.issuing_instructor:
        return
    if endorsement.kind not in ('BFR','IPC','A64','A68','A70'):
        return
    from profile.models import Reminder
    from home.regulatory_preferences import clear_for_edit
    if endorsement.kind in ('BFR','A64','A68','A70'):
        reminder = Reminder.objects.filter(user=user, kind=Reminder.Kind.FLIGHT_REVIEW).first()
        if reminder and reminder.last_qualifying_date and reminder.last_qualifying_date > endorsement.completed_date:
            return
        reminder = reminder or Reminder(user=user, kind=Reminder.Kind.FLIGHT_REVIEW, title='BFR')
        reminder.last_qualifying_date = endorsement.completed_date
        reminder.completion_type = Reminder.CompletionType.WINGS if endorsement.kind=='A70' else Reminder.CompletionType.FLIGHT_REVIEW
    else:
        category = endorsement.signed_data['document']['category']
        reminder = Reminder.objects.filter(user=user, kind=Reminder.Kind.IPC, ipc_category=category).order_by('-ipc_completed_date', '-pk').first()
        if reminder and reminder.ipc_completed_date and reminder.ipc_completed_date > endorsement.completed_date:
            return
        reminder = reminder or Reminder(user=user, kind=Reminder.Kind.IPC, title='IPC', ipc_category=category)
        reminder.ipc_completed_date = endorsement.completed_date
    reminder.dismissed_key = ''
    reminder.save()
    clear_for_edit(reminder)


def reset_corrected_reminder(user, original):
    if original.issuing_instructor:
        return
    if original.kind not in ('BFR','IPC','A64','A68','A70'):
        return
    """Remove currency credit from a superseded completion, preserving newer entries."""
    from profile.models import Reminder
    from home.regulatory_preferences import clear_for_edit
    if original.kind in ('BFR','A64','A68','A70'):
        reminder = Reminder.objects.filter(user=user, kind=Reminder.Kind.FLIGHT_REVIEW,
            last_qualifying_date=original.completed_date).first()
        field = 'last_qualifying_date'
        category = None
    else:
        category = original.signed_data['document']['category']
        reminder = Reminder.objects.filter(user=user, kind=Reminder.Kind.IPC, ipc_category=category,
            ipc_completed_date=original.completed_date).first()
        field = 'ipc_completed_date'
    if reminder is None:
        return
    candidates = type(original).objects.filter(user=user, kind__in=['BFR','A64','A68','A70'] if category is None else ['IPC'], replacement__isnull=True, invalidation__isnull=True).order_by('-completed_date', '-pk')
    latest = next((item.completed_date for item in candidates if category is None or item.signed_data['document']['category'] == category), None)
    if latest is None:
        # A completion reminder cannot contain an empty qualifying date.
        reminder.delete()
        return
    setattr(reminder, field, latest)
    reminder.due_date = None
    reminder.dismissed_key = ''
    reminder.save()
    clear_for_edit(reminder)
