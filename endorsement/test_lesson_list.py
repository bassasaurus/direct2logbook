from uuid import uuid4
from django.urls import reverse
from .test_async_custody import SigningFixtures
from .models import Endorsement, EndorsementInvalidation
from .encryption import encrypt_payload
from .endorsements import digest


class LessonListTests(SigningFixtures):
    def lesson(self):
        from .test_lesson_custody import LessonCustodyTests
        return LessonCustodyTests.lesson(self)

    def test_lessons_tab_includes_invalidated_and_historical_lessons_but_not_other_accounts(self):
        item = self.lesson()
        EndorsementInvalidation.objects.create(endorsement=item, actor_id=self.user.pk, source='manual', reason='Test correction')
        payload = item.signed_data
        historical = Endorsement.objects.create(user=self.user, kind='LES', completed_date=self.day,
            submission_id=uuid4(), encrypted_data=encrypt_payload({'endorsement':payload},self.user.pk),
            fingerprint=digest(payload),request_fingerprint='a'*64,flight_index=self.flight.pk)
        foreign = Endorsement.objects.create(user=self.other, kind='LES', completed_date=self.day,
            submission_id=uuid4(), encrypted_data=encrypt_payload({'endorsement':payload},self.other.pk),
            fingerprint=digest(payload),request_fingerprint='b'*64)
        formal, _ = self.sign('BFR')
        self.client.force_login(self.user)
        response = self.client.get(reverse('training'), {'tab':'lessons'})
        self.assertEqual(response.status_code,200)
        self.assertEqual({row['endorsement'].pk for row in response.context['lessons']}, {item.pk,historical.pk})
        self.assertEqual({row['endorsement'].pk for row in response.context['endorsements']}, {formal.pk})
        self.assertNotIn(foreign.pk,{row['endorsement'].pk for row in response.context['lessons']})
        self.assertContains(response,'class="tab-pane fade show active" id="training-lessons"')
        self.assertContains(response,'Previous Version')

    def test_lesson_pagination_keeps_the_lessons_tab_active(self):
        item = self.lesson()
        from flights.indexes import reserve_numbers
        numbers = reserve_numbers(self.user.pk, 50, lessons=True)
        Endorsement.objects.bulk_create([Endorsement(user=self.user,encryption_owner_id=self.user.pk,student_user=self.user,kind='LES',lesson_number=number,completed_date=self.day,
            submission_id=uuid4(),encrypted_data=item.encrypted_data,fingerprint=item.fingerprint,
            request_fingerprint='c'*64,flight_index=self.flight.pk) for number in numbers])
        self.client.force_login(self.user)
        response = self.client.get(reverse('training'),{'tab':'lessons','lessons_page':2})
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(response.context['lessons']),1)
        self.assertEqual(response.context['active_training_tab'],'lessons')
        self.assertContains(response,'?tab=lessons&amp;lessons_page=1')
        self.assertContains(response,'Page 2 of 2')
