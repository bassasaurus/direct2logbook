"""Shared dispatch policy for durable training delivery records."""
import logging
from django.core.mail import get_connection, send_mail

logger = logging.getLogger(__name__)


def queue_training_task(task, *, args=()):
    """Publish once with bounded broker waits; persisted rows provide recovery.

    Producers schedule this after their database transaction commits. A broker
    failure must never turn a committed signature into a failed submission.
    """
    try:
        with task.app.connection_for_write(connect_timeout=2) as connection:
            task.apply_async(args=list(args), connection=connection, retry=False, timeout=2)
    except Exception:
        # Never log recipient addresses, private links, or encrypted payloads.
        logger.warning('Training delivery queue unavailable for task %s; pending work retained.', task.name)


# Avoid an unbounded SMTP wait while a delivery row is locked. This matches
# the default backend credentials without copying or logging any credentials.
EMAIL_TIMEOUT_SECONDS = 15


def send_training_email(message):
    if message.connection is None:
        message.connection = get_connection(timeout=EMAIL_TIMEOUT_SECONDS)
    return message.send()


def send_training_mail(*args, **kwargs):
    """Bound the invitation/verification send_mail interface as well."""
    if kwargs.get('connection') is None:
        kwargs['connection'] = get_connection(timeout=EMAIL_TIMEOUT_SECONDS,
            fail_silently=kwargs.get('fail_silently', False))
    return send_mail(*args, **kwargs)
