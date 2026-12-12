"""Ground instruction shares signing security, never flight credit."""
import json
import re
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from .test_async_custody import SigningFixtures
from .endorsements import EndorsementForm
from .models import Endorsement, EndorsementInvitation, GroundTrainingRecord
from .test_delivery_support import send_invitation


class GroundTrainingTests(SigningFixtures):
    def data(self, **changes):
        data = self.payload()
        data.update(kind='GND', flight_index='', completed_date=self.day.isoformat(),
            aircraft_model='', platform='', category='', pilot_certificate='',
            issuer_role='flight_instructor', detail_1='Weather interpretation and cross-country planning', detail_2='1.5')
        data.update(changes)
        return data

    def ground_invite(self, **changes):
        data = self.data(**changes)
        form = EndorsementForm(data, user=self.user, origin='ground', details_only=True)
        self.assertTrue(form.is_valid(), form.errors)
        row = send_invitation(self.user, form, lambda path:'http://testserver'+path)
        path = re.search(r'http://testserver(/training/sign/[^\s]+/)', mail.outbox[-1].body).group(1)
        return row, path, data

    def ground_sign(self, **changes):
        row, path, data = self.ground_invite(**changes)
        signature = {'strokes':json.dumps([[[.1,.2],[.7,.5]]]), 'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(), 'consent':'on'}
        response = Client().post(path, signature)
        self.assertEqual(response.status_code,302, response.content[:2000])
        row.refresh_from_db()
        self.assertIsNotNone(row.endorsement_id)
        return row.endorsement, row, path, signature

    def test_form_and_live_preview_have_ground_fields_without_aircraft_requirements(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('endorsement_new'), {'kind':'GND'})
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Ground Training')
        self.assertContains(response,'Ground Duration')
        self.assertContains(response,'Subjects Covered')
        self.assertNotContains(response,'FAA - A')
        self.assertFalse(response.context['form'].fields['aircraft_model'].required)
        self.assertFalse(response.context['form'].fields['pilot_certificate'].required)
        preview = self.client.post(reverse('endorsement_preview'),json.dumps(self.data()),content_type='application/json')
        self.assertTrue(preview.json()['valid'],preview.json())
        self.assertIn('1.5 hours of ground training',preview.json()['body'])

    def test_validation_duration_subjects_date_and_flight_separation(self):
        for changes, field in [({'detail_2':''},'detail_2'),({'detail_2':'0'},'detail_2'),
                ({'detail_2':'-1'},'detail_2'),({'detail_2':'61'},'detail_2'),
                ({'detail_2':'1.23'},'detail_2'),({'detail_1':''},'detail_1'),
                ({'completed_date':(timezone.localdate()+timedelta(days=1)).isoformat()},'completed_date'),
                ({'flight_index':str(self.flight.pk)},'flight_index')]:
            with self.subTest(changes=changes):
                form=EndorsementForm(self.data(**changes),user=self.user,origin='ground',details_only=True)
                self.assertFalse(form.is_valid())
                self.assertIn(field,form.errors)
        form=EndorsementForm(self.data(issuer_role='ground_instructor',instructor_certificate='1234567',
            instructor_end_date='',instructor_date_type=''),user=self.user,origin='ground',details_only=True)
        self.assertTrue(form.is_valid(),form.errors)

    def test_signing_is_encrypted_locked_and_retry_is_idempotent(self):
        from flights.models import Flight
        before=Flight.objects.count()
        item,row,path,signature=self.ground_sign()
        self.assertIsNone(item.flight_id)
        self.assertIsNone(item.lesson_number)
        self.assertEqual(item.ground_training_record.duration,Decimal('1.5'))
        self.assertNotIn('Weather interpretation',item.encrypted_data)
        self.assertEqual(Flight.objects.count(),before)
        self.assertFalse(item.deliveries.exists())
        signed_page=Client().get(path)
        self.assertContains(signed_page,'Ground Training Signed')
        self.assertNotContains(signed_page,'PDF copies will be emailed')
        self.assertEqual(Client().post(path,signature).status_code,302)
        self.assertEqual(Endorsement.objects.filter(kind='GND').count(),1)
        self.assertEqual(GroundTrainingRecord.objects.count(),1)
        with self.assertRaises(ValidationError):item.save()
        with self.assertRaises(ValidationError):item.ground_training_record.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            GroundTrainingRecord.objects.filter(pk=item.pk).update(duration=0)

    def test_ground_tab_totals_privacy_and_separation(self):
        item,_,_,_=self.ground_sign()
        self.client.force_login(self.user)
        response=self.client.get(reverse('training'),{'tab':'ground'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context['ground_received'],Decimal('1.5'))
        self.assertEqual(response.context['ground_given'],Decimal('0'))
        self.assertEqual(response.context['endorsements'],[])
        self.assertEqual(response.context['lessons'],[])
        self.assertEqual(response.context['cfi_records'],[])
        self.assertContains(response,'id="training-ground"')
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('endorsement_detail',args=[item.pk])).status_code,404)
        self.assertEqual(self.client.get(reverse('training'),{'tab':'ground'}).context['ground_received'],0)

    def test_unsigned_edit_resend_and_signed_replacement_do_not_double_count(self):
        item,_,_,_=self.ground_sign()
        self.client.force_login(self.user)
        response=self.client.get(reverse('endorsement_correct',args=[item.pk]))
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context['form']['kind'].value(),'GND')
        self.assertFalse(hasattr(item,'invalidation'))
        # A replacement stays unsigned until its own instructor signs it.
        EndorsementInvitation.objects.filter(user=self.user).update(created_at=timezone.now()-timedelta(minutes=2))
        replacement,row,path,_=self.ground_sign(submission_id=str(uuid4()),supersedes=str(item.pk),detail_2='2.0')
        item.refresh_from_db()
        self.assertEqual(replacement.supersedes_id,item.pk)
        self.assertTrue(hasattr(item,'invalidation'))
        response=self.client.get(reverse('training'),{'tab':'ground'})
        self.assertEqual(response.context['ground_received'],Decimal('2.0'))
        self.assertEqual(len(response.context['ground_records']),2)
        edit=self.client.get(reverse('endorsement_invitation_edit',args=[row.pk]))
        self.assertRedirects(edit,reverse('endorsement_detail',args=[replacement.pk]),fetch_redirect_response=False)

    def test_instructor_given_hours_are_separate_from_received_and_pdf_works(self):
        from .endorsement_pdf import endorsement_pdf
        self.user.profile.cfi_features_enabled=True
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        item,_,_,_=self.ground_sign(issuing_instructor=True,instructor_email=self.user.email,
            pilot_name='Sample Student',pilot_email='student@example.test')
        self.client.force_login(self.user)
        response=self.client.get(reverse('training'),{'tab':'ground'})
        self.assertEqual(response.context['ground_received'],0)
        self.assertEqual(response.context['ground_given'],Decimal('1.5'))
        self.assertEqual(response.context['ground_records'],[])
        self.assertEqual([r['endorsement'].pk for r in response.context['issued_ground_records']],[item.pk])
        issued=self.client.get(reverse('instructor_records'),{'instructor_section':'ground'})
        self.assertContains(issued,"Ground Training You've Issued")
        self.assertTrue(endorsement_pdf(item).startswith(b'%PDF'))

    def test_sign_here_requires_instructor_mode_and_returns_to_instructor_records(self):
        self.client.force_login(self.user)
        data=self.data(signing_method='here')
        denied=self.client.post(reverse('endorsement_new'),data)
        self.assertEqual(denied.status_code,200)
        self.assertFalse(EndorsementInvitation.objects.exists())
        self.user.profile.cfi_features_enabled=True
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        data=self.data(signing_method='here',issuing_instructor=True,instructor_email=self.user.email,
            pilot_name='Sample Student',pilot_email='student@example.test')
        response=self.client.post(reverse('endorsement_new'),data)
        row=EndorsementInvitation.objects.get()
        self.assertRedirects(response,reverse('endorsement_sign_here',args=[row.pk]),fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox),0)
        self.assertTrue(row.account_signing)
        signature={'strokes':json.dumps([[[.1,.2],[.7,.5]]]),'stroke_aspect_ratio':3,
            'signed_at':timezone.now().isoformat(),'consent':'on'}
        signed=self.client.post(reverse('endorsement_sign_here',args=[row.pk]),signature,HTTP_ACCEPT='application/json')
        self.assertEqual(signed.status_code,200,signed.content)
        self.assertTrue(signed.json()['signed'])
        self.assertEqual(signed.json()['redirect_url'],reverse('instructor_records')+'?instructor_section=ground')
        self.assertEqual(GroundTrainingRecord.objects.count(),1)

    def test_request_changes_edits_unsigned_ground_request_and_resends_without_reupload(self):
        from .correction_requests import request_correction
        row,path,data=self.ground_invite()
        correction=request_correction(None,row,'Please include weight and balance')
        row.refresh_from_db()
        self.assertIsNotNone(row.revoked_at)
        self.client.force_login(self.user)
        edit=self.client.get(reverse('pilot_endorsement_correction',args=[correction.pk]))
        self.assertEqual(edit.status_code,200)
        self.assertEqual(edit.context['form']['kind'].value(),'GND')
        EndorsementInvitation.objects.filter(user=self.user).update(created_at=timezone.now()-timedelta(minutes=2))
        form=edit.context['form']
        revised={name:form[name].value() or '' for name in form.fields}
        revised.update(detail_1='Weather and weight and balance',kind='GND',signing_method='mobile')
        response=self.client.post(reverse('pilot_endorsement_correction',args=[correction.pk]),revised)
        self.assertRedirects(response,reverse('training')+'?tab=ground')
        self.assertEqual(Endorsement.objects.filter(kind='GND').count(),0)
        self.assertEqual(EndorsementInvitation.objects.filter(revoked_at__isnull=True).count(),1)
        new=EndorsementInvitation.objects.exclude(pk=row.pk).get()
        self.assertRedirects(self.client.post(reverse('endorsement_invitation_resend',args=[new.pk])),
            reverse('training')+'?tab=ground')
        correction.refresh_from_db()
        self.assertIsNotNone(correction.resolved_at)

    def test_email_ground_invitation_returns_to_its_pending_list(self):
        self.user.profile.cfi_features_enabled=True
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        self.client.force_login(self.user)
        for issuing in (False,True):
            with self.subTest(issuing=issuing):
                EndorsementInvitation.objects.filter(user=self.user).update(created_at=timezone.now()-timedelta(minutes=2))
                data=self.data(submission_id=str(uuid4()),signing_method='mobile',issuing_instructor=issuing)
                if issuing:
                    data.update(instructor_email=self.user.email,pilot_name='Sample Student',pilot_email='student@example.test')
                sent=self.client.post(reverse('endorsement_new'),data)
                target=reverse('instructor_records')+'?instructor_section=ground#issued-ground-training' if issuing else reverse('training')+'?tab=ground'
                self.assertRedirects(sent,target,fetch_redirect_response=False)
                response=self.client.get(reverse('instructor_records') if issuing else reverse('training'),{'tab':'ground'})
                key='issued_ground_pending' if issuing else 'ground_pending'
                self.assertEqual(len(response.context[key]),1)
                self.assertEqual(response.context[key][0].issuing_instructor,issuing)
        self.assertFalse(Endorsement.objects.exists())

    def test_pdf_addendum_uses_received_current_signed_ground_records(self):
        from io import BytesIO
        from reportlab.platypus import SimpleDocTemplate
        from reportlab.lib.pagesizes import landscape, letter
        from pdf_output.training_rows import ground_training_records, ground_training_addendum
        from .custody import invalidate_signed_record
        item, _, _, _ = self.ground_sign()
        original = (item.encrypted_data, item.fingerprint)
        records = list(ground_training_records(self.user))
        self.assertEqual([row.pk for row in records], [item.pk])
        self.assertFalse(ground_training_records(self.other).exists())
        content = ground_training_addendum(records, 730)
        block = content[-1]._content
        self.assertEqual(block[-1].getPlainText(), 'Ground Training Total: 1.5 hr')
        output = BytesIO()
        SimpleDocTemplate(output, pagesize=landscape(letter)).build(content)
        self.assertTrue(output.getvalue().startswith(b'%PDF-'))
        item.refresh_from_db()
        self.assertEqual((item.encrypted_data, item.fingerprint), original)
        invalidate_signed_record(self.user, item, 'Test previous version')
        self.assertFalse(ground_training_records(self.user).exists())
