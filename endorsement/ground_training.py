"""Ground-only records and totals; no Flight rows or pilot-time credit."""
from decimal import Decimal
from django.core.paginator import Paginator
from django.db.models import Sum
from django.utils import timezone
from .models import GroundTrainingRecord
from .participants import received,issued


def ground_context(request, owned, records):
    page = Paginator(received(request.user,owned.filter(kind='GND')).select_related('ground_training_record'), 50).get_page(request.GET.get('ground_page'))
    current = GroundTrainingRecord.objects.filter(endorsement__in=owned,
        endorsement__kind='GND', endorsement__invalidation__isnull=True,
        endorsement__replacement__isnull=True, endorsement__completed_date__lte=timezone.localdate())
    issued_page = Paginator(issued(request.user,owned.filter(kind='GND')).select_related('ground_training_record'),50).get_page(request.GET.get('issued_ground_page'))
    return {'ground_records':records(page), 'ground_page':page,
        'issued_ground_records':records(issued_page), 'issued_ground_page':issued_page,
        'ground_received':current.filter(endorsement__in=received(request.user,owned)).aggregate(total=Sum('duration'))['total'] or Decimal('0'),
        'ground_given':current.filter(endorsement__in=issued(request.user,owned)).aggregate(total=Sum('duration'))['total'] or Decimal('0')}
