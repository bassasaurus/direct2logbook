"""Web ground lessons must not appear as unsupported types on existing mobile screens."""
from endorsement.test_async_custody import SigningFixtures
from endorsement.test_ground_training import GroundTrainingTests


class WebGroundTrainingCompatibilityTests(SigningFixtures):
    data = GroundTrainingTests.data
    ground_invite = GroundTrainingTests.ground_invite
    ground_sign = GroundTrainingTests.ground_sign

    def test_pending_and_signed_ground_lessons_are_not_mobile_endorsements(self):
        item, _, _, _ = self.ground_sign()
        for endpoint, key in [('/api/mobile/endorsements/', 'endorsements'), ('/api/mobile/lessons/', 'lessons')]:
            response=self.api.get(endpoint)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.data[key],[])
        from endorsement.models import EndorsementInvitation
        from django.utils import timezone
        from datetime import timedelta
        EndorsementInvitation.objects.filter(user=self.user).update(created_at=timezone.now()-timedelta(minutes=2))
        self.ground_invite()
        self.assertEqual(self.api.get('/api/mobile/endorsements/').data['invitations'],[])
        catalog=self.api.get('/api/mobile/endorsements/catalog/')
        self.assertEqual(catalog.status_code,200)
        self.assertNotIn('GND',[row['kind'] for row in catalog.data['catalog']])

    def test_issued_ground_lessons_are_separate_from_received_and_endorsements(self):
        self.user.profile.cfi_features_enabled=True
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        self.ground_sign(issuing_instructor=True,instructor_email=self.user.email,
            pilot_name='Sample Student',pilot_email='student@example.test')
        response=self.api.get('/api/mobile/instructor/')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.data['endorsements'],[])
        self.assertEqual(response.data['invitations'],[])

        self.assertEqual(self.api.get('/api/mobile/ground-training/').data['records'],[])
        issued=self.api.get('/api/mobile/ground-training/',{'scope':'issued'})
        self.assertEqual(issued.status_code,200)
        self.assertEqual(len(issued.data['records']),1)
        self.assertTrue(issued.data['records'][0]['issuing'])
        self.assertEqual(str(issued.data['totals']['given']),'1.5')
        self.assertEqual(str(issued.data['totals']['received']),'0')
        self.api.force_authenticate(self.other)
        self.other.profile.cfi_features_enabled=True
        self.other.profile.save(update_fields=['cfi_features_enabled'])
        self.assertEqual(self.api.get('/api/mobile/ground-training/',{'scope':'issued'}).data['records'],[])

    def test_issued_ground_list_requires_instructor_features(self):
        response=self.api.get('/api/mobile/ground-training/',{'scope':'issued'})
        self.assertEqual(response.status_code,403)

    def test_pending_issued_ground_lessons_are_not_received(self):
        self.user.profile.cfi_features_enabled=True
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        self.ground_invite(issuing_instructor=True,instructor_email=self.user.email,
            pilot_name='Sample Student',pilot_email='student@example.test')
        self.assertEqual(self.api.get('/api/mobile/ground-training/').data['invitations'],[])
        issued=self.api.get('/api/mobile/ground-training/',{'scope':'issued'})
        self.assertEqual(len(issued.data['invitations']),1)
        self.assertTrue(issued.data['invitations'][0]['issuing'])
