"""Neutral creation, recipient-owned credentials, and account signing permissions."""
from django.test import Client
from django.core.exceptions import ValidationError
from . import test_training_release_checks as release_checks
from .endorsements import EndorsementForm
from .invitations import invitation_form
from .test_delivery_support import send_invitation
from .instructor_details import complete_details, pending, SIGNER_FIELDS
from .models import Endorsement


from .test_async_custody import SigningFixtures


class RequestIssueWorkflowTests(SigningFixtures):
    enable = release_checks.TrainingReleaseChecks.enable
    drawing = release_checks.TrainingReleaseChecks.drawing
    # Keep this class's focused tests separate from the inherited release checks.
    def requested(self):
        self.other.email="instructor@example.test";self.other.save(update_fields=["email"])
        self.enable(self.other)
        data=self.payload()
        data.update(kind='BFR',flight_index='',completed_date=self.day.isoformat(),platform='aircraft',
                    instructor_details_pending=True,instructor_name='',instructor_certificate='',
                    instructor_end_date='',instructor_date_type='',instructor_email=self.other.email)
        form=EndorsementForm(data,user=self.user,details_only=True,origin='training')
        self.assertTrue(form.is_valid(),form.errors)
        row=send_invitation(self.user,form,lambda path:'http://testserver'+path)
        from django.core import mail
        import re
        path=re.search(r'http[^\s]+/training/sign/[^\s]+/',mail.outbox[-1].body).group().removeprefix('http://testserver')
        credentials={key:self.payload().get(key,'') for key in SIGNER_FIELDS}
        credentials['instructor_name']='Recipient Instructor'
        return row,path,credentials

    def test_recipient_completes_credentials_then_reviews_and_signs_once(self):
        row,path,credentials=self.requested()
        client=Client()
        self.assertContains(client.get(path),'Instructor Details')
        self.assertFalse(invitation_form(row,self.drawing()).is_valid())
        response=client.post(path,credentials)
        self.assertEqual(response.status_code,302)
        row.refresh_from_db();self.assertFalse(pending(row))
        review=invitation_form(row,details_only=True)
        self.assertTrue(review.is_valid(),review.errors)
        self.assertContains(client.get(path),'Recipient Instructor')
        self.assertNotContains(client.get(path),'name="instructor_certificate"')
        self.assertTrue(client.post(path,self.request_data(),HTTP_ACCEPT='application/json').json()['signed'])
        self.assertTrue(client.post(path,self.request_data(),HTTP_ACCEPT='application/json').json()['signed'])
        self.assertEqual(Endorsement.objects.count(),1)
        self.assertEqual(Endorsement.objects.get().signed_data['document']['instructor_name'],'Recipient Instructor')

    def request_data(self):
        import json
        return {**self.drawing(),'strokes':json.dumps(self.drawing()['strokes']),'consent':'on'}

    def test_completion_rejects_training_edits_missing_credentials_and_later_rewrites(self):
        row,_,credentials=self.requested()
        with self.assertRaises(ValidationError):complete_details(row,{**credentials,'pilot_name':'Changed'})
        with self.assertRaises(ValidationError):complete_details(row,{**credentials,'instructor_certificate':''})
        self.assertTrue(pending(row))
        complete_details(row,credentials)
        complete_details(row,credentials)  # Lost-response retry is safe.
        with self.assertRaises(ValidationError):complete_details(row,{**credentials,'instructor_name':'Changed'})
        self.assertFalse(Endorsement.objects.exists())

    def test_neutral_entry_has_modes_and_instructor_records_has_no_creation_shortcut(self):
        self.enable(self.user);self.client.force_login(self.user)
        self.assertContains(self.client.get('/training/endorsements/'),'I Am the Student')
        self.assertContains(self.client.get('/training/endorsements/'),'I Am the Instructor')
        self.assertNotContains(self.client.get('/training/instructor/'),'New Endorsement')
        self.assertNotContains(self.client.get('/training/endorsements/add/?kind=A36'),'I Am the Issuing Instructor')
        self.user.profile.cfi_features_enabled=False;self.user.profile.save()
        self.assertNotContains(self.client.get('/training/endorsements/'),'I Am the Instructor')

    def test_native_recipient_can_prepare_only_with_enabled_instructor_features(self):
        from allauth.account.models import EmailAddress
        from .participants import reconcile_account
        row,_,credentials=self.requested()
        EmailAddress.objects.create(user=self.other,email=self.other.email,verified=True)
        reconcile_account(self.other)
        self.api.force_authenticate(self.other)
        path=f'/api/mobile/instructor/invitations/{row.pk}/sign/'
        self.other.profile.cfi_features_enabled=False;self.other.profile.save()
        self.assertEqual(self.api.get(path).status_code,403)
        self.assertEqual(self.api.post(path,{'action':'instructor_details','fields':credentials},format='json').status_code,403)
        self.enable(self.other)
        review=self.api.get(path)
        self.assertTrue(review.data['needs_instructor_details'])
        self.assertTrue(next(field for field in review.data['fields'] if field['name']=='instructor_certificate')['required'])
        self.assertEqual(self.api.post(path,self.drawing(),format='json').status_code,400)
        prepared=self.api.post(path,{'action':'instructor_details','fields':credentials},format='json')
        self.assertEqual(prepared.status_code,200,prepared.data)
        self.assertNotIn('needs_instructor_details',prepared.data)
        signed=self.api.post(path,self.drawing(),format='json')
        self.assertEqual(signed.status_code,200,signed.data)
        self.assertTrue(signed.data['signed'])
        self.assertEqual(Endorsement.objects.count(),1)

    def test_interrupted_credential_confirmation_and_signature_retries_reuse_one_record(self):
        from allauth.account.models import EmailAddress
        from .participants import reconcile_account
        from .models import EndorsementInvitation, EndorsementDelivery
        row,_,credentials=self.requested()
        EmailAddress.objects.create(user=self.other,email=self.other.email,verified=True)
        reconcile_account(self.other)
        self.api.force_authenticate(self.other)
        path=f'/api/mobile/instructor/invitations/{row.pk}/sign/'
        # Process the first response, but let the client act as if it was lost.
        self.api.post(path,{'action':'instructor_details','fields':credentials},format='json')
        retried=self.api.post(path,{'action':'instructor_details','fields':credentials},format='json')
        self.assertEqual(retried.status_code,200,retried.data)
        self.assertFalse(retried.data['signed'])
        changed=self.api.post(path,{'action':'instructor_details','fields':{**credentials,'instructor_name':'Different Person'}},format='json')
        self.assertEqual(changed.status_code,400)
        drawing=self.drawing()
        self.api.post(path,drawing,format='json')
        retried=self.api.post(path,drawing,format='json')
        self.assertEqual(retried.status_code,200,retried.data)
        self.assertTrue(retried.data['signed'])
        self.assertEqual(EndorsementInvitation.objects.count(),1)
        self.assertEqual(Endorsement.objects.count(),1)
        self.assertEqual(EndorsementDelivery.objects.count(),2)
        record=Endorsement.objects.get()
        self.assertEqual(retried.data['endorsement']['id'],record.pk)
        self.assertEqual(record.student_user_id,self.user.pk)
        self.assertEqual(record.instructor_user_id,self.other.pk)
