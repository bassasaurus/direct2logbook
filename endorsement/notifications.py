"""Notify the student without adding signature copies for account-held lessons."""
from django.db import transaction
from .models import TrainingNotification


def queue_notice(*,invitation=None,endorsement=None):
    from api.push_notifications import queue_push
    queue_push(invitation=invitation, endorsement=endorsement)
    if invitation is not None:
        if not invitation.issuing_instructor: return
        row,_=TrainingNotification.objects.get_or_create(invitation=invitation,event='initiated')
    else:
        # Formal endorsements already send the student a signed PDF. Non-user
        # students receive a lesson PDF through EndorsementDelivery instead.
        if endorsement.kind not in ('LES','GND') or not endorsement.student_user_id: return
        row,_=TrainingNotification.objects.get_or_create(endorsement=endorsement,event='signed')
    from .tasks import queue_training_notice
    transaction.on_commit(lambda:queue_training_notice(row.pk))
