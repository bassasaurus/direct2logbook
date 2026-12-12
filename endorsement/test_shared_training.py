"""One signed document, separate participant views, no access to another user's logbook."""
import json
from datetime import timedelta
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from allauth.account.models import EmailAddress
from .test_async_custody import SigningFixtures
from .models import Endorsement, EndorsementInvitation
from .endorsements import EndorsementForm, sign_endorsement
from .invitations import invitation_form
from .test_delivery_support import send_invitation


class SharedTrainingTests(SigningFixtures):
    def enable(self,user):
        user.profile.cfi_features_enabled=True
        user.profile.instructor_certificate_number='7654321CFI'
        user.profile.instructor_end_date=self.day+timedelta(days=365)
        user.profile.save()

    def invite_record(self,kind,issuing=False,verified=True):
        self.enable(self.user);self.enable(self.other)
        self.other.email='counterpart@example.test';self.other.save(update_fields=['email'])
        counterpart=self.other
        if verified:
            EmailAddress.objects.get_or_create(user=counterpart,email=counterpart.email,defaults={'verified':True})
        data=self.payload()
        data.update(kind=kind,issuing_instructor=issuing,issuer_role='flight_instructor',detail_1='Weather and navigation',
            detail_2='1.5' if kind=='GND' else '',completed_date=self.day.isoformat(),
            instructor_email=self.user.email if issuing else counterpart.email,
            pilot_email=counterpart.email if issuing else self.user.email,
            instructor_name='Sample Instructor',pilot_name='Sample Student',
            flight_index=self.flight.pk if kind=='LES' else '',aircraft_model='' if kind=='GND' else str(self.flight.aircraft_type))
        form=EndorsementForm(data,user=self.user,flight=self.flight if kind=='LES' else None,
            origin='ground' if kind=='GND' else 'flight' if kind=='LES' else 'training',details_only=True)
        self.assertTrue(form.is_valid(),form.errors)
        row=send_invitation(self.user,form,lambda path:'http://testserver'+path)
        return row

    def finish(self,row,actor=None):
        data={'strokes':json.dumps([[[.1,.2],[.7,.5]]]),'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'consent':'on'}
        form=invitation_form(row,data)
        self.assertTrue(form.is_valid(),form.errors)
        item=sign_endorsement(self.user,None,form,invitation=row,signing_actor=actor)
        return item,form

    def received_ids(self,user,kind):
        self.api.force_authenticate(user)
        path,key=('/api/mobile/ground-training/','records') if kind=='GND' else ('/api/mobile/lessons/','lessons') if kind=='LES' else ('/api/mobile/endorsements/','endorsements')
        response=self.api.get(path)
        self.assertEqual(response.status_code,200,response.data)
        return [r['id'] for r in response.data[key]]

    def issued_ids(self,user,kind):
        self.api.force_authenticate(user)
        path,params,key=('/api/mobile/ground-training/',{'scope':'issued'},'records') if kind=='GND' else ('/api/mobile/instructor/',{'section':'lessons'},'lessons') if kind=='LES' else ('/api/mobile/instructor/',{},'endorsements')
        response=self.api.get(path,params)
        self.assertEqual(response.status_code,200,response.data)
        return [r['id'] for r in response.data[key]]

    def test_both_users_student_initiated_all_training_types_share_one_record(self):
        for kind in ('BFR','GND','LES'):
            with self.subTest(kind=kind):
                EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
                row=self.invite_record(kind)
                self.assertEqual(row.instructor_user_id,self.other.pk)
                self.api.force_authenticate(self.other)
                review=self.api.get(f'/api/mobile/instructor/invitations/{row.pk}/sign/')
                self.assertEqual(review.status_code,200,review.data)
                item,form=self.finish(row,self.other)
                self.assertEqual(item.student_user_id,self.user.pk)
                self.assertEqual(item.instructor_user_id,self.other.pk)
                self.assertEqual(item.signed_data['signing_audit']['account_user_id'],self.other.pk)
                self.assertEqual(sign_endorsement(self.user,None,form,invitation=row,signing_actor=self.other).pk,item.pk)
                self.assertIn(item.pk,self.received_ids(self.user,kind))
                self.assertIn(item.pk,self.issued_ids(self.other,kind))
                self.assertNotIn(item.pk,self.received_ids(self.other,kind))
                self.assertNotIn(item.pk,self.issued_ids(self.user,kind))
                self.assertEqual(Endorsement.objects.filter(submission_id=item.submission_id).count(),1)
                self.client.force_login(self.other)
                self.assertEqual(self.client.get(reverse('endorsement_detail',args=[item.pk])).status_code,200)
                self.assertEqual(self.client.get(reverse('endorsement_pdf',args=[item.pk])).status_code,200)
                self.api.force_authenticate(self.other)
                self.assertEqual(self.api.get(f'/api/flights/{self.flight.pk}/').status_code,404)

    def test_both_users_instructor_initiated_is_received_by_verified_student(self):
        row=self.invite_record('GND',issuing=True)
        item,_=self.finish(row,self.user)
        self.assertIn(item.pk,self.issued_ids(self.user,'GND'))
        self.assertIn(item.pk,self.received_ids(self.other,'GND'))
        self.assertEqual(str(self.api.get('/api/mobile/ground-training/').data['totals']['received']),'1.5')
        self.assertFalse(item.deliveries.exists())

    def test_nonuser_student_receives_copy_without_creating_an_account(self):
        row=self.invite_record('GND',issuing=True,verified=False)
        item,_=self.finish(row,self.user)
        self.assertIsNone(item.student_user_id)
        self.assertEqual(list(item.deliveries.values_list('recipient',flat=True)),['pilot'])
        self.assertNotIn(item.pk,self.received_ids(self.other,'GND'))
        from .tasks import deliver_endorsement
        from django.core import mail
        before=len(mail.outbox)
        deliver_endorsement(item.pk)
        deliver_endorsement(item.pk)
        self.assertEqual(len(mail.outbox),before+1)
        self.assertEqual(mail.outbox[-1].to,[self.other.email])
        self.assertTrue(mail.outbox[-1].attachments)

    def test_nonuser_instructor_can_sign_email_link_but_has_no_account_access(self):
        row=self.invite_record('GND',verified=False)
        item,_=self.finish(row)
        self.assertIsNone(item.instructor_user_id)
        self.assertIn(item.pk,self.received_ids(self.user,'GND'))
        self.assertNotIn(item.pk,self.issued_ids(self.other,'GND'))

    def test_wrong_account_and_student_cannot_apply_instructor_signature(self):
        row=self.invite_record('GND')
        self.api.force_authenticate(self.user)
        self.assertEqual(self.api.get(f'/api/mobile/instructor/invitations/{row.pk}/sign/').status_code,404)
        with self.assertRaises(ValidationError): self.finish(row,self.user)
        self.assertFalse(Endorsement.objects.exists())
        stranger=User.objects.create_user(username='unrelated',email='unrelated@example.test')
        self.enable(stranger)
        self.api.force_authenticate(stranger)
        self.assertEqual(self.api.get(f'/api/mobile/instructor/invitations/{row.pk}/sign/').status_code,404)

    def test_signed_shared_record_survives_originating_account_deletion(self):
        row=self.invite_record('BFR')
        item,_=self.finish(row,self.other)
        original=item.signed_data
        fingerprint=item.fingerprint
        self.user.delete()
        item.refresh_from_db()
        self.assertIsNone(item.user_id)
        self.assertEqual(item.signed_data,original)
        self.assertEqual(item.fingerprint,fingerprint)
        self.assertIn(item.pk,self.issued_ids(self.other,'BFR'))

    def test_verifying_an_email_later_links_existing_signed_document_once(self):
        from .participants import reconcile_account
        row=self.invite_record('GND',issuing=True,verified=False)
        item,_=self.finish(row,self.user)
        original=item.encrypted_data,item.fingerprint
        EmailAddress.objects.create(user=self.other,email=self.other.email,verified=True)
        self.assertGreater(reconcile_account(self.other),0)
        self.assertEqual(reconcile_account(self.other),0)
        item.refresh_from_db()
        self.assertEqual((item.encrypted_data,item.fingerprint),original)
        self.assertIn(item.pk,self.received_ids(self.other,'GND'))

    def test_database_still_rejects_signed_payload_changes_and_participant_reassignment(self):
        from django.db import DatabaseError,transaction,connection
        if connection.vendor!='postgresql': self.skipTest('PostgreSQL immutable-record trigger')
        row=self.invite_record('GND')
        item,_=self.finish(row,self.other)
        for values in ({'fingerprint':'0'*64},{'encrypted_data':'changed'},{'instructor_user_id':self.user.pk},{'encryption_owner_id':self.other.pk}):
            with self.subTest(values=list(values)):
                with self.assertRaises(DatabaseError),transaction.atomic():
                    Endorsement.objects.filter(pk=item.pk).update(**values)

    def test_nonuser_instructor_can_download_only_through_the_private_signing_link(self):
        import re
        from django.core import mail
        from django.test import Client
        row=self.invite_record('GND',verified=False)
        path=re.search(r'http://testserver(/training/sign/[^\s]+/)',mail.outbox[-1].body).group(1)
        item,_=self.finish(row)
        response=Client().get(path,{'download':'pdf'})
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.content.startswith(b'%PDF'))
        self.assertEqual(Client().get(reverse('endorsement_pdf',args=[item.pk])).status_code,302)

    def test_instructor_only_flight_and_formal_records_do_not_create_student_accounts(self):
        for kind in ('BFR','LES'):
            with self.subTest(kind=kind):
                EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
                before=User.objects.count()
                row=self.invite_record(kind,issuing=True,verified=False)
                dual_before=self.flight.dual
                item,_=self.finish(row,self.user)
                self.assertIsNone(item.student_user_id)
                self.assertEqual(User.objects.count(),before)
                self.assertIn(item.pk,self.issued_ids(self.user,kind))
                if kind=='LES':
                    self.flight.refresh_from_db()
                    self.assertEqual(self.flight.dual,dual_before)

    def test_web_instructor_signing_student_requests_redirects_to_each_given_tab(self):
        for kind,section in [('BFR',''),('GND','?instructor_section=ground'),('LES','?instructor_section=lessons')]:
            with self.subTest(kind=kind):
                EndorsementInvitation.objects.update(created_at=timezone.now()-timedelta(minutes=2))
                row=self.invite_record(kind)
                self.client.force_login(self.other)
                response=self.client.post(reverse('endorsement_sign_here',args=[row.pk]),
                    {'strokes':json.dumps([[[.1,.2],[.7,.5]]]),'stroke_aspect_ratio':3,
                     'signed_at':timezone.now().isoformat(),'consent':'on'},HTTP_ACCEPT='application/json')
                self.assertEqual(response.status_code,200,response.content[:1000])
                self.assertTrue(response.json()['signed'])
                self.assertEqual(response.json()['redirect_url'],reverse('instructor_records')+section)
                receipt=self.client.get(reverse('endorsement_invitation_status'),{'id':[row.pk]})
                self.assertEqual(receipt.json()['invitations'][0]['state'],'signed')

    def test_student_receives_initiated_and_signed_notices_without_duplicate_lesson_copies(self):
        from django.core import mail
        from .models import TrainingNotification
        from .tasks import deliver_training_notice
        row=self.invite_record('GND',issuing=True)
        initiated=TrainingNotification.objects.get(invitation=row,event='initiated')
        before=len(mail.outbox)
        deliver_training_notice(initiated.pk);deliver_training_notice(initiated.pk)
        self.assertEqual(len(mail.outbox),before+1)
        self.assertIn('has prepared',mail.outbox[-1].body)
        self.assertEqual(mail.outbox[-1].to,[self.other.email])
        item,_=self.finish(row,self.user)
        signed=TrainingNotification.objects.get(endorsement=item,event='signed')
        deliver_training_notice(signed.pk);deliver_training_notice(signed.pk)
        self.assertEqual(len(mail.outbox),before+2)
        self.assertIn('has signed',mail.outbox[-1].body)
        self.assertEqual(mail.outbox[-1].attachments,[])
        self.assertFalse(item.deliveries.exists())
        self.assertEqual(TrainingNotification.objects.filter(event='signed',endorsement=item).count(),1)

    def test_student_requested_lesson_notifies_student_only_when_signed(self):
        from .models import TrainingNotification
        row=self.invite_record('GND')
        self.assertFalse(TrainingNotification.objects.filter(invitation=row).exists())
        item,_=self.finish(row,self.other)
        self.assertTrue(TrainingNotification.objects.filter(endorsement=item,event='signed').exists())

    def test_notification_failure_is_retained_for_retry(self):
        from unittest.mock import patch
        from .models import TrainingNotification
        from .tasks import deliver_training_notice
        row=self.invite_record('GND',issuing=True)
        notice=TrainingNotification.objects.get(invitation=row)
        with patch('endorsement.tasks.EmailMessage.send',return_value=0),patch.object(deliver_training_notice,'retry',side_effect=RuntimeError('retry queued')):
            with self.assertRaises(RuntimeError): deliver_training_notice(notice.pk)
        notice.refresh_from_db()
        self.assertTrue(notice.failed)
        self.assertIsNone(notice.sent_at)
        self.assertEqual(notice.attempts,1)
        deliver_training_notice(notice.pk)
        notice.refresh_from_db()
        self.assertIsNotNone(notice.sent_at)
        self.assertFalse(notice.failed)

    def test_reused_email_does_not_claim_a_deleted_students_training(self):
        from .participants import reconcile_account
        row=self.invite_record('GND',issuing=True)
        item,_=self.finish(row,self.user)
        email=self.other.email
        self.other.delete()
        item.refresh_from_db()
        self.assertIsNone(item.student_user_id)
        self.assertTrue(item.student_linked)
        replacement=User.objects.create_user(username='new-email-owner',email=email)
        EmailAddress.objects.create(user=replacement,email=email,verified=True)
        self.assertEqual(reconcile_account(replacement),0)
        self.assertNotIn(item.pk,self.received_ids(replacement,'GND'))
