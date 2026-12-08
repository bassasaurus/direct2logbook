from datetime import date, timedelta
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from . import test_endorsements as fixtures
from .endorsements import EndorsementForm
from .models import Endorsement, EndorsementInvitation, InstructorTestResult, InstructorTestResultEvent
from .instructor_records import instructor_defaults, retention_until
from profile.models import Reminder


@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
 SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()], SIGNATURE_ENCRYPTION_KEY_FILE='')
class InstructorRecordsTests(TestCase):
    def setUp(self):
        fixtures.EndorsementTests.setUp(self)
        self.user.profile.cfi_features_enabled = True
        self.user.profile.save(update_fields=['cfi_features_enabled'])
    payload = fixtures.EndorsementTests.payload
    sign_form = fixtures.EndorsementTests.sign_form

    def cfi_form(self, kind='BFR', **changes):
        data = self.payload()
        data.update(kind=kind, completed_date=self.day.isoformat(), platform='aircraft',
            issuing_instructor=True, instructor_email=self.user.email, pilot_name='Student Example',
            pilot_email='student@example.test', issuer_role='flight_instructor', detail_1='Private Pilot')
        data.update(changes)
        draft = EndorsementForm(data, flight=self.flight, user=self.user, details_only=True)
        self.assertTrue(draft.is_valid(), draft.errors)
        data['expected_body'] = draft.cleaned_data['expected_body']
        form = EndorsementForm(data, flight=self.flight, user=self.user)
        self.assertTrue(form.is_valid(), form.errors)
        return form, data

    def signed(self, kind='BFR'):
        return self.sign_form(*self.cfi_form(kind))[0]

    def test_issue_entry_prefills_only_own_instructor_with_fixed_mode(self):
        self.user.first_name='Indy'; self.user.last_name='Instructor'; self.user.save()
        self.client.force_login(self.user)
        response = self.client.get(reverse('endorsement_new')+'?kind=A36&issuing_instructor=1')
        form = response.context['form']
        self.assertTrue(form['issuing_instructor'].value())
        for key in ('pilot_name','pilot_email','pilot_grade','pilot_certificate'):
            self.assertEqual(form[key].value(), '')
        self.assertEqual(form['instructor_name'].value(), 'Indy Instructor')
        self.assertEqual(form['instructor_email'].value(), self.user.email)
        self.assertNotContains(response, 'I Am the Issuing Instructor')
        self.assertContains(response, 'type="hidden" name="issuing_instructor"')
        html = response.content.decode()
        self.assertLess(html.index('id="id_issuing_instructor"'), html.index('id="endorsement-instructor-heading"'))
        self.assertNotContains(response, '7654321CFI')  # Never borrow a previous student's instructor.

    def test_signed_cfi_record_is_separate_and_does_not_credit_instructor_currency(self):
        item = self.signed()
        self.assertTrue(item.issuing_instructor)
        self.assertTrue(item.signed_data['document']['issuing_instructor'])
        self.assertFalse(Reminder.objects.filter(user=self.user, kind='flight_review').exists())
        self.client.force_login(self.user)
        response = self.client.get(reverse('instructor_records'))
        self.assertEqual([row['endorsement'].pk for row in response.context['cfi_records']], [item.pk])
        self.assertEqual(response.context['endorsements'], [])
        self.assertEqual(response.context['lessons'], [])
        self.assertContains(response, 'Student Example')
        self.assertContains(response, 'Retain Through')
        self.assertEqual(instructor_defaults(self.user)['instructor_certificate'], '')
        self.assertEqual(instructor_defaults(self.other)['instructor_name'], '')
        old = item.encrypted_data
        self.client.get(reverse('training'))
        item.refresh_from_db();self.assertEqual(item.encrypted_data, old)

    def test_claiming_instructor_requires_account_email(self):
        data=self.payload();data.update(issuing_instructor=True)
        form=EndorsementForm(data, flight=self.flight, user=self.user, details_only=True)
        self.assertFalse(form.is_valid())
        self.assertIn('instructor_email',form.errors)

    def test_pending_request_stays_in_cfi_and_preserves_student_on_edit(self):
        form, data = self.cfi_form('A36')
        data['submission_id']=str(form.cleaned_data['submission_id'])
        self.client.force_login(self.user)
        response=self.client.post(reverse('endorsement_new'),data)
        self.assertRedirects(response,reverse('instructor_records'))
        row=EndorsementInvitation.objects.get()
        self.assertTrue(row.issuing_instructor)
        page=self.client.get(reverse('instructor_records'))
        self.assertEqual([r.pk for r in page.context['cfi_pending']], [row.pk])
        self.assertEqual(page.context['pending_invitations'],[])
        edit=self.client.get(reverse('endorsement_invitation_edit',args=[row.pk]))
        self.assertEqual(edit.context['form']['pilot_name'].value(),'Student Example')
        self.assertTrue(edit.context['form']['issuing_instructor'].value())

    def test_result_updates_are_owned_audited_and_leave_signed_record_unchanged(self):
        item=self.signed('A36')
        original=(item.encrypted_data,item.fingerprint,item.request_fingerprint)
        self.client.force_login(self.user)
        url=reverse('instructor_test_result',args=[item.pk])
        response=self.client.post(url,{'outcome':'passed','test_date':self.day.isoformat()})
        self.assertRedirects(response,reverse('instructor_records'))
        result=InstructorTestResult.objects.get(endorsement=item)
        self.assertEqual(result.outcome,'passed')
        self.assertEqual(result.history.count(),1)
        self.client.post(url,{'outcome':'passed','test_date':self.day.isoformat()})
        self.assertEqual(result.history.count(),1)
        self.client.post(url,{'outcome':'failed','test_date':self.day.isoformat()})
        self.assertEqual(list(result.history.values_list('outcome',flat=True)),['failed','passed'])
        item.refresh_from_db()
        self.assertEqual((item.encrypted_data,item.fingerprint,item.request_fingerprint),original)
        self.assertTrue(item.signed_data)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url,{'outcome':'failed','test_date':self.day.isoformat()}).status_code,404)

    def test_result_requires_a_real_past_or_present_test_date_and_test_endorsement(self):
        item=self.signed('A36')
        self.client.force_login(self.user)
        url=reverse('instructor_test_result',args=[item.pk])
        for data in ({'outcome':'passed'}, {'outcome':'failed','test_date':(timezone.localdate()+timedelta(days=1)).isoformat()}, {'outcome':'invented'}):
            self.assertEqual(self.client.post(url,data).status_code,422)
        self.assertFalse(InstructorTestResultEvent.objects.exists())
        bfr=self.signed()
        self.assertEqual(self.client.get(reverse('instructor_test_result',args=[bfr.pk])).status_code,404)

    def test_retention_is_three_calendar_years_and_expiration_does_not_purge_record(self):
        item=self.signed()
        item.created_at=timezone.make_aware(timezone.datetime(2024,2,29))
        self.assertEqual(retention_until(item),date(2027,2,28))
        with patch('django.utils.timezone.now',return_value=timezone.now()+timedelta(days=1500)):
            self.assertTrue(Endorsement.objects.filter(pk=item.pk).exists())

    def test_cfi_correction_requests_stay_with_instructor_records(self):
        from .models import EndorsementCorrectionRequest
        item=self.signed()
        correction=EndorsementCorrectionRequest.objects.create(user=self.user,endorsement=item,reason='Correct the date')
        self.client.force_login(self.user)
        response=self.client.get(reverse('instructor_records'))
        self.assertEqual([row.pk for row in response.context['cfi_corrections']],[correction.pk])
        self.assertEqual(response.context['correction_requests'],[])

    def test_inline_results_use_checkboxes_and_lock_with_different_choices_for_checkrides(self):
        knowledge=self.signed('A36')
        practical=self.signed('A37')
        self.client.force_login(self.user)
        page=self.client.get(reverse('instructor_records'))
        forms={row['endorsement'].pk:row['result_form'] for row in page.context['cfi_records']}
        self.assertNotIn('discontinued',dict(forms[knowledge.pk].fields['outcome'].choices))
        self.assertIn('discontinued',dict(forms[practical.pk].fields['outcome'].choices))
        self.assertContains(page,'data-cfi-result')
        self.assertContains(page,'data-result-lock')
        self.assertContains(page,'type="checkbox" name="outcome"')
        url=reverse('instructor_test_result',args=[knowledge.pk])
        invalid=self.client.post(url,{'outcome':['passed','failed'],'test_date':self.day.isoformat()},HTTP_ACCEPT='application/json')
        self.assertEqual(invalid.status_code,422)
        self.assertIn('outcome',invalid.json()['errors'])
        self.assertEqual(self.client.post(url,{'outcome':'discontinued','test_date':self.day.isoformat()}).status_code,422)
        url=reverse('instructor_test_result',args=[practical.pk])
        response=self.client.post(url,{'outcome':'discontinued','test_date':self.day.isoformat()},HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.json()['saved'])
        self.assertIn('retain_until',response.json())

    def test_pre_solo_knowledge_also_has_inline_pass_fail_results(self):
        item=self.signed('A03')
        self.client.force_login(self.user)
        response=self.client.get(reverse('instructor_records'))
        row=next(row for row in response.context['cfi_records'] if row['endorsement'].pk==item.pk)
        self.assertTrue(row['tracks_test_result'])
        self.assertEqual(set(dict(row['result_form'].fields['outcome'].choices)),{'pending','passed','failed'})
        self.assertContains(response,f'form="cfi-result-{item.pk}"')

    def test_pass_fail_percentages_use_all_completed_owned_results_and_update_when_saved(self):
        from .instructor_records import test_result_summary
        for outcome in ('passed','passed','passed','failed','pending'):
            item=self.signed('A36')
            InstructorTestResult.objects.create(endorsement=item,outcome=outcome,test_date=self.day if outcome!='pending' else None)
        discontinued=self.signed('A37')
        InstructorTestResult.objects.create(endorsement=discontinued,outcome='discontinued',test_date=self.day)
        summary=test_result_summary(self.user)
        self.assertEqual(summary,{'passed':3,'failed':1,'total':4,'passed_percent':'75','failed_percent':'25'})
        self.assertEqual(test_result_summary(self.other)['total'],0)
        self.client.force_login(self.user)
        page=self.client.get(reverse('instructor_records'))
        self.assertContains(page,'75%')
        self.assertNotContains(page,'data-fail-percentage')
        self.assertContains(page,'4 Completed Tests')
        response=self.client.post(reverse('instructor_test_result',args=[discontinued.pk]),
            {'outcome':'passed','test_date':self.day.isoformat()},HTTP_ACCEPT='application/json')
        self.assertEqual(response.json()['test_result_summary']['passed_percent'],'80')
        self.assertEqual(response.json()['test_result_summary']['failed_percent'],'20')

    def test_gold_seal_uses_confirmed_first_attempt_practical_tests_only(self):
        from .instructor_records import gold_seal_progress
        day = date(2026, 11, 30)
        for index in range(10):
            item = self.signed('A37')
            result = InstructorTestResult.objects.create(endorsement=item,
                outcome='passed' if index < 8 else 'failed', test_date=day, first_attempt=True)
            InstructorTestResultEvent.objects.create(record=result, outcome=result.outcome,
                test_date=day, first_attempt=True)
        for kind, first, test_day in [('A36', True, day), ('A37', False, day), ('A37', True, date(2024, 10, 31))]:
            InstructorTestResult.objects.create(endorsement=self.signed(kind), outcome='passed',
                test_date=test_day, first_attempt=first)
        progress = gold_seal_progress(self.user, day)
        self.assertEqual((progress['total'], progress['passed'], progress['passed_percent']), (10, 8, '80'))
        self.assertTrue(progress['performance_met'])
        self.assertEqual(gold_seal_progress(self.other, day)['total'], 0)
        result.outcome='passed'; result.save()
        self.assertEqual(gold_seal_progress(self.user, day)['passed'], 8)  # Retest cannot erase the first failure.
        self.assertFalse(gold_seal_progress(self.user, date(2029, 1, 1))['performance_met'])

    def test_instructor_catalog_links_keep_mode_and_current_account_prefills_after_reload(self):
        self.signed('A36')  # An earlier signed name must not override current account details.
        self.user.first_name = 'Current'
        self.user.last_name = 'Instructor'
        self.user.save(update_fields=['first_name', 'last_name'])
        self.user.profile.instructor_certificate_number = '1234567CFI'
        self.user.profile.save(update_fields=['instructor_certificate_number'])
        self.client.force_login(self.user)
        response = self.client.get(reverse('endorsement_new'), {'issuing_instructor': '1'})
        self.assertContains(response, '?kind=A14&amp;issuing_instructor=1')
        response = self.client.get(reverse('endorsement_new'), {'kind': 'A14', 'issuing_instructor': '1'})
        form = response.context['form']
        self.assertTrue(form['issuing_instructor'].value())
        self.assertEqual(form['instructor_name'].value(), 'Current Instructor')
        self.assertEqual(form['instructor_email'].value(), self.user.email)
        self.assertEqual(form['instructor_certificate'].value(), '1234567CFI')
        for key in ('pilot_name', 'pilot_email', 'pilot_certificate', 'pilot_grade'):
            self.assertEqual(form[key].value(), '')
        student = self.client.get(reverse('endorsement_new'), {'kind': 'A14', 'issuing_instructor': '0'})
        self.assertFalse(student.context['instructor_mode'])
        self.assertEqual(student.context['form']['pilot_name'].value(), 'Current Instructor')

    def test_creation_role_persists_between_catalog_forms_and_reload(self):
        self.client.force_login(self.user)
        catalog = self.client.get(reverse('endorsement_catalog'), {'mode': 'issue'})
        self.assertTrue(catalog.context['instructor_mode'])
        for kind in ('A14', 'A36'):
            response = self.client.get(reverse('endorsement_new'), {'kind': kind})
            self.assertTrue(response.context['instructor_mode'])
            self.assertTrue(response.context['form']['issuing_instructor'].value())
            self.assertContains(response, 'I Am the Instructor')
            self.assertContains(response, '<h4>New Endorsement</h4><hr>', html=True)
            self.assertEqual(response.context['form']['pilot_name'].value(), '')
        self.assertTrue(self.client.get(reverse('endorsement_catalog')).context['instructor_mode'])
        invalid = self.client.post(reverse('endorsement_new'), {'kind': 'A14', 'issuing_instructor': 'True'})
        self.assertEqual(invalid.status_code, 200)
        self.assertTrue(invalid.context['instructor_mode'])
        self.assertTrue(invalid.context['form'].errors)
        self.client.get(reverse('endorsement_catalog'), {'mode': 'request'})
        response = self.client.get(reverse('endorsement_new'), {'kind': 'A14'})
        self.assertFalse(response.context['instructor_mode'])
        self.assertFalse(response.context['form']['issuing_instructor'].value())
        self.user.profile.cfi_features_enabled = False
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        response = self.client.get(reverse('endorsement_catalog'), {'mode': 'issue'})
        self.assertFalse(response.context['instructor_mode'])
        self.assertNotContains(response, 'I Am the Instructor')

    def test_new_endorsement_catalog_breadcrumb_includes_training(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('endorsement_catalog'))
        self.assertEqual(response.context['home_link'], reverse('home'))
        self.assertEqual(response.context['parent_link'], reverse('training'))
        self.assertEqual(response.context['parent_name'], 'Training')
        self.assertEqual(response.context['page_title'], 'New Endorsement')

    def test_role_preference_post_requires_csrf_and_instructor_features(self):
        self.client.force_login(self.user)
        url = reverse('endorsement_creation_role')
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, {'mode': 'issue'}).json()['mode'], 'issue')
        self.assertTrue(self.client.get(reverse('endorsement_catalog')).context['instructor_mode'])
        from django.test import Client
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.user)
        self.assertEqual(strict.post(url, {'mode': 'request'}).status_code, 403)
        self.user.profile.cfi_features_enabled = False
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        self.assertEqual(self.client.post(url, {'mode': 'issue'}).status_code, 403)
        self.assertEqual(self.client.post(url, {'mode': 'invalid'}).status_code, 400)

    def test_faa_guidance_is_above_preview_not_in_instructor_fields(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('endorsement_new'), {'kind': 'A03'})
        content = response.content.decode()
        self.assertEqual(content.count('id="endorsement-guidance"'), 1)
        self.assertLess(content.index('id="endorsement-guidance"'), content.index('id="endorsement-preview"'))
        self.assertGreater(content.index('id="endorsement-guidance"'), content.index('endorsement-preview-column'))

    def test_issue_choice_and_instructor_prefills_require_instructor_features(self):
        self.user.first_name = 'Instructor'
        self.user.last_name = 'Example'
        self.user.save(update_fields=['first_name','last_name'])
        self.client.force_login(self.user)
        page = self.client.get(reverse('endorsement_new'), {'kind':'A14'})
        self.assertNotContains(page, 'I Am the Issuing Instructor')
        self.assertContains(self.client.get(reverse('endorsement_catalog')), 'I Am the Instructor')
        self.assertFalse(page.context['form']['issuing_instructor'].value())
        prefills = page.context['person_prefills']
        self.assertEqual(prefills['instructor']['instructor_name'], 'Instructor Example')
        self.assertEqual(prefills['instructor']['instructor_email'], self.user.email)
        self.assertEqual(prefills['instructor']['pilot_name'], '')
        self.assertEqual(prefills['student']['pilot_name'], 'Instructor Example')
        self.assertEqual(prefills['student']['instructor_name'], '')
        self.user.profile.cfi_features_enabled = False
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        page = self.client.get(reverse('endorsement_new'), {'kind':'A14'})
        self.assertNotContains(page, 'I Am the Issuing Instructor')
        self.assertNotContains(page, 'id="endorsement-person-prefills"')
        self.assertNotContains(self.client.get(reverse('endorsement_catalog')), 'I Am the Instructor')
        self.assertFalse(page.context['form']['issuing_instructor'].value())
        self.assertEqual(page.context['form']['pilot_name'].value(), 'Instructor Example')
        legacy = self.client.get(reverse('endorsement_new'), {'kind':'A14', 'issuing_instructor':'1'})
        self.assertFalse(legacy.context['form']['issuing_instructor'].value())
        self.assertEqual(legacy.context['form']['pilot_name'].value(), 'Instructor Example')

    def test_cfi_entry_prefills_saved_certificate_without_overwriting_pilot_flow(self):
        self.user.profile.instructor_certificate_number = '1234567CFI'
        self.user.profile.save(update_fields=['instructor_certificate_number'])
        self.client.force_login(self.user)
        form = self.client.get(reverse('endorsement_new')+'?kind=A36&issuing_instructor=1').context['form']
        self.assertEqual(form['instructor_certificate'].value(), '1234567CFI')
        self.assertEqual(form['pilot_name'].value(), '')
        student = self.client.get(reverse('endorsement_new')+'?kind=A36&issuing_instructor=0')
        self.assertNotEqual(student.context['form']['instructor_certificate'].value(), '1234567CFI')
        self.assertFalse(student.context['form']['issuing_instructor'].value())
        self.assertNotContains(student, 'I Am the Issuing Instructor')
        self.assertTrue(student.context['form'].instructor_details_pending)

    def test_endorsement_certificate_validation_respects_instructor_role(self):
        form, _ = self.cfi_form('A36', instructor_certificate='1234567 cfi')
        self.assertEqual(form.cleaned_data['instructor_certificate'], '1234567CFI')
        form, _ = self.cfi_form('A36', issuer_role='ground_instructor', instructor_certificate='1234567')
        self.assertEqual(form.cleaned_data['instructor_certificate'], '1234567')
        data = self.payload(); data['instructor_certificate']='1234567890CFI'
        invalid = EndorsementForm(data, flight=self.flight, user=self.user, details_only=True)
        self.assertFalse(invalid.is_valid())
        self.assertIn('instructor_certificate', invalid.errors)

    def test_ground_instructor_entry_prefills_ground_credentials_only_where_allowed(self):
        self.user.profile.instructor_kind = 'ground_instructor'
        self.user.profile.instructor_certificate_number = '1234567'
        self.user.profile.save(update_fields=['instructor_kind','instructor_certificate_number'])
        self.client.force_login(self.user)
        form = self.client.get(reverse('endorsement_new')+'?issuing_instructor=1').context['form']
        self.assertEqual(form['kind'].value(), 'A36')
        self.assertEqual(form['issuer_role'].value(), 'ground_instructor')
        self.assertEqual(form['instructor_certificate'].value(), '1234567')
        flight_only = self.client.get(reverse('endorsement_new')+'?kind=BFR&issuing_instructor=1').context['form']
        self.assertFalse(flight_only['instructor_certificate'].value())

    def create_here(self):
        form, data = self.cfi_form('A36')
        data['signing_method'] = 'here'
        self.client.force_login(self.user)
        with self.settings(LOCAL_ENDORSEMENT_DISABLE_INVITATION_LIMITS=True, DEBUG=True, LOCAL_RESTORE_MODE=True):
            response = self.client.post(reverse('endorsement_new'), data)
        invitation = EndorsementInvitation.objects.get(submission_id=data['submission_id'])
        self.assertRedirects(response, reverse('endorsement_sign_here', args=[invitation.pk]), fetch_redirect_response=False)
        return invitation, data

    def test_sign_here_uses_touchscreen_form_and_authenticated_audit_without_invitation_email(self):
        import json
        from django.core import mail
        invitation, data = self.create_here()
        self.assertTrue(invitation.account_signing)
        self.assertIsNone(invitation.last_sent_at)
        self.assertEqual(len(mail.outbox), 0)
        url = reverse('endorsement_sign_here', args=[invitation.pk])
        self.assertContains(self.client.get(url), 'data-instructor-sign')
        self.assertContains(self.client.get(url), 'Your Instructor Account')
        payload = {'strokes':json.dumps(data['strokes']), 'stroke_aspect_ratio':3, 'consent':'on',
                   'signed_at':timezone.now().isoformat(), 'signing_timezone':'America/Chicago'}
        response = self.client.post(url, payload, HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()['signed'])
        self.assertEqual(response.json()['redirect_url'], reverse('instructor_records'))
        item = Endorsement.objects.get(submission_id=data['submission_id'])
        audit = item.signed_data['signing_audit']
        self.assertEqual(audit['method'], 'authenticated_instructor_account')
        self.assertEqual(audit['account_user_id'], self.user.pk)
        self.assertIsNone(audit['invitation_sent_at'])
        self.assertEqual(self.client.post(url, payload, HTTP_ACCEPT='application/json').status_code, 200)
        self.assertEqual(Endorsement.objects.filter(submission_id=data['submission_id']).count(), 1)

    def test_sign_here_is_account_owned_and_not_a_public_email_link(self):
        from unittest.mock import patch
        with patch('endorsement.invitations.secrets.token_urlsafe', return_value='private-account-test-token'):
            invitation, data = self.create_here()
        public = reverse('endorsement_sign_invitation', args=['private-account-test-token'])
        self.assertEqual(self.client.get(public).status_code, 404)
        url = reverse('endorsement_sign_here', args=[invitation.pk])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.user)
        self.user.profile.cfi_features_enabled = False
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(Endorsement.objects.filter(submission_id=data['submission_id']).exists())

    def test_student_cannot_select_sign_here_and_instructor_tab_is_adjacent(self):
        form, data = self.cfi_form('A36')
        data.update(issuing_instructor=False, signing_method='here')
        self.client.force_login(self.user)
        page = self.client.get(reverse('endorsement_new')+'?kind=A36')
        self.assertContains(page, 'data-instructor-signing-method hidden')
        response = self.client.post(reverse('endorsement_new'), data)
        self.assertContains(response, 'Sign On This Device is available only')
        self.assertFalse(EndorsementInvitation.objects.exists())
        training = self.client.get(reverse('instructor_records'))
        self.assertContains(training, 'href="'+reverse('instructor_records')+'"')
        self.assertContains(training, 'id="given-endorsements-tab"')

    def test_direct_signing_cannot_bypass_account_authentication_at_storage_boundary(self):
        import json
        from django.core.exceptions import ValidationError
        from .invitations import invitation_form
        from .endorsements import sign_endorsement
        invitation, data = self.create_here()
        form = invitation_form(invitation, {'strokes':json.dumps(data['strokes']), 'stroke_aspect_ratio':3,
            'consent':'on','signed_at':timezone.now().isoformat()})
        self.assertTrue(form.is_valid(), form.errors)
        with self.assertRaises(ValidationError):
            sign_endorsement(self.user, None, form, invitation=invitation)
        self.assertFalse(Endorsement.objects.filter(submission_id=data['submission_id']).exists())

    def test_instructor_date_defaults_come_from_settings(self):
        self.client.force_login(self.user)
        for date_type, label in [('Exp.', 'Certificate Expiration'), ('RE', 'Recent Experience')]:
            with self.subTest(date_type=date_type):
                self.user.profile.instructor_date_type = date_type
                self.user.profile.instructor_end_date = date(2028,2,29)
                self.user.profile.save(update_fields=['instructor_date_type','instructor_end_date'])
                response = self.client.get(reverse('endorsement_new')+'?kind=A36&issuing_instructor=1')
                form = response.context['form']
                self.assertEqual(form['instructor_date_type'].value(), date_type)
                self.assertEqual(form['instructor_end_date'].value(), date(2028,2,29))
                self.assertContains(response, f'value="{label}" readonly')
                self.assertContains(response, 'value="Feb 2028" readonly')
                self.assertContains(response, reverse('settings') + '#cfi-features-heading')
                self.assertContains(response, 'Update in Settings')
                # Read-only display controls do not shadow the posted hidden values.
                self.assertContains(response, 'name="instructor_date_type"', count=1)
                self.assertContains(response, 'name="instructor_end_date"', count=1)

    def test_knowledge_and_practical_tests_only_offer_correct_replace(self):
        self.client.force_login(self.user)
        for kind in ('A03','A36','A37'):
            with self.subTest(kind=kind):
                item = self.signed(kind)
                original = (item.encrypted_data, item.fingerprint)
                page = self.client.get(reverse('endorsement_detail', args=[item.pk]))
                self.assertContains(page, 'Correct / Replace')
                self.assertNotContains(page, '>Invalidate Endorsement</a>')
                correct = reverse('endorsement_correct', args=[item.pk])
                standalone = reverse('endorsement_invalidate', args=[item.pk])
                self.assertRedirects(self.client.get(standalone), correct, fetch_redirect_response=False)
                self.assertRedirects(self.client.post(standalone, {'reason':'Wrong test'}), correct, fetch_redirect_response=False)
                self.assertFalse(hasattr(Endorsement.objects.get(pk=item.pk),'invalidation'))
                self.assertContains(self.client.get(correct), 'Correct / Replace')
                blank = self.client.post(correct, {'reason':' '})
                self.assertEqual(blank.status_code,200)
                self.assertFalse(hasattr(Endorsement.objects.get(pk=item.pk),'invalidation'))
                self.assertRedirects(self.client.post(correct, {'reason':'Incorrect test details'}), correct, fetch_redirect_response=False)
                item.refresh_from_db()
                self.assertEqual((item.encrypted_data,item.fingerprint), original)
                self.assertEqual(item.invalidation.reason,'Incorrect test details')
                replacement = self.client.get(correct).context['form']
                self.assertEqual(replacement['supersedes'].value(), item.pk)
                self.assertFalse(Endorsement.objects.filter(supersedes=item).exists())

    def test_instructor_records_have_three_feature_gated_subtabs(self):
        self.client.force_login(self.user)
        for section,label in [('endorsements','Endorsements Given'),('lessons','Flight Lessons Given'),('ground','Ground Training Given')]:
            response=self.client.get(reverse('instructor_records'),{'instructor_section':section})
            self.assertContains(response,label)
            self.assertEqual(response.context['instructor_section'],section)
            self.assertContains(response,f'id="given-{section}"')
        self.user.profile.cfi_features_enabled=False
        self.user.profile.save(update_fields=['cfi_features_enabled'])
        response=self.client.get(reverse('instructor_records'),{'instructor_section':'ground'})
        self.assertEqual(response.status_code,403)
