"""Account-scoped, bounded email challenges bound to the reviewed document."""
from datetime import timedelta
import secrets
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password, check_password
from django.core.exceptions import ValidationError
from .delivery import send_training_mail as send_mail
from django.db import transaction
from django.utils import timezone
from .models import InstructorEmailChallenge


def details_digest(form, *, consent_text=None):
    from .endorsements import digest, consent_for, CONSENT_VERSION
    return digest({'document': form.document(), 'body': form.cleaned_data['expected_body'],
                   'flight_index': form.selected_flight.pk if form.selected_flight else None,
                   'supersedes': form.cleaned_data.get('supersedes'),
                   'correction_reason': form.cleaned_data.get('correction_reason', ''),
                   'consent': consent_for(form) if consent_text is None else consent_text, 'consent_version': CONSENT_VERSION})


def send_challenge(user, form):
    now = timezone.now()
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        recent = InstructorEmailChallenge.objects.filter(user=user, created_at__gt=now-timedelta(hours=1))
        if recent.count() >= 5 or recent.filter(created_at__gt=now-timedelta(seconds=60)).exists():
            raise ValidationError('Wait before requesting another code (maximum five per hour).')
        code = f'{secrets.randbelow(1000000):06d}'
        row = InstructorEmailChallenge.objects.create(user=user,
            submission_id=form.cleaned_data['submission_id'], details_digest=details_digest(form),
            code_hash=make_password(code), expires_at=now+timedelta(minutes=10))
        document = form.document()
        # Do not include strokes, credentials, or codes in logs or API responses.
        sent = send_mail('Direct2Logbook instructor signing code',
            f"Your signing code is {code}. It expires in 10 minutes.\n\n"
            f"Pilot: {document['pilot_name']}\n{form.cleaned_data['expected_body']}\n\n"
            'Enter this code on your own device only if you are the named instructor and intend to sign these details. '
            'This verifies email access, not FAA qualifications. If you did not request this, ignore it.',
            settings.DEFAULT_FROM_EMAIL, [document['instructor_email']], fail_silently=False)
        if sent != 1:
            raise ValidationError('Code could not be emailed. Please try again.')
        return row


def check_challenge(user, form, *, consume=False):
    """Failed attempts commit before the caller raises; signing consumes atomically."""
    error = None
    audit = None
    with transaction.atomic():
        row = InstructorEmailChallenge.objects.select_for_update().filter(
            pk=form.cleaned_data.get('verification_id'), user=user,
            submission_id=form.cleaned_data['submission_id']).first()
        now = timezone.now()
        if row is None or row.consumed_at or row.expires_at <= now or row.attempts >= 5:
            error = 'Request a new instructor email code.'
        elif row.details_digest != details_digest(form):
            error = 'Details changed. Request a new instructor email code.'
        elif not check_password(form.cleaned_data.get('verification_code', ''), row.code_hash):
            row.attempts += 1
            row.save(update_fields=['attempts'])
            error = 'Incorrect email code. Try again or request a new code.'
        else:
            audit = {'method': 'email_code', 'challenge_id': str(row.pk),
                     'email': form.cleaned_data['instructor_email'],
                     'code_sent_at': row.created_at.isoformat(), 'verified_at': now.isoformat(),
                     'details_digest': row.details_digest}
            if consume:
                row.consumed_at = now
                row.save(update_fields=['consumed_at'])
    if error:
        raise ValidationError(error)
    return audit


def consume_challenge(user, form):
    return check_challenge(user, form, consume=True)
