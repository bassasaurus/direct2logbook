"""Server-owned lesson signing state shared by web and mobile."""
from django.db.models import Exists, OuterRef
from django.utils import timezone


def pending_lesson_invitations(user_id, flight_id):
    from endorsement.models import EndorsementInvitation
    return EndorsementInvitation.objects.filter(user_id=user_id, flight_id=flight_id,
        consumed_at__isnull=True, revoked_at__isnull=True, expires_at__gt=timezone.now())


def with_lesson_state(queryset):
    from endorsement.models import Endorsement
    return queryset.annotate(
        has_signed_lesson=Exists(Endorsement.objects.filter(flight_id=OuterRef('pk'),
            kind='LES', invalidation__isnull=True, replacement__isnull=True)),
        lesson_signature_pending=Exists(pending_lesson_invitations(OuterRef('user_id'), OuterRef('pk'))))


def dual_lesson_values(values):
    """Selecting lesson entry follows the same exclusivity as Dual Received."""
    return {**values, 'dual': True, 'second_in_command': False, 'solo': False, 'instructor': False}


def apply_lesson_dual(flight):
    """Change an unsigned flight before capturing the instructor's review snapshot."""
    if flight is None or flight.dual or flight.has_signed_lesson:
        return
    fields = ('dual', 'second_in_command', 'solo', 'instructor')
    previous = {name: getattr(flight, name) for name in fields}
    values = dual_lesson_values(previous)
    for name in fields:
        setattr(flight, name, values[name])
    flight.full_clean()
    flight.save(update_fields=list(fields))
