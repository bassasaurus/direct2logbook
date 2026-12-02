"""Ground-only records and totals; no Flight rows or pilot-time credit."""
from decimal import Decimal
from django.core.paginator import Paginator
from django.db.models import Sum
from django.utils import timezone
from .models import GroundTrainingRecord


def ground_context(request, owned, records):
    page = Paginator(owned.filter(kind='GND').select_related('ground_training_record'), 50).get_page(request.GET.get('ground_page'))
    current = GroundTrainingRecord.objects.filter(endorsement__user=request.user,
        endorsement__kind='GND', endorsement__invalidation__isnull=True,
        endorsement__replacement__isnull=True, endorsement__completed_date__lte=timezone.localdate())
    return {'ground_records':records(page), 'ground_page':page,
        'ground_received':current.filter(endorsement__issuing_instructor=False).aggregate(total=Sum('duration'))['total'] or Decimal('0'),
        'ground_given':current.filter(endorsement__issuing_instructor=True).aggregate(total=Sum('duration'))['total'] or Decimal('0')}
