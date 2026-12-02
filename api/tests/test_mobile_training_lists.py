from endorsement.test_async_custody import SigningFixtures
from endorsement import test_lesson_custody
from endorsement.custody import invalidate_signed_record
from endorsement.models import Endorsement


class MobileTrainingListTests(SigningFixtures):
    lesson=test_lesson_custody.LessonCustodyTests.lesson

    def test_training_lists_keep_lessons_and_formal_endorsements_separate(self):
        lesson=self.lesson()
        formal,_=self.sign('BFR')
        lessons=self.api.get('/api/mobile/lessons/')
        endorsements=self.api.get('/api/mobile/endorsements/')
        self.assertEqual(lessons.status_code,200)
        self.assertEqual([row['id'] for row in lessons.data['lessons']],[lesson.pk])
        self.assertEqual(lessons.data['lessons'][0]['flight_number'],self.flight.logbook_number)
        self.assertNotIn('signature',lessons.data['lessons'][0])
        self.assertEqual([row['id'] for row in endorsements.data['endorsements']],[formal.pk])
        self.assertEqual(endorsements.data['endorsements'][0]['status'],'signed')
        self.assertTrue(endorsements.data['endorsements'][0]['can_open'])
        self.assertEqual(lessons.data['page'],1)
        self.assertIn('no-store',lessons['Cache-Control'])
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get('/api/mobile/lessons/').data['lessons'],[])
        self.assertEqual(self.api.get(f'/api/mobile/lessons/{lesson.pk}/').status_code,404)
        self.assertEqual(self.api.get('/api/mobile/endorsements/').data['endorsements'],[])
        self.api.force_authenticate(None)
        self.assertIn(self.api.get('/api/mobile/lessons/').status_code,(401,403))

    def test_signed_lesson_remains_readable_after_its_flight_is_deleted(self):
        lesson=self.lesson();body=lesson.signed_data['body'];number=self.flight.logbook_number
        self.flight.delete()
        lesson.refresh_from_db()
        response=self.api.get(f'/api/mobile/lessons/{lesson.pk}/')
        self.assertEqual(response.status_code,200,response.data)
        self.assertFalse(response.data['can_replace'])
        self.assertFalse(response.data['is_current'])
        self.assertEqual(response.data['flight_number'],number)
        self.assertEqual(response.data['body'].replace('\n',' '),body)
        rows=self.api.get('/api/mobile/lessons/').data['lessons']
        self.assertIsNone(rows[0]['flight_id'])
        self.assertEqual(rows[0]['flight_number'],number)

    def test_invalidation_status_is_calculated_by_django(self):
        formal,_=self.sign('BFR')
        invalidate_signed_record(self.user,formal,'Correct certificate')
        record=self.api.get('/api/mobile/endorsements/').data['endorsements'][0]
        self.assertEqual(record['status'],'invalidated')
        self.assertEqual(record['status_label'],'Invalid')
        self.assertTrue(record['can_open'])
