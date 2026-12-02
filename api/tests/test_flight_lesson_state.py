from rest_framework.test import APIRequestFactory
from datetime import timedelta
from django.utils import timezone
from django.test import Client
import json
from endorsement.models import EndorsementInvitation
from api.serializers import FlightSerializer
from api.views import FlightViewSet
from endorsement.test_async_custody import SigningFixtures
from endorsement import test_lesson_custody
from endorsement.custody import invalidate_signed_record


class FlightLessonStateTests(SigningFixtures):
    lesson = test_lesson_custody.LessonCustodyTests.lesson

    def test_api_exposes_account_index_and_current_signed_lesson_only(self):
        url = f'/api/flights/{self.flight.pk}/'
        response = self.api.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['logbook_number'], self.flight.logbook_number)
        self.assertIs(response.data['has_signed_lesson'], False)
        item = self.lesson()
        self.assertIs(self.api.get(url).data['has_signed_lesson'], True)
        invalidate_signed_record(self.user, item, 'Correct lesson')
        self.assertIs(self.api.get(url).data['has_signed_lesson'], False)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(url).status_code, 404)

    def test_clients_cannot_assign_an_index_or_lock(self):
        serializer = FlightSerializer(self.flight, data={
            'logbook_number': 9999, 'has_signed_lesson': True, 'lesson_signature_pending': True}, partial=True)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertNotIn('has_signed_lesson', serializer.validated_data)
        self.assertNotIn('lesson_signature_pending', serializer.validated_data)
        self.assertNotIn('logbook_number', serializer.validated_data)

    def test_list_lock_metadata_uses_one_query_and_is_owned(self):
        self.lesson()
        view = FlightViewSet()
        request = APIRequestFactory().get('/api/flights/')
        request.user = self.user
        view.request = request
        with self.assertNumQueries(1):
            rows = [(row.pk, row.has_signed_lesson) for row in view.get_queryset()]
        self.assertEqual(rows, [(self.flight.pk, True)])
        request.user = self.other
        self.assertFalse(view.get_queryset().exists())

    def status(self):
        return self.api.get('/api/mobile/flights/lesson-status/', {'ids': str(self.flight.pk)})

    def test_pending_signing_expiry_and_revocation_are_server_owned(self):
        invitation, path, _ = self.invite(kind='LES', detail_1='Training', issuer_role='flight_instructor')
        response = self.status()
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        row = response.data['flights'][0]
        self.assertTrue(row['lesson_signature_pending'])
        self.assertFalse(row['has_signed_lesson'])
        self.assertEqual(set(row), {'id','logbook_number','has_signed_lesson','lesson_signature_pending','lesson_required','dual','second_in_command','solo','instructor'})
        self.assertTrue(self.api.get(f'/api/flights/{self.flight.pk}/').data['lesson_signature_pending'])
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertFalse(self.status().data['flights'][0]['lesson_signature_pending'])
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(expires_at=timezone.now()+timedelta(hours=1), revoked_at=timezone.now())
        self.assertFalse(self.status().data['flights'][0]['lesson_signature_pending'])
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(revoked_at=None)
        self.assertEqual(Client().post(path, {
            'strokes': json.dumps([[[.1,.2],[.7,.5]]]), 'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(), 'consent':'on',
        }).status_code,302)
        row = self.status().data['flights'][0]
        self.assertTrue(row['has_signed_lesson'])
        self.assertFalse(row['lesson_signature_pending'])

    def test_status_requires_authentication_ownership_and_bounded_ids(self):
        self.api.force_authenticate(self.other)
        self.assertEqual(self.status().data['flights'], [])
        self.api.force_authenticate(self.user)
        for ids in ['', 'x', '0', '-1', '1,', ','.join(['1']*101), '9'*19]:
            self.assertEqual(self.api.get('/api/mobile/flights/lesson-status/', {'ids':ids}).status_code, 400)
        self.assertEqual(self.api.post('/api/mobile/flights/lesson-status/',{}).status_code,405)
        self.api.force_authenticate(None)
        self.assertIn(self.status().status_code, (401,403))

    def test_dual_requirement_survives_without_an_invitation_and_clears_only_on_signature(self):
        self.flight.dual = True
        self.flight.save(update_fields=['dual'])
        url = f'/api/flights/{self.flight.pk}/'
        self.assertTrue(self.api.get(url).data['lesson_required'])
        self.assertTrue(self.status().data['flights'][0]['lesson_required'])
        self.assertFalse(self.status().data['flights'][0]['lesson_signature_pending'])
        self.lesson()
        self.assertFalse(self.api.get(url).data['lesson_required'])
        self.assertFalse(self.status().data['flights'][0]['lesson_required'])
