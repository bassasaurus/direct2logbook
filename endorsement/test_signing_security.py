"""End-to-end signing, mailbox verification, corrections, recovery and abuse controls."""
import json
import re
import secrets
import uuid
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.management import call_command, CommandError
from django.contrib.auth.hashers import make_password
from django.db import DatabaseError, transaction
from django.test import TestCase, TransactionTestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from .models import Endorsement, EndorsementInvitation, InstructorEmailChallenge
from .encryption import encrypt_payload, decrypt_payload
from .endorsements import EndorsementForm, CONSENT, CONSENT_VERSION, sign_endorsement, capture_request_digest
from .invitations import flight_snapshot, invitation_form, token_digest
from .test_delivery_support import send_invitation
from .verification import details_digest, send_challenge
from . import test_endorsements as fixtures


def prepare_signing(user, form, data):
    """Create genuine persisted proof fixtures, without bypassing production checks."""
    assert form.is_valid(), form.errors
    draft = {name: value.isoformat() if hasattr(value, 'isoformat') else str(value) if name=='submission_id' else value
             for name,value in form.cleaned_data.items()
             if name not in ('signature','strokes','stroke_aspect_ratio','signed_at','consent','verification_id','verification_code')}
    draft.update(flight_index=form.selected_flight.pk, _flight_snapshot=flight_snapshot(form.selected_flight))
    draft['_details_digest'] = details_digest(form)
    invitation = EndorsementInvitation.objects.create(user=user,flight=form.selected_flight,submission_id=form.cleaned_data['submission_id'],
        token_digest=token_digest(secrets.token_urlsafe(32)),encrypted_data=encrypt_payload({'invitation':draft},user.pk),
        expires_at=timezone.now()+timedelta(hours=24))
    challenge = InstructorEmailChallenge.objects.create(user=user,submission_id=form.cleaned_data['submission_id'],
        details_digest=details_digest(form),code_hash=make_password('123456'),expires_at=timezone.now()+timedelta(minutes=10))
    data = {**data, 'verification_id':str(challenge.pk),'verification_code':'123456'}
    signed_form=EndorsementForm(data,flight=form.flight,user=user)
    assert signed_form.is_valid(),signed_form.errors
    return signed_form,invitation,data


