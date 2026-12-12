"""Real PostgreSQL connections: signing must serialize against parent/child writes."""
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Event
from time import monotonic, sleep

from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection, transaction, IntegrityError
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from flights.models import Flight, Approach
from .models import Endorsement, EndorsementInvitation
from .endorsements import sign_endorsement
from .invitations import invitation_form
from . import test_endorsements as fixtures, test_signing_security as security


@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   SIGNATURE_ENCRYPTION_KEYS=[security.KEY], SIGNATURE_ENCRYPTION_KEY_FILE='')
class SigningMutationRaceTests(TransactionTestCase):
    setUp = fixtures.EndorsementTests.setUp
    payload = fixtures.EndorsementTests.payload
    invite = security.SigningSecurityTests.invite

    def prepare(self):
        row, _, _ = self.invite(kind='LES', detail_1='TEST ONLY training', issuer_role='flight_instructor')
        self.flight.refresh_from_db()
        data = {'strokes': [[[.1,.2],[.7,.5]]], 'stroke_aspect_ratio':3,
                'signed_at':timezone.now().isoformat(), 'consent':True}
        form = invitation_form(row, data)
        self.assertTrue(form.is_valid(), form.errors)
        return row.pk, data

    def assert_blocked(self, pid):
        deadline = monotonic()+8
        while monotonic()<deadline:
            with connection.cursor() as cursor:
                cursor.execute('SELECT cardinality(pg_blocking_pids(%s))', [pid])
                if cursor.fetchone()[0]:
                    return
            sleep(.01)
        self.fail('Expected a genuine PostgreSQL lock wait, not a sequential test.')

    def threaded(self, fn):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET statement_timeout='15s'")
            return fn()
        finally:
            connection.close()

    def signed_first(self, child=False, delete=False, service=False):
        if child:
            approach=Approach.objects.create(flight_object=self.flight,approach_type='ILS',number=1)
        pk,data=self.prepare();held,release=Event(),Event();writer_pid=Queue()

        def sign():
            with transaction.atomic():
                user=get_user_model().objects.select_for_update().get(pk=self.user.pk)
                Flight.objects.select_for_update().get(pk=self.flight.pk)
                held.set()
                if not release.wait(12): raise RuntimeError('Race test release timed out')
                row=EndorsementInvitation.objects.get(pk=pk)
                form=invitation_form(row,data)
                assert form.is_valid(),form.errors
                return sign_endorsement(user,form.flight,form,invitation=row).pk

        def mutate():
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_backend_pid()');writer_pid.put(cursor.fetchone()[0])
            try:
                with transaction.atomic():
                    if service:
                        from flights.saving import update_flight
                        update_flight(user=self.user, flight_id=self.flight.pk, values={'duration': '2.0'})
                    elif delete: Flight.objects.filter(pk=self.flight.pk).delete()
                    elif child: Approach.objects.filter(pk=approach.pk).update(number=2)
                    else: Flight.objects.filter(pk=self.flight.pk).update(duration='2.0')
            except ValidationError:
                return 'flight_signed_lesson_locked'
            except IntegrityError as error:
                return error.__cause__.diag.constraint_name
            return 'deleted' if delete else 'write unexpectedly succeeded'

        with ThreadPoolExecutor(max_workers=2) as workers:
            signing=workers.submit(self.threaded,sign)
            try:
                self.assertTrue(held.wait(8))
                mutation=workers.submit(self.threaded,mutate)
                self.assert_blocked(writer_pid.get(timeout=8))
            finally: release.set()
            signed_pk=signing.result(timeout=20)
            self.assertEqual(mutation.result(timeout=20),'deleted' if delete else 'flight_signed_lesson_locked')
        item=Endorsement.objects.get(pk=signed_pk)
        self.assertEqual(str(item.signed_data['signing_audit']['training_record']['duration']),'1.5')
        self.assertEqual(Endorsement.objects.count(),1)
        if delete:
            self.assertFalse(Flight.objects.filter(pk=self.flight.pk).exists())
            self.assertIsNone(item.flight_id)
            self.assertEqual(item.flight_number,self.flight.logbook_number)
            self.assertEqual(item.invalidation.source, 'flight_change')
        else:
            self.flight.refresh_from_db();self.assertEqual(str(self.flight.duration),'1.5')
        if child:
            approach.refresh_from_db();self.assertEqual(approach.number,1)

    def test_signing_wins_and_concurrent_flight_edit_is_refused(self):
        self.signed_first()

    def test_signing_wins_and_concurrent_approach_edit_is_refused(self):
        self.signed_first(child=True)

    def test_signing_wins_and_allowed_deletion_retains_signed_snapshot_and_index(self):
        self.signed_first(delete=True)

    def test_shared_writer_waits_for_signature_and_rechecks_lesson_lock(self):
        self.signed_first(service=True)

    def mutation_first(self, delete=False):
        pk,data=self.prepare();held,release=Event(),Event();signer_pid=Queue()

        def mutate():
            with transaction.atomic():
                # Match application writers: account first, then flight. A
                # parent-first lock would invert signing's order and deadlock.
                get_user_model().objects.select_for_update().get(pk=self.user.pk)
                row=Flight.objects.select_for_update().get(pk=self.flight.pk)
                held.set()
                if not release.wait(12): raise RuntimeError('Race test release timed out')
                if delete: row.delete()
                else: Flight.objects.filter(pk=row.pk).update(duration='2.0')

        def sign():
            row=EndorsementInvitation.objects.get(pk=pk);form=invitation_form(row,data)
            assert form.is_valid(),form.errors
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_backend_pid()');signer_pid.put(cursor.fetchone()[0])
            try:
                sign_endorsement(get_user_model().objects.get(pk=self.user.pk),form.flight,form,invitation=row)
            except ValidationError:
                return 'review required'
            return 'signature unexpectedly accepted'

        with ThreadPoolExecutor(max_workers=2) as workers:
            mutation=workers.submit(self.threaded,mutate)
            try:
                self.assertTrue(held.wait(8))
                signing=workers.submit(self.threaded,sign)
                self.assert_blocked(signer_pid.get(timeout=8))
            finally: release.set()
            mutation.result(timeout=20)
            self.assertEqual(signing.result(timeout=20),'review required')
        self.assertFalse(Endorsement.objects.exists())
        if not delete:
            self.flight.refresh_from_db();self.assertEqual(str(self.flight.duration),'2.0')
            self.assertIsNone(EndorsementInvitation.objects.get(pk=pk).consumed_at)

    def test_committed_edit_wins_and_stale_signature_requires_review(self):
        self.mutation_first()

    def test_committed_deletion_wins_and_stale_signature_requires_review(self):
        self.mutation_first(delete=True)
