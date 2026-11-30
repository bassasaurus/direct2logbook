from django.db import models


class BackgroundJobMonitor(models.Model):
    """One locked row serializes alert delivery and persists its cooldown."""
    name = models.CharField(max_length=40, primary_key=True)
    last_alerted_at = models.DateTimeField(null=True, blank=True)


class ServiceHeartbeat(models.Model):
    name = models.CharField(max_length=40, primary_key=True)
    seen_at = models.DateTimeField()


class TaskExecution(models.Model):
    """Execution metadata only: never store task arguments or exception messages."""
    task_id = models.CharField(max_length=255)
    attempt = models.PositiveIntegerField(default=0)
    task_name = models.CharField(max_length=255, db_index=True)
    state = models.CharField(max_length=20, choices=[('STARTED','Running'), ('SUCCESS','Succeeded'),
        ('FAILURE','Failed'), ('RETRY','Retrying'), ('REVOKED','Revoked')], db_index=True)
    started_at = models.DateTimeField(db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    failure_type = models.CharField(max_length=120, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['task_id','attempt'], name='unique_task_execution_attempt')]
        ordering = ['-started_at']
