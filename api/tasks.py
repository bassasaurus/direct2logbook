"""Expose push delivery to Celery autodiscovery without depending on URL imports."""
from .push_notifications import deliver_training_push  # noqa: F401
from .update_push import deliver_update_push  # noqa: F401

from celery import shared_task


@shared_task(ignore_result=True)
def send_android_beta_email(delivery_id):
    from .beta_emails import deliver_email
    deliver_email(delivery_id)
