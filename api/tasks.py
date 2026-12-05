"""Expose push delivery to Celery autodiscovery without depending on URL imports."""
from .push_notifications import deliver_training_push  # noqa: F401