KEY = Fernet.generate_key().decode()
@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    SIGNATURE_ENCRYPTION_KEYS=[KEY],SIGNATURE_ENCRYPTION_KEY_FILE='')
class SigningSecurityTests(TestCase):
    setUp = fixtures.EndorsementTests.setUp
    payload = fixtures.EndorsementTests.payload
    sign = fixtures.EndorsementTests.sign
    sign_form = fixtures.EndorsementTests.sign_form

    def invite(self, **changes):
        data=self.payload()
        data.update(flight_index=self.flight.pk,completed_date=self.day.isoformat(),platform='aircraft',category='A',**changes)
        self.client.force_login(self.user)
        # Historical invitations retain their reviewed flight association even
        # though new formal endorsements now start independently in Training.
        form=EndorsementForm(data,flight=self.flight,user=self.user,details_only=True)
        self.assertTrue(form.is_valid(),form.errors)
        send_invitation(self.user,form,lambda path:'http://testserver'+path)
        body=mail.outbox[-1].body
        link=re.search(r'http[^\s]+/training/sign/[^\s]+/',body).group()
        invitation=EndorsementInvitation.objects.latest('pk')
        review=invitation_form(invitation,details_only=True)
        self.assertTrue(review.is_valid(),review.errors)
        return invitation,link.removeprefix('http://testserver'),data

    def code(self, path, client=None):
        # Legacy code proof remains verifiable for already-issued requests.
        invite=EndorsementInvitation.objects.get(token_digest=token_digest(path.rstrip('/').split('/')[-1]))
        review=invitation_form(invite,details_only=True)
        self.assertTrue(review.is_valid(),review.errors)
        with patch('endorsement.verification.secrets.randbelow',return_value=123456):
            challenge=send_challenge(invite.user,review)
        return str(challenge.pk)

    def finish(self,path,challenge,**changes):
        data={'verification_id':challenge,'verification_code':'123456','strokes':json.dumps([[[.1,.2],[.7,.5]]]),
            'stroke_aspect_ratio':3,'signed_at':timezone.now().isoformat(),'consent':'on',**changes}
        return Client().post(path,data,follow=True)

    def test_anonymous_instructor_flow_and_bound_immutable_audit(self):
        invite,path,data=self.invite()
        self.assertFalse(Endorsement.objects.exists())
        self.assertNotIn('training/sign/',invite.encrypted_data)
        self.assertNotIn('instructor@example.test',invite.encrypted_data)
        page=Client().get(path)
        self.assertContains(page,'Linked Training Record')
        self.assertContains(page,'1.5 hours')
        self.assertEqual(page['Referrer-Policy'],'same-origin')
        self.assertIn('no-store',page['Cache-Control'])
        challenge=self.code(path)
        stored=InstructorEmailChallenge.objects.get(pk=challenge)
        self.assertNotEqual(stored.code_hash,'123456')
        response=self.finish(path,challenge,instructor_name='Injected Name',expected_body='Injected wording')
        self.assertContains(response,'Endorsement Signed')
        item=Endorsement.objects.get()
        audit=item.signed_data['signing_audit']
        self.assertEqual(audit['consent_text'],CONSENT)
        self.assertEqual(audit['consent_version'],CONSENT_VERSION)
        self.assertTrue(audit['consent_accepted'])
        self.assertEqual(audit['email'],'instructor@example.test')
        self.assertEqual(audit['training_record']['duration'],'1.5')
        self.assertEqual(audit['invitation_id'],invite.pk)
        self.assertNotIn('123456',json.dumps(audit))
        self.assertIn('server_received_at',audit)
        stored.refresh_from_db();self.assertIsNotNone(stored.consumed_at)
        self.assertContains(self.finish(path,challenge),'Endorsement Signed')
        self.assertEqual(Endorsement.objects.count(),1)
        # Signature fields cannot replace instructor credentials in the invitation.
        self.assertEqual(item.signed_data['document']['instructor_name'],data['instructor_name'])
        with self.assertRaises(DatabaseError),transaction.atomic():
            Endorsement.objects.filter(pk=item.pk).update(encrypted_data='tampered')

    def test_email_link_alone_requires_intent_signature_and_is_consumed_once(self):
        invite,path,_=self.invite()
        page=Client().get(path)
        self.assertNotContains(page,'Email Signing Code')
        self.assertNotContains(page,'name="verification_code"')
        request={'strokes':json.dumps([[[.1,.2],[.7,.5]]]),'stroke_aspect_ratio':3,'signed_at':timezone.now().isoformat(),'consent':'on'}
        no_consent=Client().post(path,{**request,'consent':''})
        self.assertContains(no_consent,'Draw your signature and confirm')
        self.assertFalse(Endorsement.objects.exists())
        self.assertContains(Client().post(path,request,follow=True),'Endorsement Signed')
        row=Endorsement.objects.get();fingerprint=row.fingerprint
        self.assertEqual(row.signed_data['signing_audit']['method'],'email_invitation_link')
        self.assertFalse(InstructorEmailChallenge.objects.exists())
        self.assertContains(Client().post(path,{**request,'strokes':'[]'},follow=True),'Endorsement Signed')
        row.refresh_from_db();self.assertEqual(row.fingerprint,fingerprint)
        self.assertEqual(Endorsement.objects.count(),1)

    def test_signing_keeps_same_origin_csrf_and_still_rejects_opaque_origins(self):
        invite,path,_=self.invite()
        client=Client(enforce_csrf_checks=True)
        page=client.get(path)
        self.assertEqual(page['Referrer-Policy'],'same-origin')
        import re
        token=re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"',page.content.decode()).group(1)
        response=client.post(path,{'csrfmiddlewaretoken':token},HTTP_ORIGIN='http://testserver')
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Draw your signature and confirm')
        self.assertEqual(client.post(path,{'csrfmiddlewaretoken':token},HTTP_ORIGIN='null').status_code,403)
        self.assertFalse(Endorsement.objects.exists())

    def test_no_pilot_api_or_service_can_bypass_instructor_invitation(self):
        data=self.payload()
        response=self.api.post(f'/api/mobile/flights/{self.flight.pk}/endorsements/',data,format='json')
        self.assertEqual(response.status_code,409)
        form=EndorsementForm(data,flight=self.flight,user=self.user)
        self.assertTrue(form.is_valid(),form.errors)
        with self.assertRaisesMessage(ValidationError,'email invitation'):
            sign_endorsement(self.user,self.flight,form)
        self.assertFalse(Endorsement.objects.exists())

    def test_wrong_codes_lock_out_and_failed_attempts_commit(self):
        invite,path,_=self.invite();challenge=self.code(path)
        for _ in range(5):
            self.assertContains(self.finish(path,challenge,verification_code='999999'),'Incorrect email code')
        row=InstructorEmailChallenge.objects.get(pk=challenge)
        self.assertEqual(row.attempts,5)
        self.assertContains(self.finish(path,challenge),'Request a new instructor email code')
        self.assertFalse(Endorsement.objects.exists())

    def test_expired_revoked_unknown_links_and_expired_codes_cannot_sign(self):
        invite,path,_=self.invite();challenge=self.code(path)
        InstructorEmailChallenge.objects.filter(pk=challenge).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertContains(self.finish(path,challenge),'Request a new instructor email code')
        EndorsementInvitation.objects.filter(pk=invite.pk).update(revoked_at=timezone.now())
        self.assertEqual(Client().get(path).status_code,404)
        EndorsementInvitation.objects.filter(pk=invite.pk).update(revoked_at=None,expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(Client().post(path,{'action':'code'}).status_code,404)
        self.assertEqual(Client().get(reverse('endorsement_sign_invitation',args=['invalid-token'])).status_code,404)
        self.assertFalse(Endorsement.objects.exists())

    def test_changed_or_deleted_training_invalidates_invitation(self):
        invite,path,_=self.invite();challenge=self.code(path)
        from flights.models import Flight
        Flight.objects.filter(pk=self.flight.pk).update(duration='2.0')
        self.assertContains(self.finish(path,challenge),'Invitation Needs Review')
        self.assertFalse(Endorsement.objects.exists())
        self.flight.delete()
        self.assertContains(Client().get(path),'Invitation Needs Review')

    def test_send_and_code_rate_limits_idempotent_retry_and_csrf(self):
        invite,path,data=self.invite()
        form=EndorsementForm(data,flight=self.flight,user=self.user,details_only=True)
        self.assertTrue(form.is_valid(),form.errors)
        send_invitation(self.user,form,lambda path:'http://testserver'+path)
        self.assertEqual(len(mail.outbox),1)
        other={**data,'submission_id':str(uuid.uuid4())}
        other['flight_index']=''
        response=self.client.post(reverse('endorsement_new'),other)
        self.assertContains(response,'Wait one minute before sending another invitation')
        self.code(path)
        with self.assertRaisesMessage(ValidationError,'Wait before requesting another code'):self.code(path)
        self.assertEqual(Client(enforce_csrf_checks=True).post(path,{'action':'code'}).status_code,403)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.post(f'/api/mobile/flights/{self.flight.pk}/endorsements/invite/',data,format='json').status_code,404)
        self.client.force_login(self.other)
        self.client.post(reverse('endorsement_invitation_cancel',args=[invite.pk]))
        invite.refresh_from_db();self.assertIsNone(invite.revoked_at)

    def test_failed_mail_retains_unsent_request_and_never_a_false_sent_code(self):
        self.client.force_login(self.user)
        data=self.payload();data.update(flight_index='',completed_date=self.day.isoformat(),platform='aircraft',category='A')
        with patch('endorsement.invitations.send_mail',side_effect=RuntimeError('mail unavailable')):
            response=self.client.post(reverse('endorsement_new'),data)
        self.assertEqual(response.status_code,302)
        invite=EndorsementInvitation.objects.get()
        pending=invite.email_deliveries.get()
        self.assertTrue(pending.failed)
        self.assertIsNone(invite.last_sent_at)
        self.assertEqual(invite.send_count,0)
        from .tasks import deliver_invitation
        deliver_invitation(pending.pk)
        path=re.search(r'http[^\s]+/training/sign/[^\s]+/',mail.outbox[-1].body).group().removeprefix('http://testserver')
        with patch('endorsement.verification.send_mail',return_value=0):
            with self.assertRaisesMessage(ValidationError,'Code could not be emailed'):self.code(path)
        self.assertFalse(InstructorEmailChallenge.objects.exists())
        self.assertFalse(Endorsement.objects.exists())

    def test_cancelled_invitation_retry_does_not_claim_to_send_and_code_resend_keeps_active_id(self):
        invite,path,data=self.invite();challenge=self.code(path)
        before=len(mail.outbox)
        page=Client().post(path,{'action':'code','verification_id':challenge})
        self.assertContains(page,'Draw your signature and confirm')
        self.assertEqual(len(mail.outbox),before)
        EndorsementInvitation.objects.filter(pk=invite.pk).update(revoked_at=timezone.now())
        form=EndorsementForm(data,flight=self.flight,user=self.user,details_only=True)
        self.assertTrue(form.is_valid(),form.errors)
        with self.assertRaisesMessage(ValidationError,'expired or was cancelled'):
            send_invitation(self.user,form,lambda path:'http://testserver'+path)
        self.assertEqual(EndorsementInvitation.objects.count(),1)

    def test_code_bound_to_exact_details_and_account(self):
        data=self.payload();form=EndorsementForm(data,flight=self.flight,user=self.user)
        form,invite,data=prepare_signing(self.user,form,data)
        changed={**data,'instructor_name':'Someone Else'}
        changed_form=EndorsementForm(changed,flight=self.flight,user=self.user)
        self.assertTrue(changed_form.is_valid())
        with self.assertRaisesMessage(ValidationError,'Details changed'):
            sign_endorsement(self.user,self.flight,changed_form,invitation=invite)
        with self.assertRaises(ValidationError):
            sign_endorsement(self.other,self.flight,form,invitation=invite)
        self.assertFalse(Endorsement.objects.exists())

    def test_correction_preserves_original_reverifies_and_exports_audit(self):
        original,_=self.sign()
        original_cipher=original.encrypted_data;original_hash=original.fingerprint
        self.client.force_login(self.user)
        self.client.post(reverse('endorsement_correct',args=[original.pk]), {'reason':'Correct instructor number'})
        page=self.client.get(reverse('endorsement_correct',args=[original.pk]))
        self.assertEqual(page.context['form']['supersedes'].value(),original.pk)
        data=self.payload();data.update(supersedes=original.pk,correction_reason='Correct instructor number',instructor_certificate='9999999CFI')
        form=EndorsementForm(data,flight=self.flight,user=self.user)
        correction,_=self.sign_form(form,data)
        original.refresh_from_db()
        self.assertEqual(original.encrypted_data,original_cipher)
        self.assertEqual(original.fingerprint,original_hash)
        self.assertEqual(correction.supersedes_id,original.pk)
        self.assertEqual(correction.signed_data['signing_audit']['correction_reason'],'Correct instructor number')
        self.assertContains(self.client.get(reverse('endorsement_detail',args=[original.pk])),'Replaced by')
        from .endorsement_pdf import endorsement_pdf
        self.assertIn(b'REPLACED',endorsement_pdf(original))
        audit=self.client.get(reverse('endorsement_audit',args=[correction.pk]))
        self.assertEqual(audit.json()['supersedes_id'],original.pk)
        self.assertFalse(audit.json()['legacy_unverified'])
        self.assertEqual(self.client.get(reverse('endorsement_correct',args=[original.pk])).status_code,302)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('endorsement_audit',args=[original.pk])).status_code,404)
        self.assertEqual(self.client.get(reverse('endorsement_correct',args=[original.pk])).status_code,404)

    def test_correction_cannot_replace_the_original_instructors_verified_mailbox(self):
        original,_=self.sign()
        data=self.payload();data.update(supersedes=original.pk,correction_reason='Changed details',instructor_email='someoneelse@example.test')
        form=EndorsementForm(data,flight=self.flight,user=self.user,details_only=True)
        self.assertFalse(form.is_valid())
        self.assertIn('instructor_email',form.errors)
        self.assertFalse(Endorsement.objects.filter(supersedes=original).exists())

    def test_correcting_completion_date_removes_superseded_currency_credit(self):
        original,_=self.sign()
        corrected=self.day-timedelta(days=20)
        data=self.payload();data.update(supersedes=original.pk,correction_reason='Correct completion date',
            completed_date=corrected.isoformat(),platform='aircraft',category='A',flight_index=self.flight.pk)
        from .endorsements import endorsement_text
        data['expected_body']=endorsement_text(data)
        form=EndorsementForm(data,flight=self.flight,user=self.user)
        item,_=self.sign_form(form,data)
        from profile.models import Reminder
        self.assertEqual(Reminder.objects.get(user=self.user,kind='flight_review').last_qualifying_date,corrected)
        self.assertEqual(item.completed_date,corrected)

    def test_recovery_verifies_rotated_historical_keys_pdfs_without_writing(self):
        item,_=self.sign();before=item.encrypted_data
        signature=self.user.profile;signature.set_signature_strokes([[[.1,.2],[.7,.5]]]);signature.save(update_fields=['encrypted_signature'])
        new_key=Fernet.generate_key().decode()
        with TemporaryDirectory() as directory:
            backup=Path(directory)/'restored.key';backup.write_text(new_key+'\n'+KEY+'\n');backup.chmod(0o600)
            output=StringIO()
            call_command('verify_signature_recovery',key_file=str(backup),stdout=output)
            self.assertIn('1 encrypted signatures and 1 endorsements',output.getvalue())
            self.assertNotIn(KEY,output.getvalue())
            item.refresh_from_db();self.assertEqual(item.encrypted_data,before)
            backup.write_text(new_key)
            with self.assertRaises(CommandError):call_command('verify_signature_recovery',key_file=str(backup),stdout=StringIO())
            backup.chmod(0o644)
            with self.assertRaises(CommandError):call_command('verify_signature_recovery',key_file=str(backup),stdout=StringIO())


