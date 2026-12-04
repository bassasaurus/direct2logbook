from datetime import timedelta
from django.utils import timezone
from endorsement.test_async_custody import SigningFixtures
from endorsement import test_ground_training as ground_fixtures
from endorsement.models import CertificateRequirementCompletion, EndorsementInvitation, Endorsement, GroundTrainingRecord
from endorsement.certificate_progress import certificate_progress
from endorsement.certificate_requirements import allowed_requirements


class MobileTrainingParityTests(SigningFixtures):
    data=ground_fixtures.GroundTrainingTests.data
    ground_invite=ground_fixtures.GroundTrainingTests.ground_invite
    ground_sign=ground_fixtures.GroundTrainingTests.ground_sign

    def test_certificate_progress_matches_web_and_confirms_idempotently(self):
        result=self.api.get('/api/mobile/certificate-progress/')
        self.assertEqual(result.status_code,200,result.data)
        actual=result.data
        self.assertEqual(actual['category'],'A')
        web=certificate_progress(self.user)
        self.assertEqual(actual['sections'][0]['rows'][0]['logged'],web['private'][0]['logged'])
        row=actual['sections'][0]['rows'][0]
        data={'category':'A','aircraft_class':'','pathway':'','requirement':row['key'],'action':'complete'}
        for _ in range(2):
            saved=self.api.post('/api/mobile/certificate-progress/',data,format='json')
            self.assertEqual(saved.status_code,200,saved.data)
            self.assertTrue(saved.data['sections'][0]['rows'][0]['manual'])
        self.assertEqual(CertificateRequirementCompletion.objects.filter(user=self.user).count(),1)
        self.api.force_authenticate(self.other)
        self.assertFalse(self.api.get('/api/mobile/certificate-progress/').data['sections'][0]['rows'][0]['manual'])
        self.api.force_authenticate(self.user)
        data['action']='clear';self.api.post('/api/mobile/certificate-progress/',data,format='json')
        self.assertFalse(CertificateRequirementCompletion.objects.filter(user=self.user).exists())

    def test_all_category_paths_are_available_and_scope_is_validated(self):
        for category,cls,path in [('A','',''),('R','HELO',''),('R','GYRO',''),('GL','','standard'),('GL','','experienced'),('PL','',''),('LTA','BALLOON','heated'),('LTA','BALLOON','gas'),('LTA','AIRSHIP','')]:
            response=self.api.get('/api/mobile/certificate-progress/',{'category':category,'aircraft_class':cls,'pathway':path})
            self.assertEqual(response.status_code,200,response.data)
            self.assertEqual((response.data['category'],response.data['aircraft_class'],response.data['pathway']),(category,cls,path))
            self.assertTrue(response.data['sections'])
        row=next(iter(allowed_requirements('A')))
        invalid=self.api.post('/api/mobile/certificate-progress/',{'category':'GL','aircraft_class':'HELO','pathway':'standard','requirement':row,'action':'complete'},format='json')
        self.assertEqual(invalid.status_code,400)
        self.assertFalse(CertificateRequirementCompletion.objects.exists())
        self.api.force_authenticate(None)
        self.assertIn(self.api.get('/api/mobile/certificate-progress/').status_code,(401,403))

    def test_ground_lists_totals_history_and_account_isolation(self):
        item,_,_,_=self.ground_sign()
        result=self.api.get('/api/mobile/ground-training/')
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(str(result.data['totals']['received']),'1.5')
        self.assertEqual(result.data['records'][0]['id'],item.pk)
        detail=self.api.get(f'/api/mobile/ground-training/{item.pk}/')
        self.assertEqual(detail.data['body'],item.signed_data['body'])
        self.assertTrue(detail.data['can_replace'])
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get('/api/mobile/ground-training/').data['records'],[])
        self.assertEqual(self.api.get(f'/api/mobile/ground-training/{item.pk}/').status_code,404)

    def test_ground_form_preview_invite_and_unsigned_edit(self):
        result=self.api.get('/api/mobile/endorsements/form/',{'kind':'GND'})
        self.assertEqual(result.status_code,200,result.data)
        self.assertTrue(result.data['ground'])
        fields={field['name']:field['value'] for field in result.data['fields']}
        fields.update(pilot_name='Sample Student',submission_id=result.data['submission_id'],completed_date=self.day.isoformat(),detail_1='Weather and navigation',detail_2='1.5',instructor_name='Sample Instructor',instructor_email='instructor@example.test',instructor_certificate='7654321CFI',instructor_date_type='Exp.',instructor_end_date=(self.day+timedelta(days=365)).isoformat())
        payload={'kind':'GND','fields':fields,'action':'preview','issuing_instructor':False}
        preview=self.api.post('/api/mobile/endorsements/form/',payload,format='json')
        self.assertTrue(preview.data['valid'],preview.data)
        payload['action']='invite';sent=self.api.post('/api/mobile/endorsements/form/',payload,format='json')
        self.assertEqual(sent.status_code,200,sent.data)
        self.assertFalse(Endorsement.objects.exists())
        self.assertEqual(len(self.api.get('/api/mobile/ground-training/').data['invitations']),1)
        edit=self.api.get('/api/mobile/endorsements/form/',{'kind':'GND','edit_invitation_id':sent.data['invitation_id']})
        self.assertEqual(edit.status_code,200,edit.data)
        self.assertIn('Weather and navigation',[f['value'] for f in edit.data['fields']])

    def test_ground_replacement_preserves_original_until_new_signature(self):
        item,_,_,_=self.ground_sign()
        response=self.api.get('/api/mobile/endorsements/form/',{'kind':'GND','replace_id':item.pk})
        self.assertEqual(response.status_code,200,response.data)
        self.assertFalse(hasattr(Endorsement.objects.get(pk=item.pk),'invalidation'))
        self.assertEqual(GroundTrainingRecord.objects.count(),1)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get('/api/mobile/endorsements/form/',{'kind':'GND','replace_id':item.pk}).status_code,404)

    def test_instructor_entry_exposes_own_prefills_and_readonly_settings_dates(self):
        self.user.profile.cfi_features_enabled=True;self.user.profile.save(update_fields=['cfi_features_enabled'])
        result=self.api.get('/api/mobile/endorsements/form/',{'kind':'A36','issuing_instructor':1})
        self.assertEqual(result.status_code,200,result.data)
        self.assertTrue(result.data['instructor_features_enabled'])
        values={field['name']:field for field in result.data['fields']}
        self.assertEqual(values['pilot_name']['value'],'')
        self.assertEqual(values['instructor_email']['value'],self.user.email)
        self.assertTrue(values['instructor_end_date']['readonly'])

    def test_ground_self_sign_and_replacement_are_idempotent_without_flight_credit(self):
        from datetime import date
        from flights.models import Flight
        profile=self.user.profile;profile.cfi_features_enabled=True
        profile.instructor_certificate_number='0000000CFI';profile.instructor_end_date=date(2028,12,31);profile.save()
        self.user.first_name='Sample';self.user.last_name='Instructor';self.user.save()
        def form_data(replace=None):
            params={'kind':'GND','issuing_instructor':1}
            if replace:params['replace_id']=replace
            result=self.api.get('/api/mobile/endorsements/form/',params)
            self.assertEqual(result.status_code,200,result.data)
            fields={field['name']:field['value'] for field in result.data['fields']}
            fields.update(submission_id=result.data['submission_id'],pilot_name='Sample Student',pilot_email='student@example.test',completed_date=self.day.isoformat(),detail_1='Weather',detail_2='1.5')
            return fields
        def invite_and_sign(fields,replace=None):
            payload={'kind':'GND','issuing_instructor':True,'signing_method':'account','action':'invite','fields':fields}
            if replace:payload['replace_id']=replace
            first=self.api.post('/api/mobile/endorsements/form/',payload,format='json')
            self.assertEqual(first.status_code,200,first.data)
            replay=self.api.post('/api/mobile/endorsements/form/',payload,format='json')
            self.assertEqual(replay.data['invitation_id'],first.data['invitation_id'])
            path=f"/api/mobile/instructor/invitations/{first.data['invitation_id']}/sign/"
            signature={'strokes':[[[.1,.2],[.3,.6],[.8,.4]]],'stroke_aspect_ratio':3,'consent':True,'signed_at':timezone.now().isoformat()}
            result=self.api.post(path,signature,format='json')
            self.assertEqual(result.status_code,200,result.data)
            self.assertTrue(result.data['signed'])
            again=self.api.post(path,signature,format='json')
            self.assertEqual(again.data['endorsement']['id'],result.data['endorsement']['id'])
            return result.data['endorsement']['id']
        before=Flight.objects.count();original=invite_and_sign(form_data())
        EndorsementInvitation.objects.filter(user=self.user).update(created_at=timezone.now()-timedelta(minutes=2))
        replacement=invite_and_sign(form_data(original),original)
        self.assertEqual(GroundTrainingRecord.objects.count(),2)
        self.assertEqual(Endorsement.objects.get(pk=replacement).supersedes_id,original)
        self.assertEqual(Flight.objects.count(),before)
        self.assertEqual(str(self.api.get('/api/mobile/ground-training/',{'scope':'issued'}).data['totals']['given']),'1.5')
        self.assertEqual(len(self.api.get(f'/api/mobile/ground-training/{replacement}/').data['previous']),1)

    def test_invalid_month_input_returns_validation_instead_of_server_error(self):
        response=self.api.get('/api/mobile/endorsements/form/',{'kind':'GND'})
        fields={field['name']:field['value'] for field in response.data['fields']}
        fields.update(submission_id=response.data['submission_id'],instructor_end_date='0000-01')
        result=self.api.post('/api/mobile/endorsements/form/',{'kind':'GND','fields':fields,'action':'preview'},format='json')
        self.assertEqual(result.status_code,200,result.data)
        self.assertFalse(result.data['valid'])

    def test_only_live_ground_invitations_request_native_polling(self):
        invitation,_,_=self.ground_invite()
        path='/api/mobile/ground-training/'
        row=self.api.get(path).data['invitations'][0]
        self.assertTrue(row['awaiting_signature'])
        EndorsementInvitation.objects.filter(pk=invitation.pk).update(expires_at=timezone.now()-timedelta(seconds=1))
        row=self.api.get(path).data['invitations'][0]
        self.assertFalse(row['awaiting_signature'])
        self.assertEqual(row['status'],'Invitation Expired')
        self.assertTrue(row['can_edit'])
