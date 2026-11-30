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


class CronJob(models.Model):
    """Monitoring configuration only; actual timing is owned by crontab."""
    name = models.CharField(max_length=80, primary_key=True)
    enabled = models.BooleanField(default=True)
    monitored_since = models.DateTimeField()
    incident_reason = models.CharField(max_length=120, blank=True)
    incident_since = models.DateTimeField(null=True, blank=True)
    last_alerted_at = models.DateTimeField(null=True, blank=True)
    last_recovered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Scheduled Job'
        verbose_name_plural = 'Scheduled Jobs'

    def __str__(self):
        from .maintenance import JOB_BY_NAME
        job = JOB_BY_NAME.get(self.name)
        return job.title if job and job.title else self.name.replace('_', ' ').title()


class CronJobRun(models.Model):
    job = models.ForeignKey(CronJob, on_delete=models.CASCADE, related_name='runs')
    state = models.CharField(max_length=20, choices=[('RUNNING', 'Running'),
        ('SUCCESS', 'Succeeded'), ('NOT_DUE', 'Not Due'), ('FAILED', 'Failed'), ('INTERRUPTED', 'Interrupted'), ('SKIPPED', 'Already Running')], db_index=True)
    started_at = models.DateTimeField(db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    failure_type = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ['-started_at', '-pk']
        indexes = [models.Index(fields=['job', '-started_at'], name='cron_job_latest_run')]
        verbose_name = 'Scheduled Job Run'
        verbose_name_plural = 'Scheduled Job Runs'
