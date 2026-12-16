"""Every project model is inspectable; workflow records cannot be mutated in Admin."""
from pathlib import Path
import uuid
from cryptography.fernet import Fernet
from django.apps import apps
from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from operations.admin_utils import ReadOnlyRecordAdmin


def project_apps():
    root = Path(settings.BASE_DIR).resolve()
    return [app for app in apps.get_app_configs() if Path(app.path).resolve().parent == root]


class AdminRegistryTests(SimpleTestCase):
    def test_all_project_apps_are_installed(self):
        root = Path(settings.BASE_DIR)
        discovered = {path.parent.name for path in root.glob('*/apps.py')}
        self.assertTrue(discovered)
        self.assertTrue(discovered.issubset({app.name for app in apps.get_app_configs()}))

    def test_all_project_models_are_registered(self):
        models = [model for app in project_apps() for model in app.get_models()]
        self.assertTrue(models)
        self.assertEqual([model._meta.label for model in models if not admin.site.is_registered(model)], [])

    def test_workflow_records_are_read_only_and_hide_credentials(self):
        for model, view in admin.site._registry.items():
            if not isinstance(view, ReadOnlyRecordAdmin):
                continue
            with self.subTest(model=model._meta.label):
                self.assertFalse(view.has_add_permission(None))
                self.assertFalse(view.has_change_permission(None))
                self.assertFalse(view.has_delete_permission(None))
                if model._meta.label == 'api.DeviceSession':
                    self.assertEqual(view.actions, ('revoke_sessions',))
                    self.assertEqual(view.revoke_sessions.allowed_permissions, ['revoke'])
                elif model._meta.label == 'api.AndroidBetaDelivery':
                    self.assertEqual(view.actions, ('retry_unsent',))
                    self.assertEqual(view.retry_unsent.allowed_permissions, ['retry'])
                else:
                    self.assertIsNone(view.actions)
                fields = view.get_readonly_fields(None)
                model_fields = {field.name for field in model._meta.fields}
                for secret in ('encrypted_data', 'token_digest', 'code_hash', 'auth_hash'):
                    self.assertNotIn(secret, fields)
                    if secret in model_fields:
                        self.assertIn(secret, view.exclude)


    def test_beta_delivery_retry_is_only_available_to_active_superusers(self):
        from types import SimpleNamespace
        from django.test import RequestFactory
        from api.models import AndroidBetaDelivery
        view = admin.site._registry[AndroidBetaDelivery]
        request = RequestFactory().get('/admin/')
        for active, superuser, expected in [(True, False, False), (False, True, False), (True, True, True)]:
            request.user = SimpleNamespace(is_active=active, is_superuser=superuser)
            with self.subTest(active=active, superuser=superuser):
                self.assertEqual(view.has_retry_permission(request), expected)
                self.assertEqual('retry_unsent' in view.get_actions(request), expected)


@override_settings(SECURE_SSL_REDIRECT=False, SIGNATURE_ENCRYPTION_KEYS=[Fernet.generate_key().decode()],
                   SIGNATURE_ENCRYPTION_KEY_FILE='')
class AdminPageTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('admin-test', 'admin@example.com', 'test-password')
        self.client.force_login(self.user)

    def test_profile_signature_is_readonly_and_never_rendered_in_admin(self):
        from profile.models import Profile
        from django.test import RequestFactory
        profile = self.user.profile
        profile.set_signature_strokes([[[.1,.2],[.5,.8]]])
        profile.save(update_fields=['encrypted_signature'])
        from unittest.mock import PropertyMock, patch
        with patch.object(Profile, 'rendered_signature', new_callable=PropertyMock,
                          side_effect=AssertionError('Admin must not decrypt signatures')):
            response = self.client.get(reverse('admin:profile_profile_change',args=[profile.pk]))
        self.assertNotContains(response, 'alt="Signature"')
        self.assertNotContains(response, 'Current Signature')
        self.assertContains(response,'Signature')
        self.assertContains(response,profile.encrypted_signature)
        request = RequestFactory().get('/admin/')
        request.user=self.user
        form = admin.site._registry[Profile].get_form(request,obj=profile)
        self.assertNotIn('encrypted_signature',form.base_fields)
        self.assertEqual(apps.get_app_config('signature').verbose_name,'Endorsements')
        self.assertEqual(apps.get_app_config('signature').name,'endorsement')

    def test_all_project_changelists_load(self):
        for app in project_apps():
            for model in app.get_models():
                with self.subTest(model=model._meta.label):
                    response=self.client.get(reverse(f'admin:{app.label}_{model._meta.model_name}_changelist'),follow=True)
                    self.assertEqual(response.status_code, 200)

    def test_signed_endorsement_is_readable_but_cannot_be_edited_or_deleted(self):
        from endorsement.models import Endorsement
        from endorsement.encryption import encrypt_payload
        from endorsement.endorsements import digest
        payload = {'body': 'Synthetic signed endorsement for Admin inspection.'}
        item = Endorsement.objects.create(user=self.user, submission_id=uuid.uuid4(), kind='BFR',
            completed_date=timezone.now().date(), encrypted_data=encrypt_payload({'endorsement':payload}, self.user.pk),
            fingerprint=digest(payload), request_fingerprint='0'*64)
        url = reverse('admin:signature_endorsement_change',args=[item.pk])
        self.assertContains(self.client.get(url), payload['body'])
        self.assertEqual(self.client.post(url, {'kind':'IPC'}).status_code, 403)
        self.assertEqual(self.client.post(reverse('admin:signature_endorsement_delete',args=[item.pk]), {'post':'yes'}).status_code, 403)
        item.refresh_from_db()
        self.assertEqual(item.kind,'BFR')
        self.assertEqual(item.signed_data,payload)

    def test_read_only_workflow_views_do_not_block_authorized_account_deletion(self):
        from pdf_output.models import PDFRequest
        subject = get_user_model().objects.create_user('delete-admin-subject', 'subject@example.com')
        PDFRequest.objects.create(user=subject,task_id='admin-deletion-test')
        response = self.client.post(reverse('admin:auth_user_delete',args=[subject.pk]),{'post':'yes'})
        self.assertEqual(response.status_code,302)
        self.assertFalse(get_user_model().objects.filter(pk=subject.pk).exists())
        self.assertFalse(PDFRequest.objects.filter(task_id='admin-deletion-test').exists())