@override_settings(SECURE_SSL_REDIRECT=False,EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',SIGNATURE_ENCRYPTION_KEYS=[KEY],SIGNATURE_ENCRYPTION_KEY_FILE='')
class ConcurrentSigningTests(TransactionTestCase):
    setUp = fixtures.EndorsementTests.setUp
    payload = fixtures.EndorsementTests.payload

    def test_simultaneous_retries_create_one_record_and_consume_one_code(self):
        from concurrent.futures import ThreadPoolExecutor
        from django.db import close_old_connections
        from threading import Barrier
        data=self.payload();form=EndorsementForm(data,flight=self.flight,user=self.user)
        form,invitation,data=prepare_signing(self.user,form,data)
        barrier=Barrier(2)
        def sign():
            close_old_connections()
            try:
                from django.contrib.auth import get_user_model
                from flights.models import Flight
                user=get_user_model().objects.get(pk=self.user.pk)
                flight=Flight.objects.select_related('aircraft_type','user').get(pk=self.flight.pk)
                local=EndorsementForm(data,flight=flight,user=user)
                assert local.is_valid(),local.errors
                barrier.wait(timeout=10)
                return sign_endorsement(user,flight,local,invitation=invitation).pk
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as workers:
            ids=list(workers.map(lambda _:sign(),range(2)))
        self.assertEqual(ids[0],ids[1])
        self.assertEqual(Endorsement.objects.count(),1)
        self.assertEqual(InstructorEmailChallenge.objects.filter(consumed_at__isnull=False).count(),1)
        self.assertEqual(Endorsement.objects.get().deliveries.count(),2)
