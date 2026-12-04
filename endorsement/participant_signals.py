"""Account verification schedules reconciliation on the existing Celery worker."""
from django.db import transaction
from django.dispatch import receiver
from allauth.account.signals import email_confirmed


@receiver(email_confirmed,dispatch_uid='training.participant_email_confirmed')
def training_email_confirmed(sender,email_address,**kwargs):
    if not email_address.verified:
        return
    from django.utils import timezone
    from .models import TrainingParticipantReconciliation
    with transaction.atomic():
        TrainingParticipantReconciliation.objects.update_or_create(user_id=email_address.user_id,
            defaults={'requested_at':timezone.now(),'completed_at':None})
        from .tasks import queue_training_reconciliation
        transaction.on_commit(lambda:queue_training_reconciliation(email_address.user_id))
