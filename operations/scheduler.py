"""One database-backed Beat process; health reflects actual scheduler ticks."""
import logging
import time
from django.utils import timezone
from django_celery_beat.schedulers import DatabaseScheduler, ModelEntry
from .models import ServiceHeartbeat

logger = logging.getLogger(__name__)


class MonitoredModelEntry(ModelEntry):
    def save(self):
        # Scheduler bookkeeping is not an Admin edit. Keep date_changed as the
        # stable activation/edit baseline used by missed-run detection.
        obj = type(self.model)._default_manager.get(pk=self.model.pk)
        for field in self.save_fields:
            setattr(obj, field, getattr(self.model, field))
        obj.save(update_fields=['last_run_at', 'total_run_count'])


class MonitoredDatabaseScheduler(DatabaseScheduler):
    Entry = MonitoredModelEntry

    def setup_schedule(self):
        # Application schedules are seeded explicitly, then owned by Admin.
        # Reapplying beat_schedule here would overwrite Admin edits on restart.
        self.install_default_entries(self.schedule)

    def tick(self, *args, **kwargs):
        interval = super().tick(*args, **kwargs)
        now = time.monotonic()
        if now - getattr(self, '_last_health_tick', float('-inf')) >= 15:
            try:
                ServiceHeartbeat.objects.update_or_create(name='scheduler', defaults={'seen_at':timezone.now()})
                self._last_health_tick = now
            except Exception:
                logger.warning('Scheduler heartbeat could not be recorded.')
        return min(interval, 15)
