"""Release contract: three record types × four participant relationships.

Use actual forms, invitations, HTTP signing and account-scoped lists. Non-users
have no User or EmailAddress at all, rather than merely unverified accounts.
"""
import json
import re

from allauth.account.models import EmailAddress
from django.contrib.auth.models import User
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .endorsements import EndorsementForm
from .test_delivery_support import send_invitation
from .models import Endorsement, EndorsementInvitation, TrainingNotification
from .test_async_custody import SigningFixtures
from . import test_shared_training as shared


class TrainingRelationshipGridTests(SigningFixtures):
    enable = shared.SharedTrainingTests.enable
    received_ids = shared.SharedTrainingTests.received_ids
    issued_ids = shared.SharedTrainingTests.issued_ids

    def exercise_relationship(self, kind, issuing, counterpart_is_user):
        self.enable(self.user)
        self.other.email = 'counterpart@example.test'
        self.other.save(update_fields=['email'])
        if counterpart_is_user:
            self.enable(self.other)
            EmailAddress.objects.create(user=self.other, email=self.other.email, verified=True)
            counterpart = self.other
            email = counterpart.email
        else:
            counterpart = None
            email = 'no-account@example.test'
            self.assertFalse(User.objects.filter(email=email).exists())
        student = counterpart if issuing else self.user
        instructor = self.user if issuing else counterpart
        before_users = User.objects.count()
        data = self.payload()
        data.update(
            kind=kind, issuing_instructor=issuing, issuer_role='flight_instructor',
            detail_1='TEST ONLY: navigation and weather', detail_2='1.5' if kind == 'GND' else '',
            completed_date=self.day.isoformat(),
            instructor_email=self.user.email if issuing else email,
            pilot_email=email if issuing else self.user.email,
            flight_index=self.flight.pk if kind == 'LES' else '',
            aircraft_model='' if kind == 'GND' else str(self.flight.aircraft_type),
        )
        form = EndorsementForm(
            data, user=self.user, flight=self.flight if kind == 'LES' else None,
            origin={'LES': 'flight', 'GND': 'ground'}.get(kind, 'training'), details_only=True,
        )
        self.assertTrue(form.is_valid(), form.errors)
        invitation = send_invitation(self.user, form, lambda path: 'http://testserver' + path)
        sent_count = len(mail.outbox)
        retry = send_invitation(self.user, form, lambda path: 'http://testserver' + path)
        self.assertEqual(retry.pk, invitation.pk)
        self.assertEqual(len(mail.outbox), sent_count)
        self.assertEqual(invitation.student_user_id, student.pk if student else None)
        self.assertEqual(invitation.instructor_user_id, instructor.pk if instructor else None)
        self.assertEqual(EndorsementInvitation.objects.count(), 1)
        self.assertEqual(TrainingNotification.objects.filter(invitation=invitation, event='initiated').count(), int(issuing))

        path = f'/api/mobile/instructor/invitations/{invitation.pk}/sign/'
        # Even another instructor account cannot sign or read this request.
        stranger = User.objects.create_user('grid-stranger', email='stranger@example.test')
        self.enable(stranger)
        self.api.force_authenticate(stranger)
        self.assertEqual(self.api.get(path).status_code, 404)
        drawing = dict(strokes=[[[.1, .2], [.7, .5]]], stroke_aspect_ratio=3,
                       signed_at=timezone.now().isoformat(), consent=True,
                       signing_timezone='America/Chicago')
        self.assertEqual(self.api.post(path, drawing, format='json').status_code, 404)
        self.assertFalse(Endorsement.objects.exists())
        if instructor:
            # Web signs; mobile recovers the same receipt after a lost response.
            self.client.force_login(instructor)
            response = self.client.post(reverse('endorsement_sign_here', args=[invitation.pk]),
                {**drawing, 'strokes': json.dumps(drawing['strokes']), 'consent': 'on'},
                HTTP_ACCEPT='application/json')
            self.assertEqual(response.status_code, 200, response.content[:1000])
            self.assertTrue(response.json()['signed'])
            signed = Endorsement.objects.get()
            original = signed.pk, signed.encrypted_data, signed.fingerprint
            self.api.force_authenticate(instructor)
            self.assertTrue(self.api.get(path).data['signed'])
            self.assertTrue(self.api.post(path, drawing, format='json').data['signed'])
        else:
            private_path = re.search(r'http://testserver(/training/sign/[^\s]+/)', mail.outbox[-1].body).group(1)
            anonymous = Client()
            for _ in range(2):
                response = anonymous.post(private_path,
                    {**drawing, 'strokes': json.dumps(drawing['strokes']), 'consent': 'on'},
                    HTTP_ACCEPT='application/json')
                self.assertEqual(response.status_code, 200, response.content[:1000])
                self.assertTrue(response.json()['signed'])
                if _ == 0:
                    signed = Endorsement.objects.get()
                    original = signed.pk, signed.encrypted_data, signed.fingerprint

        item = Endorsement.objects.get()
        self.assertEqual((item.pk, item.encrypted_data, item.fingerprint), original)
        invitation.refresh_from_db()
        self.assertEqual(invitation.endorsement_id, item.pk)
        self.assertIsNotNone(invitation.consumed_at)
        self.assertEqual(item.student_user_id, student.pk if student else None)
        self.assertEqual(item.instructor_user_id, instructor.pk if instructor else None)
        self.assertEqual(User.objects.count(), before_users + 1)  # Only the explicit stranger.
        self.assertEqual(len(item.fingerprint), 64)
        self.assertNotIn('TEST ONLY: navigation', item.encrypted_data)
        if student:
            self.assertIn(item.pk, self.received_ids(student, kind))
        if instructor:
            self.assertIn(item.pk, self.issued_ids(instructor, kind))
        self.assertNotIn(item.pk, self.received_ids(stranger, kind))
        self.assertNotIn(item.pk, self.issued_ids(stranger, kind))
        for participant in filter(None, (student, instructor)):
            self.client.force_login(participant)
            self.assertEqual(self.client.get(reverse('endorsement_detail', args=[item.pk])).status_code, 200)
            pdf = self.client.get(reverse('endorsement_pdf', args=[item.pk]))
            self.assertEqual(pdf.status_code, 200)
            self.assertTrue(pdf.content.startswith(b'%PDF'))
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(reverse('endorsement_pdf', args=[item.pk])).status_code, 404)
        expected_copies = {'pilot', 'instructor'} if kind == 'BFR' else {'pilot'} if issuing and not student else set()
        self.assertEqual(set(item.deliveries.values_list('recipient', flat=True)), expected_copies)
        self.assertEqual(TrainingNotification.objects.filter(endorsement=item, event='signed').count(),
                         int(kind in ('LES', 'GND') and student is not None))
        self.assertEqual(Endorsement.objects.count(), 1)


def relationship_test(kind, issuing, counterpart_is_user):
    def test(self):
        self.exercise_relationship(kind, issuing, counterpart_is_user)
    return test


for _kind in ('BFR', 'LES', 'GND'):
    for _name, _issuing, _registered in (
        ('student_only', False, False), ('instructor_only', True, False),
        ('both_student_initiated', False, True), ('both_instructor_initiated', True, True),
    ):
        setattr(TrainingRelationshipGridTests, f'test_{_kind.lower()}_{_name}',
                relationship_test(_kind, _issuing, _registered))
