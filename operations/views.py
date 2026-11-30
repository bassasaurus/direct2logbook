from datetime import timedelta
from django.db import DatabaseError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from .models import ServiceHeartbeat, CronJobRun


@never_cache
@require_GET
def background_health(request):
    """Public readiness only; job details stay in authenticated Admin."""
    healthy = False
    try:
        now = timezone.now()
        recent = ServiceHeartbeat.objects.filter(name='worker',
            seen_at__gt=now-timedelta(minutes=15), seen_at__lte=now+timedelta(seconds=5)).exists()
        healthy = recent and CronJobRun.objects.filter(job_id='check_background_jobs', job__enabled=True, state='SUCCESS',
            finished_at__gt=now-timedelta(minutes=15), finished_at__lte=now+timedelta(seconds=5)).exists()
    except DatabaseError:
        pass
    return JsonResponse({'status':'ok' if healthy else 'unhealthy'}, status=200 if healthy else 503)
