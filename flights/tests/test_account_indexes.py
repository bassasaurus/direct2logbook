from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.db import connection, connections, transaction, IntegrityError
from django.test import TransactionTestCase
from endorsement.test_async_custody import SigningFixtures
from flights.models import Flight, LogbookSequence
from flights.indexes import reserve_numbers


class FlightNumberTests(SigningFixtures):
    def clone(self, **overrides):
        original = Flight.objects.get(pk=self.flight.pk)
        original.pk = None
        for key, value in overrides.items():
            setattr(original, key, value)
        return original

    def test_bulk_and_manual_numbers_are_stable_and_not_reused(self):
        self.assertEqual(self.flight.logbook_number, 1)
        rows = Flight.objects.bulk_create([self.clone(), self.clone()])
        self.assertEqual([row.logbook_number for row in rows], [2, 3])
        rows[-1].delete()
        next_flight = self.clone(date=self.day - timedelta(days=10))
        next_flight.save()
        self.assertEqual(next_flight.logbook_number, 4)
        self.flight.refresh_from_db()
        self.assertEqual(self.flight.logbook_number, 1)

    def test_failed_transaction_does_not_consume_a_number(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            self.clone().save()
            raise RuntimeError('rollback')
        row = self.clone()
        row.save()
        self.assertEqual(row.logbook_number, 2)

    def test_number_and_owner_cannot_be_reassigned(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Flight.objects.filter(pk=self.flight.pk).update(logbook_number=99)
        self.flight.refresh_from_db()
        self.assertEqual(self.flight.logbook_number, 1)

    def test_account_sequences_are_independent(self):
        user = get_user_model().objects.create_user('other-index-owner')
        self.assertEqual(list(reserve_numbers(user.pk, 2)), [1, 2])
        self.assertEqual(list(reserve_numbers(self.user.pk)), [2])


class ConcurrentNumberTests(TransactionTestCase):
    def test_concurrent_allocations_do_not_duplicate_numbers(self):
        user = get_user_model().objects.create_user('concurrent-index-owner')
        def allocate(_):
            try:
                return list(reserve_numbers(user.pk, 3))
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=4) as executor:
            batches = list(executor.map(allocate, range(8)))
        self.assertEqual(sorted(number for batch in batches for number in batch), list(range(1, 25)))
        self.assertEqual(LogbookSequence.objects.get(user=user).last_flight_number, 24)
