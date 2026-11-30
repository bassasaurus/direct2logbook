"""Keep operation identities after their replay payloads have been pruned."""
from datetime import timedelta
from django.utils import timezone
from rest_framework.response import Response
from .models import MobileSyncReceipt

RECEIPT_RETENTION_DAYS = 90


def replay_receipt(receipt, fingerprint):
    if receipt.request_hash != fingerprint:
        return Response({'code': 'operation_reused', 'detail': 'Operation ID already used with different data.'}, status=409)
    if receipt.response is None:
        return Response({'code': 'sync_receipt_expired',
                         'detail': 'Saved sync response expired. Review your online records before saving another copy.'}, status=409)
    return Response(receipt.response)


def prune_receipts(*, dry_run=False, now=None, batch_size=500):
    cutoff = (now or timezone.now()) - timedelta(days=RECEIPT_RETENTION_DAYS)
    expired = MobileSyncReceipt.objects.filter(created_at__lt=cutoff, response__isnull=False)
    if dry_run:
        return expired.count()
    count = 0
    while True:
        ids = list(expired.order_by('pk').values_list('pk', flat=True)[:batch_size])
        if not ids:
            return count
        count += expired.filter(pk__in=ids).update(response=None)
