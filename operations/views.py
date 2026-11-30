from datetime import timedelta
from django.db import DatabaseError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from .models import ServiceHeartbeat


@never_cache
@require_GET
def background_health(request):
    """Public readiness only; job details stay in authenticated Admin."""
    healthy = False
    try:
        now = timezone.now()
        recent = ServiceHeartbeat.objects.filter(name__in=['scheduler','worker'],
            seen_at__gt=now-timedelta(seconds=120), seen_at__lte=now+timedelta(seconds=5))
        healthy = recent.count() == 2
    except DatabaseError:
        pass
    return JsonResponse({'status':'ok' if healthy else 'unhealthy'}, status=200 if healthy else 503)
