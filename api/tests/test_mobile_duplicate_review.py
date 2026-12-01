import hashlib
import json
import uuid
from unittest.mock import patch
from api.models import MobileSyncReceipt
from api.mobile_sync import OperationSerializer
from api.tests import test_mobile_sync as sync_tests
from flights.models import Aircraft, Flight, MapData, TailNumber
from rest_framework.test import APITestCase
from django.test import override_settings


@override_settings(SECURE_SSL_REDIRECT=False)
class MobileDuplicateReviewTests(APITestCase):
    setUp = sync_tests.MobileSyncTests.setUp
    send = sync_tests.MobileSyncTests.send
    create = sync_tests.MobileSyncTests.create

    def request(self, **data):
        return {'operation_id': str(uuid.uuid4()), 'action': 'create', 'review_duplicates': True,
                'data': {**self.data, **data}}

    def test_duplicate_stops_before_write_and_explicit_keep_both_is_idempotent(self):
        _, first = self.create()
        operation = self.request()
        review = self.send(**operation)
        self.assertEqual(review.status_code, 409, review.data)
        self.assertEqual(review.data['code'], 'possible_duplicate')
        self.assertEqual(review.data['possible_duplicates'][0]['id'], first['flight']['id'])
        self.assertEqual(Flight.objects.count(), 1)
        self.assertFalse(MobileSyncReceipt.objects.filter(operation_id=operation['operation_id']).exists())
        operation.update(operation_id=str(uuid.uuid4()), duplicate_review_token=review.data['duplicate_review_token'])
        accepted = self.send(**operation)
        self.assertEqual(accepted.status_code, 200, accepted.data)
        self.assertEqual(self.send(**operation).data, accepted.data)
        self.assertEqual(Flight.objects.count(), 2)
        operation['operation_id'] = str(uuid.uuid4())
        self.assertEqual(self.send(**operation).status_code, 409)  # Matches changed after approval.

    def test_same_date_and_route_show_differences_but_other_dates_and_reverse_routes_do_not_match(self):
        self.create()
        review = self.send(**self.request(duration='2.0'))
        self.assertEqual(review.status_code, 409)
        self.assertEqual(review.data['possible_duplicates'][0]['duration'], '1.5')
        self.assertEqual(self.send(**self.request(route='KLAS-KIAH')).status_code, 200)
        self.assertEqual(self.send(**self.request(date='11/05/2026')).status_code, 200)

    def test_equivalent_airport_identifiers_match_in_order(self):
        MapData.objects.create(icao='KIAH', iata='IAH', name='Houston')
        MapData.objects.create(icao='KLAS', iata='LAS', name='Las Vegas')
        self.create()
        self.assertEqual(self.send(**self.request(route='IAH-LAS')).status_code, 409)
        self.assertEqual(self.send(**self.request(route='LAS-IAH')).status_code, 200)

    def test_confirmation_is_bound_to_payload_and_server_records(self):
        self.create()
        operation = self.request()
        token = self.send(**operation).data['duplicate_review_token']
        operation['duplicate_review_token'] = token
        operation['data']['duration'] = '2.0'
        self.assertEqual(self.send(**operation).status_code, 409)
        operation['data']['duration'] = '1.5'
        Flight.objects.update(remarks='changed after review')
        self.assertEqual(self.send(**operation).status_code, 409)
        operation['duplicate_review_token'] = 'forged'
        self.assertEqual(self.send(**operation).status_code, 409)

    def test_expired_confirmation_requires_review_again(self):
        self.create()
        with patch('django.core.signing.time.time', return_value=1):
            token = self.send(**self.request()).data['duplicate_review_token']
        self.assertEqual(self.send(**{**self.request(), 'duplicate_review_token': token}).status_code, 409)

    def test_another_users_same_date_and_route_are_not_exposed(self):
        self.create()
        aircraft = Aircraft.objects.create(user=self.other, aircraft_type='C172')
        tail = TailNumber.objects.create(user=self.other, aircraft=aircraft, registration='N1234')
        previous = Flight.objects.get()
        previous.delete()
        Flight.objects.create(user=self.other, aircraft_type=aircraft, registration=tail,
            date=previous.date, route=previous.route, duration=previous.duration, operating_rule='91')
        self.assertEqual(self.send(**self.request()).status_code, 200)

    def test_old_operation_fingerprint_and_replay_remain_compatible(self):
        operation, result = self.create()
        serializer = OperationSerializer(data=operation)
        serializer.is_valid(raise_exception=True)
        self.assertNotIn('review_duplicates', serializer.validated_data)
        self.assertNotIn('duplicate_review_token', serializer.validated_data)
        fingerprint = hashlib.sha256(json.dumps(serializer.validated_data, sort_keys=True, default=str).encode()).hexdigest()
        self.assertEqual(MobileSyncReceipt.objects.get().request_hash, fingerprint)
        self.assertEqual(self.send(**operation).data, result)

    def test_retired_receipt_does_not_repeat_a_create_or_lose_operation_reuse_protection(self):
        operation, _ = self.create()
        MobileSyncReceipt.objects.update(response=None)
        response = self.send(**operation)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'sync_receipt_expired')
        operation['data']['duration'] = '2.0'
        self.assertEqual(self.send(**operation).data['code'], 'operation_reused')
        self.assertEqual(Flight.objects.count(), 1)
