from flights.tests.factories import with_part_91_default
import uuid
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import override_settings
from rest_framework.test import APITestCase
from api.revisions import aircraft_revision
from api.models import MobileSyncReceipt
from flights.models import Aircraft, Flight, Imported, TailNumber


@override_settings(SECURE_SSL_REDIRECT=False)
class AircraftSyncTests(APITestCase):
    def setUp(self):
        self.user = with_part_91_default(get_user_model().objects.create_user(username='aircraft-sync'))
        self.other = with_part_91_default(get_user_model().objects.create_user(username='other-aircraft-sync'))
        self.client.force_authenticate(self.user)
        self.payload = {'aircraft_type': 'C172', 'aircraft_category': 'A', 'aircraft_class': 'SEL', 'piston': True, 'small': True}

    def send(self, **values):
        return self.client.post('/api/mobile/aircraft-sync/', values, format='json')

    def create(self):
        values = {'operation_id': str(uuid.uuid4()), 'action': 'create', 'data': self.payload}
        response = self.send(**values)
        self.assertEqual(response.status_code, 200, response.data)
        return values, response.data['record']

    def test_create_retry_does_not_duplicate_aircraft(self):
        values, record = self.create()
        replay = self.send(**values)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data['record'], record)
        self.assertEqual(Aircraft.objects.count(), 1)
        self.assertEqual(MobileSyncReceipt.objects.count(), 1)

    def test_update_and_delete_replay_without_repeating_writes(self):
        _, record = self.create()
        values = {'operation_id': str(uuid.uuid4()), 'action': 'update', 'record_id': record['id'],
                  'base_revision': record['revision'], 'data': {**self.payload, 'high_performance': True}}
        updated = self.send(**values)
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertTrue(updated.data['record']['high_performance'])
        self.assertEqual(self.send(**values).data, updated.data)
        deleted = {'operation_id': str(uuid.uuid4()), 'action': 'delete', 'record_id': record['id'],
                   'base_revision': updated.data['record']['revision']}
        response = self.send(**deleted)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.send(**deleted).data, response.data)
        self.assertFalse(Aircraft.objects.exists())

    def test_stale_update_and_foreign_delete_are_rejected(self):
        _, record = self.create()
        Aircraft.objects.filter(pk=record['id']).update(tailwheel=True)
        response = self.send(operation_id=str(uuid.uuid4()), action='update', record_id=record['id'],
                             base_revision=record['revision'], data=self.payload)
        self.assertEqual(response.status_code, 409)
        self.client.force_authenticate(self.other)
        response = self.send(operation_id=str(uuid.uuid4()), action='delete', record_id=record['id'], base_revision=record['revision'])
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Aircraft.objects.filter(pk=record['id']).exists())

    def test_used_aircraft_cannot_cascade_delete_its_tailnumbers_or_flights(self):
        _, record = self.create()
        aircraft = Aircraft.objects.get(pk=record['id'])
        tail = TailNumber.objects.create(user=self.user, aircraft=aircraft, registration='N1234')
        flight = Flight.objects.create(user=self.user, aircraft_type=aircraft, registration=tail,
                                      date='2026-11-04', route='KIAH-KLAS', duration='1.0')
        response = self.send(operation_id=str(uuid.uuid4()), action='delete', record_id=record['id'], base_revision=record['revision'])
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Flight.objects.filter(pk=flight.pk).exists())
        self.assertTrue(TailNumber.objects.filter(pk=tail.pk).exists())

    def test_imported_totals_also_prevent_deletion(self):
        _, record = self.create()
        Imported.objects.create(user=self.user, aircraft_type_id=record['id'])
        response = self.send(operation_id=str(uuid.uuid4()), action='delete', record_id=record['id'], base_revision=record['revision'])
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Aircraft.objects.filter(pk=record['id']).exists())

    def test_deletion_eligibility_checks_all_server_relationships(self):
        _, record = self.create()
        aircraft = Aircraft.objects.get(pk=record['id'])
        url = f'/api/aircraft/{aircraft.pk}/deletion-eligibility/'
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data, {'can_delete': True})
        self.assertIn('no-store', response.headers['Cache-Control'])

        summary = Imported.objects.create(user=self.user, aircraft_type=aircraft)
        self.assertEqual(self.client.get(url).data, {'can_delete': False})
        summary.delete()

        tail = TailNumber.objects.create(user=self.user, aircraft=aircraft, registration='N1234')
        self.assertEqual(self.client.get(url).data, {'can_delete': False})

        # Exercise the legacy safeguard in a rollback-only transaction; the new
        # matching constraint prevents this inconsistent link from being committed.
        with transaction.atomic():
            other_aircraft = Aircraft.objects.create(user=self.user, aircraft_type='C182')
            TailNumber.objects.filter(pk=tail.pk).update(aircraft=other_aircraft)
            Flight.objects.create(user=self.user, aircraft_type=aircraft, registration=tail,
                                  date='2025-11-04', route='KIAH-KLAS', duration='1.0')
            self.assertEqual(self.client.get(url).data, {'can_delete': False})
            transaction.set_rollback(True)

        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_rename_and_reused_operation_payload_are_rejected(self):
        values, record = self.create()
        values['data'] = {**self.payload, 'aircraft_type': 'C182'}
        self.assertEqual(self.send(**values).status_code, 409)
        response = self.send(operation_id=str(uuid.uuid4()), action='update', record_id=record['id'],
                             base_revision=record['revision'], data=values['data'])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Aircraft.objects.get(pk=record['id']).aircraft_type, 'C172')

    def test_validation_and_owner_spoofing(self):
        self.assertEqual(self.send(operation_id=str(uuid.uuid4()), action='create', data={}).status_code, 400)
        response = self.send(operation_id=str(uuid.uuid4()), action='create', data={**self.payload, 'user': self.other.pk})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['record']['user'], self.user.pk)

    def test_aircraft_deletion_removes_linked_reminders_on_rest_and_mobile_sync(self):
        from profile.models import Reminder
        unrelated = Reminder.objects.create(user=self.user, kind='flight_time', target_hours=1000)
        for transport in ('rest', 'sync'):
            with self.subTest(transport=transport):
                _, record = self.create()
                linked = Reminder.objects.create(user=self.user, kind='time_in_type',
                    target_hours=500, aircraft_id=record['id'])
                eligibility = self.client.get(f"/api/aircraft/{record['id']}/deletion-eligibility/")
                self.assertEqual(eligibility.data, {'can_delete': True})
                if transport == 'rest':
                    response = self.client.delete(f"/api/aircraft/{record['id']}/")
                    self.assertEqual(response.status_code, 204)
                else:
                    values = {'operation_id': str(uuid.uuid4()), 'action': 'delete',
                              'record_id': record['id'], 'base_revision': record['revision']}
                    response = self.send(**values)
                    self.assertEqual(response.status_code, 200, response.data)
                    self.assertEqual(self.send(**values).data, response.data)
                self.assertFalse(Reminder.objects.filter(pk=linked.pk).exists())
                self.assertTrue(Reminder.objects.filter(pk=unrelated.pk).exists())

    def test_pruned_receipt_blocks_old_create_without_repeating_the_write(self):
        values, _ = self.create()
        MobileSyncReceipt.objects.update(response=None)
        response = self.send(**values)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'sync_receipt_expired')
        self.assertEqual(Aircraft.objects.filter(user=self.user).count(), 1)
