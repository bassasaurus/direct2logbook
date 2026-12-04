from unittest.mock import patch
from datetime import timedelta
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth.models import User
from endorsement.test_async_custody import SigningFixtures
from endorsement.test_shared_training import SharedTrainingTests
from endorsement.models import EndorsementInvitation
from endorsement.live_updates import training_revision


class TrainingUpdatesTests(SigningFixtures):
    enable=SharedTrainingTests.enable
    invite_record=SharedTrainingTests.invite_record
    finish=SharedTrainingTests.finish

    def revision(self,user,section):
        self.api.force_authenticate(user)
        result=self.api.get(reverse('mobile_training_updates'),{'section':section})
        self.assertEqual(result.status_code,200,result.data)
        self.assertIn('no-store',result['Cache-Control'])
        self.assertEqual(set(result.data),{'schema_version','account_id','section','revision'})
        self.assertEqual(result.data['account_id'],user.pk)
        self.assertEqual(len(result.data['revision']),64)
        return result.data['revision']

    def test_new_requests_and_signatures_change_tokens_for_both_users_all_types(self):
        self.enable(self.user);self.enable(self.other)
        for kind,key in [('BFR','endorsements'),('GND','ground'),('LES','lessons')]:
            with self.subTest(kind=kind):
                EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
                student_before=self.revision(self.user,'received_'+key)
                instructor_before=self.revision(self.other,'issued_'+key)
                row=self.invite_record(kind)
                student_pending=self.revision(self.user,'received_'+key)
                instructor_pending=self.revision(self.other,'issued_'+key)
                self.assertNotEqual(student_before,student_pending)
                self.assertNotEqual(instructor_before,instructor_pending)
                self.finish(row,self.other)
                self.assertNotEqual(student_pending,self.revision(self.user,'received_'+key))
                self.assertNotEqual(instructor_pending,self.revision(self.other,'issued_'+key))

    def test_checks_are_stable_do_not_decrypt_or_calculate_certificates(self):
        row=self.invite_record('GND')
        with patch('endorsement.encryption.decrypt_payload',side_effect=AssertionError('No draft reads')),patch('endorsement.certificate_progress.certificate_progress',side_effect=AssertionError('No totals')):
            before=self.revision(self.user,'received_ground')
            self.assertEqual(before,self.revision(self.user,'received_ground'))
        with self.assertNumQueries(3): training_revision(self.user,'received_ground')
        EndorsementInvitation.objects.filter(pk=row.pk).update(revoked_at=timezone.now())
        self.assertNotEqual(before,self.revision(self.user,'received_ground'))

    def test_other_accounts_do_not_change_your_token_and_instructor_access_is_guarded(self):
        stranger=User.objects.create_user(username='live-stranger',email='stranger@example.test')
        before=self.revision(stranger,'received_ground')
        self.invite_record('GND')
        self.assertEqual(before,self.revision(stranger,'received_ground'))
        self.api.force_authenticate(stranger)
        self.assertEqual(self.api.get(reverse('mobile_training_updates'),{'section':'issued_ground'}).status_code,403)
        self.assertEqual(self.api.get(reverse('mobile_training_updates'),{'section':'unknown'}).status_code,400)
        self.assertEqual(self.api.post(reverse('mobile_training_updates'),{'section':'received_ground'}).status_code,405)
        self.api.force_authenticate(None)
        self.assertIn(self.api.get(reverse('mobile_training_updates'),{'section':'received_ground'}).status_code,(401,403))

    def test_empty_training_page_has_live_regions_and_expiry_changes_the_token(self):
        self.enable(self.user)
        self.client.force_login(self.user)
        response=self.client.get(reverse('training'))
        self.assertContains(response,'data-training-live=')
        for role,url in [('received',reverse('training')),('issued',reverse('instructor_records'))]:
            response=self.client.get(url)
            for kind in ('endorsements','lessons','ground'):
                self.assertContains(response,f'data-training-live-section="{role}_{kind}"')
        row=self.invite_record('GND')
        before=self.revision(self.user,'received_ground')
        with patch('endorsement.live_updates.timezone.now',return_value=row.expires_at+timedelta(seconds=1)):
            self.assertNotEqual(before,self.revision(self.user,'received_ground'))

    def test_web_session_cookie_can_check_for_new_requests_without_an_api_token(self):
        self.client.force_login(self.user)
        response=self.client.get(reverse('mobile_training_updates'),{'section':'received_ground'})
        self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(response.json()['account_id'],self.user.pk)
        self.assertIn('no-store',response['Cache-Control'])
