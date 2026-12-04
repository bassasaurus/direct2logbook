from datetime import timedelta
from django.core import mail
from django.utils import timezone
from endorsement import test_instructor_records
from endorsement.models import EndorsementInvitation, InstructorTestResultEvent
from endorsement.test_async_custody import SigningFixtures


class MobileInstructorTests(SigningFixtures):
    cfi_form=test_instructor_records.InstructorRecordsTests.cfi_form
    signed=test_instructor_records.InstructorRecordsTests.signed
    sign_form=test_instructor_records.InstructorRecordsTests.sign_form

    def setUp(self):
        super().setUp()
        self.user.first_name='Indy';self.user.last_name='Instructor';self.user.save(update_fields=['first_name','last_name'])
        profile=self.user.profile
        profile.cfi_features_enabled=True
        profile.instructor_certificate_number='7654321CFI'
        profile.instructor_end_date=self.day+timedelta(days=365)
        profile.save(update_fields=['cfi_features_enabled','instructor_certificate_number','instructor_end_date'])

    def result(self,item,values,action='save'):
        return self.api.post(f'/api/mobile/instructor/{item.pk}/result/',{'action':action,'fields':values},format='json')

    def test_issued_records_are_separate_owned_and_retention_is_shared(self):
        item=self.signed('A36')
        self.assertEqual(self.api.get('/api/mobile/endorsements/').data['endorsements'],[])
        response=self.api.get('/api/mobile/instructor/')
        self.assertEqual(response.status_code,200,response.data)
        self.assertIn('no-store',response['Cache-Control'])
        self.assertEqual([row['id'] for row in response.data['endorsements']],[item.pk])
        self.assertEqual(response.data['endorsements'][0]['test_result']['values']['outcome'],'pending')
        self.assertEqual(response.data['test_result_summary']['total'],0)
        self.assertEqual(response.data['gold_seal_progress']['total'],0)
        self.api.force_authenticate(self.other)
        self.assertFalse(self.api.get('/api/mobile/instructor/').data['enabled'])
        self.assertEqual(self.api.get(f'/api/mobile/instructor/{item.pk}/result/').status_code,403)
        self.other.profile.cfi_features_enabled=True;self.other.profile.save(update_fields=['cfi_features_enabled'])
        self.assertEqual(self.api.get('/api/mobile/instructor/').data['endorsements'],[])
        self.assertEqual(self.api.get(f'/api/mobile/instructor/{item.pk}/result/').status_code,404)

    def test_results_are_validated_audited_idempotent_and_do_not_change_signature(self):
        knowledge=self.signed('A36');before=knowledge.encrypted_data,knowledge.fingerprint
        date=self.day.isoformat()
        invalid=self.result(knowledge,{'outcome':'discontinued','test_date':date,'first_attempt':False})
        self.assertEqual(invalid.status_code,400)
        self.assertIn('outcome',invalid.data['errors'])
        self.assertEqual(self.result(knowledge,{'outcome':'passed','test_date':'','first_attempt':False}).status_code,400)
        self.assertEqual(self.result(knowledge,{'outcome':'passed','test_date':(timezone.localdate()+timedelta(days=1)).isoformat(),'first_attempt':False}).status_code,400)
        values={'outcome':'passed','test_date':date,'first_attempt':False}
        preview=self.result(knowledge,values,'preview')
        self.assertTrue(preview.data['valid']);self.assertEqual(InstructorTestResultEvent.objects.count(),0)
        saved=self.result(knowledge,values)
        self.assertEqual(saved.status_code,200,saved.data)
        self.assertTrue(saved.data['lockable'])
        self.assertEqual(saved.data['test_result_summary']['passed_percent'],'100')
        self.assertEqual(self.result(knowledge,values).status_code,200)
        self.assertEqual(InstructorTestResultEvent.objects.count(),1)
        knowledge.refresh_from_db();self.assertEqual((knowledge.encrypted_data,knowledge.fingerprint),before)
        practical=self.signed('A37')
        discontinued=self.result(practical,{'outcome':'discontinued','test_date':date,'first_attempt':True})
        self.assertEqual(discontinued.status_code,200,discontinued.data)
        self.assertFalse(discontinued.data['lockable'])
        self.assertEqual(discontinued.data['test_result_summary']['total'],1)
        passed=self.result(practical,{'outcome':'passed','test_date':date,'first_attempt':True})
        self.assertEqual(passed.data['gold_seal_progress']['total'],1)
        self.assertEqual(passed.data['gold_seal_progress']['passed_percent'],'100')
        bfr=self.signed('BFR')
        self.assertEqual(self.api.get(f'/api/mobile/instructor/{bfr.pk}/result/').status_code,404)

    def test_instructor_form_prefills_instructor_leaves_student_blank_and_gates_creation(self):
        url='/api/mobile/endorsements/form/'
        schema=self.api.get(url,{'kind':'A36','issuing_instructor':1}).data
        values={field['name']:field['value'] for field in schema['fields']}
        self.assertEqual(values['pilot_name'],'');self.assertEqual(values['pilot_email'],'')
        self.assertEqual(values['instructor_email'],self.user.email)
        self.assertEqual(values['instructor_certificate'],'7654321CFI')
        values.update(submission_id=schema['submission_id'],pilot_name='Test Student',pilot_email='student@example.test')
        request={'kind':'A36','issuing_instructor':True,'fields':values,'action':'invite'}
        response=self.api.post(url,request,format='json')
        self.assertEqual(response.status_code,200,response.data)
        row=EndorsementInvitation.objects.get()
        self.assertTrue(row.issuing_instructor)
        self.assertEqual(self.api.get('/api/mobile/endorsements/').data['invitations'],[])
        self.assertEqual(self.api.get('/api/mobile/instructor/').data['invitations'][0]['id'],row.pk)
        self.assertEqual(self.api.post(url,request,format='json').data,response.data)
        self.assertEqual(len(mail.outbox),1)
        self.user.profile.cfi_features_enabled=False;self.user.profile.save(update_fields=['cfi_features_enabled'])
        self.assertEqual(self.api.get(url,{'kind':'A36','issuing_instructor':1}).status_code,403)
        self.assertEqual(self.api.post(url,request,format='json').status_code,403)
        self.assertFalse(self.api.get('/api/mobile/instructor/',{'availability':1}).data['enabled'])

    def test_flight_lessons_given_are_separate_owned_and_feature_gated(self):
        lesson=self.signed('LES')
        EndorsementInvitation.objects.filter(user=self.user).update(created_at=timezone.now()-timedelta(minutes=2))
        self.signed('A36')
        response=self.api.get('/api/mobile/instructor/',{'section':'lessons'})
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual([row['id'] for row in response.data['lessons']],[lesson.pk])
        self.assertEqual([row['kind'] for row in self.api.get('/api/mobile/instructor/').data['endorsements']],['A36'])
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get('/api/mobile/instructor/',{'section':'lessons'}).data,{'enabled':False})
        self.other.profile.cfi_features_enabled=True
        self.other.profile.save(update_fields=['cfi_features_enabled'])
        self.assertEqual(self.api.get('/api/mobile/instructor/',{'section':'lessons'}).data['lessons'],[])
