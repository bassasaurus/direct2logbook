"""Signed lessons lock logged experience, while deletion retains the signed snapshot."""
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from .models import Flight

LOCK_MESSAGE = 'This flight has a signed lesson and cannot be edited. Delete remains available.'


@receiver(pre_delete, sender=Flight)
def invalidate_deleted_flight(sender, instance, using, **kwargs):
    # Collector sends pre_delete before deleting child approaches/holding rows.
    # Take the parent's signing lock before touching invitations or endorsements.
    # Otherwise Collector's SET_NULL updates can lock an invitation while a
    # signer holds the flight, leaving each transaction waiting on the other.
    Flight.objects.using(using).select_for_update().filter(pk=instance.pk).exists()
    from endorsement.models import EndorsementInvalidation
    for item in instance.endorsements.using(using).filter(kind='LES', invalidation__isnull=True, replacement__isnull=True):
        EndorsementInvalidation.objects.using(using).get_or_create(endorsement=item, defaults={
            'actor_id': instance.user_id, 'source': 'flight_change',
            'reason': 'Linked flight record deleted. The signed lesson snapshot is preserved.',
        })
