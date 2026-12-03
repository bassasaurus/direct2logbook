"""Final shared guard for both automatic account-cleanup commands."""
from .models import AccountActivity, AccountDeletionPolicy


def deletion_blocker(user_id, *, using='default'):
    """Call inside atomic(), after locking User, immediately before delete().

    Admin holds use the same User -> Activity order. Lock the policy last so a
    saved pause cannot be missed by later deletions in a running cleanup batch.
    Missing control rows fail closed; notice processing does not use this guard.
    """
    state = AccountActivity.objects.using(using).select_for_update().filter(user_id=user_id).first()
    if state is None:
        return 'untracked'
    if state.hold_deletion:
        return 'held'
    policy = AccountDeletionPolicy.objects.using(using).select_for_update().filter(pk=1).first()
    if policy is None or policy.pause_automatic_deletions:
        return 'paused'
    return None
