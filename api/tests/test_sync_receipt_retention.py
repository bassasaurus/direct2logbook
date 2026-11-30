from datetime import timedelta
from io import StringIO
import uuid
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from api.models import MobileSyncReceipt
from api.sync_receipts import prune_receipts


class SyncReceiptRetentionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('receipt-retention')
        self.now = timezone.now()

    def receipt(self, age):
        row = MobileSyncReceipt.objects.create(user=self.user, operation_id=uuid.uuid4(),
            request_hash='a' * 64, response={'flight': {'id': 123, 'remarks': 'old response'}})
        MobileSyncReceipt.objects.filter(pk=row.pk).update(created_at=self.now - timedelta(days=age))
        return row

    def test_only_older_payloads_are_cleared_and_duplicate_identity_is_retained(self):
        old = self.receipt(91)
        boundary = self.receipt(90)
        recent = self.receipt(1)
        self.assertEqual(prune_receipts(now=self.now, batch_size=1), 1)
        old.refresh_from_db(); boundary.refresh_from_db(); recent.refresh_from_db()
        self.assertIsNone(old.response)
        self.assertEqual(old.request_hash, 'a' * 64)
        self.assertTrue(old.operation_id)
        self.assertEqual(MobileSyncReceipt.objects.count(), 3)
        self.assertIsNotNone(boundary.response)
        self.assertIsNotNone(recent.response)
        self.assertEqual(prune_receipts(now=self.now), 0)

    def test_dry_run_does_not_change_payloads(self):
        old = self.receipt(91)
        output = StringIO()
        call_command('cleanup_sync_receipts', dry_run=True, stdout=output)
        self.assertIn('Would clear 1', output.getvalue())
        old.refresh_from_db()
        self.assertIsNotNone(old.response)

    def test_command_processes_multiple_batches_and_account_deletion_removes_tombstones(self):
        for _ in range(3):
            self.receipt(91)
        self.assertEqual(prune_receipts(now=self.now, batch_size=2), 3)
        self.assertEqual(MobileSyncReceipt.objects.filter(response__isnull=True).count(), 3)
        self.user.delete()
        self.assertFalse(MobileSyncReceipt.objects.exists())
