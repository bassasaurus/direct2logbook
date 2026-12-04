from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse


class TrainingNavigationTests(TestCase):
    def setUp(self):
        self.user=User.objects.create_user('navigation@example.test',email='navigation@example.test')
        self.user.profile.free_access=True
        self.user.profile.cfi_features_enabled=True
        self.user.profile.save()
        self.client.force_login(self.user)

    def test_received_and_instructor_records_are_separate_destinations(self):
        response=self.client.get(reverse('training'))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'href="'+reverse('instructor_records')+'"')
        self.assertContains(response,'id="training-endorsements-tab"')
        self.assertContains(response,'>Endorsements Received</button>')
        self.assertEqual(response.context['active_training_tab'],'endorsements')
        self.assertContains(response,'href="'+reverse('endorsement_catalog')+'"')
        chooser=self.client.get(reverse('endorsement_catalog'))
        self.assertContains(chooser,'Endorsement Categories')
        self.assertNotContains(chooser,'id="training-endorsements-tab"')
        received=self.client.get(reverse('training'),{'tab':'endorsements'})
        self.assertContains(received,'id="endorsement-records"')
        self.assertNotContains(response,'id="training-cfi-tab"')
        self.assertNotContains(response,'id="given-endorsements-tab"')
        response=self.client.get(reverse('instructor_records'))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'id="given-endorsements-tab"')
        self.assertNotContains(response,'id="training-endorsements-tab"')
        self.assertEqual(response.context['page_title'],'Instructor Records')
        self.assertEqual(response.context['instructor_section'],'endorsements')
        self.assertContains(response,'data-training-live-section="issued_ground"')

    def test_disabled_instructors_have_no_navigation_or_access(self):
        self.user.profile.cfi_features_enabled=False;self.user.profile.save()
        self.assertNotContains(self.client.get(reverse('training')),'href="'+reverse('instructor_records')+'"')
        self.assertEqual(self.client.get(reverse('instructor_records')).status_code,403)

    def test_legacy_links_keep_the_target_section_and_pagination(self):
        response=self.client.get(reverse('training'),{'tab':'cfi','instructor_section':'ground','issued_ground_page':'2'})
        self.assertRedirects(response,reverse('instructor_records')+'?instructor_section=ground&issued_ground_page=2',fetch_redirect_response=False)
        response=self.client.get(reverse('instructor_records'),{'instructor_section':'ground'})
        self.assertEqual(response.context['instructor_section'],'ground')
