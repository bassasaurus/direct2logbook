import re
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import SupportAccessSession
from accounts.support_access import SESSION_KEY
from endorsement.endorsements import sign_endorsement
from endorsement.invitations import require_account_signer


class SupportAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.operator = User.objects.create_superuser('support', 'support@example.invalid', 'test-pass')
        cls.target = User.objects.create_user('pilot', 'pilot@example.invalid', 'test-pass')
        cls.other = User.objects.create_user('other', 'other@example.invalid', 'test-pass')
        cls.staff = User.objects.create_user('staff', 'staff@example.invalid', 'test-pass', is_staff=True)
        cls.inactive = User.objects.create_user('inactive', is_active=False)
        cls.target.profile.free_access = True
        cls.target.profile.save(update_fields=['free_access'])

    def setUp(self):
        self.client.force_login(self.operator)

    def start(self, client=None):
        client = client or self.client
        return client.post(reverse('support_access_start', args=[self.target.pk]),
            {'reason': 'Investigate the reported missing flights.'})

    def test_start_requires_superuser_and_active_non_superuser_target(self):
        for actor in (None, self.target, self.staff):
            client = Client()
            if actor:
                client.force_login(actor)
            for method in ('get', 'post'):
                with self.subTest(actor=actor, method=method):
                    response = getattr(client, method)(reverse('support_access_start', args=[self.target.pk]), {'reason':'Investigate missing flights.'})
                    self.assertEqual(response.status_code, 403)
        for target in (self.operator, self.inactive):
            self.assertEqual(self.client.post(reverse('support_access_start', args=[target.pk]),
                {'reason':'Investigate missing flights.'}).status_code, 404)
        self.assertFalse(SupportAccessSession.objects.exists())

    def test_start_is_confirmed_post_requires_reason_and_csrf(self):
        url = reverse('support_access_start', args=[self.target.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertNotIn('_impersonate', self.client.session)
        self.assertEqual(self.client.post(url, {'reason':' '}).status_code, 200)
        self.assertFalse(SupportAccessSession.objects.exists())
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.operator)
        self.assertEqual(self.start(client).status_code, 403)
        page = client.get(url)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode()).group(1)
        response = client.post(url, {'reason':'Investigate missing flights.',
            'csrfmiddlewaretoken':token})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SupportAccessSession.objects.count(), 1)

    def test_banner_target_isolation_and_audit(self):
        original_session = self.client.session.session_key
        response = self.start()
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)
        audit = SupportAccessSession.objects.get()
        self.assertEqual(audit.administrator, self.operator)
        self.assertEqual(audit.target, self.target)
        self.assertEqual(audit.expires_at - audit.started_at, timedelta(minutes=15))
        self.assertNotEqual(self.client.session.session_key, original_session)
        self.assertNotEqual(audit.session_digest, self.client.session.session_key)
        with patch('flights.rolling_stats.ensure_current_rolling_stats') as refresh:
            page = self.client.get(reverse('home'))
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.wsgi_request.user.pk, self.target.pk)
        refresh.assert_not_called()
        self.assertContains(page, 'Read-Only Support — Viewing as pilot')
        self.assertContains(page, 'Exit Support Access')
        self.assertIn('no-store', page['Cache-Control'])
        self.assertIn('Cookie', page['Vary'])
        profile = self.client.get(reverse('profile'))
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.context['checkout_request'], '')
        self.assertIsNone(audit.ended_at)

    def test_all_write_methods_and_sensitive_get_routes_are_blocked(self):
        self.start()
        paths = [
            reverse('endorsement_sign_here', args=[1]),
            reverse('endorsement_sign_invitation', args=['private-token']),
            reverse('instructor_solo_rescission', args=['private-token']),
            reverse('instructor_solo_rescission_confirm', args=['private-token']),
            reverse('instructor_endorsement_review', args=['private-token']),
            reverse('endorsement_pdf', args=[1]), reverse('endorsement_audit', args=[1]),
            reverse('endorsement_invitation_resend', args=[1]),
            reverse('endorsement_invalidate', args=[1]),
            reverse('endorsement_new'), reverse('account_email'),
            reverse('login_session_token'), '/api/users/', '/api/token-auth/',
            '/admin/', '/media/private-signature.png', '/not-a-reviewed-page/',
        ]
        before = SupportAccessSession.objects.count()
        with patch('endorsement.endorsement_views._signing_response') as signer:
            for path in paths:
                for method in ('get', 'post', 'put', 'patch', 'delete'):
                    with self.subTest(path=path, method=method):
                        self.assertEqual(getattr(self.client, method)(path).status_code, 403)
            signer.assert_not_called()
        for method in ('post', 'put', 'patch', 'delete', 'options'):
            self.assertEqual(getattr(self.client, method)(reverse('profile')).status_code, 403)
        self.assertEqual(SupportAccessSession.objects.count(), before)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.client.get('/impersonate/1/').status_code, 403)

    def test_exit_is_csrf_protected_post_and_restores_original_account(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.operator)
        url = reverse('support_access_start', args=[self.target.pk])
        page = client.get(url)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode()).group(1)
        client.post(url, {'reason':'Investigate missing flights.', 'csrfmiddlewaretoken':token})
        stop = reverse('support_access_stop')
        self.assertEqual(client.get(stop).status_code, 405)
        self.assertEqual(client.post(stop).status_code, 403)
        audit = SupportAccessSession.objects.get()
        audit.refresh_from_db()
        self.assertIsNone(audit.ended_at)
        self.assertEqual(client.post(stop, {'csrfmiddlewaretoken':token}).status_code, 302)
        self.assertNotIn('_impersonate', client.session)
        audit.refresh_from_db()
        self.assertEqual(audit.end_reason, 'stopped')
        self.assertIsNotNone(audit.ended_at)
        response = client.get(reverse('admin:auth_user_changelist'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.wsgi_request.user.pk, self.operator.pk)

    def test_expiry_blocks_action_and_records_termination(self):
        self.start()
        SupportAccessSession.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.client.post(reverse('profile')).status_code, 403)
        self.assertNotIn('_impersonate', self.client.session)
        self.assertEqual(SupportAccessSession.objects.get().end_reason, 'expired')

    def test_expired_get_restores_admin_and_no_package_start_routes_are_exposed(self):
        self.assertEqual(self.client.get('/impersonate/1/').status_code, 404)
        self.start()
        SupportAccessSession.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertRedirects(self.client.get(reverse('home')),
            reverse('admin:auth_user_changelist'), fetch_redirect_response=False)
        self.assertEqual(SupportAccessSession.objects.get().end_reason, 'expired')

    def test_missing_package_start_timestamp_does_not_fall_back_to_admin(self):
        self.start()
        session = self.client.session
        session.pop('_impersonate_start')
        session.save()
        self.assertEqual(self.client.get(reverse('home')).status_code, 403)
        self.assertEqual(SupportAccessSession.objects.get().end_reason, 'access_revoked')

    def test_revocation_and_missing_or_malformed_audit_fail_closed(self):
        for change in ('administrator', 'inactive_administrator', 'target', 'promote_target', 'missing', 'malformed'):
            with self.subTest(change=change):
                get_user_model().objects.filter(pk=self.operator.pk).update(is_superuser=True, is_active=True)
                get_user_model().objects.filter(pk=self.target.pk).update(is_active=True, is_superuser=False)
                self.client.force_login(get_user_model().objects.get(pk=self.operator.pk))
                self.start()
                if change == 'administrator':
                    get_user_model().objects.filter(pk=self.operator.pk).update(is_superuser=False)
                elif change == 'inactive_administrator':
                    get_user_model().objects.filter(pk=self.operator.pk).update(is_active=False)
                elif change == 'target':
                    get_user_model().objects.filter(pk=self.target.pk).update(is_active=False)
                elif change == 'promote_target':
                    get_user_model().objects.filter(pk=self.target.pk).update(is_superuser=True)
                else:
                    session = self.client.session
                    if change == 'missing':
                        session.pop(SESSION_KEY)
                    else:
                        session[SESSION_KEY] = 'not-a-uuid'
                    session.save()
                self.assertEqual(self.client.get(reverse('home')).status_code, 403)
                self.assertNotIn('_impersonate', self.client.session)

    def test_session_cannot_be_copied_or_switched_to_another_target(self):
        self.start()
        second = Client()
        second.force_login(self.operator)
        session = second.session
        session[SESSION_KEY] = self.client.session[SESSION_KEY]
        session['_impersonate'] = self.target.pk
        session['_impersonate_start'] = self.client.session['_impersonate_start']
        session.save()
        self.assertEqual(second.get(reverse('home')).status_code, 403)
        # A failed attempt cannot end the original session's audit record.
        self.assertIsNone(SupportAccessSession.objects.get().ended_at)
        session = self.client.session
        session['_impersonate'] = self.other.pk
        session.save()
        self.assertEqual(self.client.get(reverse('home')).status_code, 403)

    def test_signing_service_rejects_impersonated_actor_before_reading_form(self):
        actor = get_user_model().objects.get(pk=self.target.pk)
        actor.is_impersonate = True
        with self.assertRaisesMessage(ValidationError, 'Signing is unavailable'):
            sign_endorsement(actor, None, None)
        with self.assertRaisesMessage(ValidationError, 'Signing is unavailable'):
            sign_endorsement(self.target, None, None, signing_actor=actor)
        with self.assertRaisesMessage(ValidationError, 'Signing is unavailable'):
            require_account_signer(actor, None)

    def test_admin_audit_is_superuser_only_and_immutable(self):
        self.start()
        self.client.post(reverse('support_access_stop'))
        audit = SupportAccessSession.objects.get()
        model_admin = admin.site._registry[SupportAccessSession]
        for actor, visible in ((self.operator, True), (self.staff, False)):
            request = SimpleNamespace(user=actor)
            self.assertEqual(model_admin.has_view_permission(request), visible)
            self.assertFalse(model_admin.has_add_permission(request))
            self.assertFalse(model_admin.has_change_permission(request, audit))
            self.assertFalse(model_admin.has_delete_permission(request, audit))
        page = self.client.get(reverse('admin:auth_user_change', args=[self.target.pk]))
        self.assertContains(page, 'View as This User (Read Only)')
        page = self.client.get(reverse('admin:accounts_supportaccesssession_change', args=[audit.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, audit.session_digest)
