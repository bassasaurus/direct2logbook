"""Administrator holds stop deletion without stopping notice delivery."""
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from allauth.account.models import EmailAddress
from django.contrib import admin
from django.contrib.admin.models import LogEntry, CHANGE
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.activity import record_activity
from accounts.models import AccountActivity, AccountDeletionPolicy
from . import test_inactive_accounts as fixtures


@override_settings(SECURE_SSL_REDIRECT=False,
                   SIGNATURE_ENCRYPTION_KEYS=['c2lnbmF0dXJlLXRlc3Qta2V5LW9ubHktMzItYnl0ZXM='])
class AutomaticDeletionControlsTests(TestCase):
    setUp = fixtures.InactiveAccountTests.setUp
    make_user = fixtures.InactiveAccountTests.make_user
    run_cleanup = fixtures.InactiveAccountTests.run_cleanup

    def pause(self, value=True):
        AccountDeletionPolicy.objects.update_or_create(pk=1, defaults={'pause_automatic_deletions': value})

    def hold(self, value=True, user=None):
        AccountActivity.objects.filter(user=user or self.user).update(
            hold_deletion=value, deletion_hold_reason='Investigating a reported error' if value else '')

    def send_all_notices(self):
        self.run_cleanup()
        deadline = AccountActivity.objects.get(user=self.user).delete_after
        self.run_cleanup(now=deadline - timedelta(days=7))
        self.run_cleanup(now=deadline - timedelta(days=1))
        return deadline

    def test_global_pause_keeps_all_notices_running_but_preserves_due_accounts(self):
        self.pause()
        deadline = self.send_all_notices()
        self.assertEqual(len(mail.outbox), 3)
        self.assertIn('paused=1', self.run_cleanup(now=deadline))
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        state = AccountActivity.objects.get(user=self.user)
        self.assertIsNotNone(state.final_notice_sent_at)
        self.assertEqual(state.delete_after, deadline)
        self.assertIn('deletions=0', self.run_cleanup(apply=False, now=deadline))
        self.pause(False)
        self.assertIn('deletions=1', self.run_cleanup(now=deadline))
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_account_hold_keeps_notices_running_without_blocking_another_account(self):
        other = self.make_user('unheld')
        self.hold()
        deadline = self.send_all_notices()
        self.assertEqual(len(mail.outbox), 6)
        self.assertIn('held=1', self.run_cleanup(now=deadline))
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertFalse(get_user_model().objects.filter(pk=other.pk).exists())
        self.hold(False)
        self.assertIn('deletions=1', self.run_cleanup(now=deadline))

    def test_signing_in_cancels_notices_without_clearing_administrator_hold(self):
        self.hold()
        self.run_cleanup()
        record_activity(self.user)
        state = AccountActivity.objects.get(user=self.user)
        self.assertTrue(state.hold_deletion)
        self.assertEqual(state.deletion_hold_reason, 'Investigating a reported error')
        self.assertIsNone(state.notice_sent_at)
        self.assertIsNone(state.delete_after)

    def test_missing_global_controls_fail_closed_without_stopping_notices(self):
        AccountDeletionPolicy.objects.all().delete()
        deadline = self.send_all_notices()
        self.assertIn('paused=1', self.run_cleanup(now=deadline))
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertEqual(len(mail.outbox), 3)

    def test_pause_is_rechecked_between_deletions_in_the_same_running_batch(self):
        second = self.make_user('second')
        deadline = self.send_all_notices()
        original_delete = get_user_model().delete
        deleted_ids = []
        def pause_after_first_deletion(user, *args, **kwargs):
            deleted_ids.append(user.pk)
            result = original_delete(user, *args, **kwargs)
            self.pause()
            return result
        with patch.object(get_user_model(), 'delete', pause_after_first_deletion):
            output = self.run_cleanup(now=deadline)
        self.assertEqual(len(deleted_ids), 1)
        self.assertIn('paused=1', output)
        self.assertEqual(get_user_model().objects.filter(pk__in=[self.user.pk, second.pk]).count(), 1)

    def test_both_controls_also_protect_unverified_signup_cleanup(self):
        EmailAddress.objects.filter(user=self.user).delete()
        get_user_model().objects.filter(pk=self.user.pk).update(last_login=None)
        def unverified(**options):
            output = StringIO()
            call_command('cleanup_unverified_signups', stdout=output, **options)
            return output.getvalue()
        self.pause()
        self.assertIn('Removed 0', unverified())
        self.assertIn('Would remove 0', unverified(dry_run=True))
        self.pause(False)
        self.hold()
        self.assertIn('Removed 0', unverified())
        self.assertIn('Would remove 0', unverified(dry_run=True))
        self.hold(False)
        self.assertIn('Removed 1', unverified())

    def test_policy_has_one_fixed_database_row(self):
        self.assertFalse(AccountDeletionPolicy.objects.get(pk=1).pause_automatic_deletions)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AccountDeletionPolicy.objects.create(pk=2)

    def test_superuser_can_save_only_hold_controls_and_changes_are_audited(self):
        operator = get_user_model().objects.create_superuser('operator', 'operator@example.com', 'test-pass')
        self.client.force_login(operator)
        state = AccountActivity.objects.get(user=self.user)
        url = reverse('admin:accounts_accountactivity_change', args=[state.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        editable = set(response.context['adminform'].form.fields)
        self.assertEqual(editable, {'hold_deletion', 'deletion_hold_reason'})
        self.run_cleanup()
        before = AccountActivity.objects.get(pk=state.pk)
        response = self.client.post(url, {
            'hold_deletion': 'on', 'deletion_hold_reason': 'Review pending',
            'user': str(operator.pk), 'last_seen_at': '2000-01-01',
            'delete_after': '2000-01-01', 'notice_email_digest': 'tampered', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        state.refresh_from_db()
        self.assertTrue(state.hold_deletion)
        self.assertEqual(state.deletion_hold_reason, 'Review pending')
        self.assertEqual(state.user_id, self.user.pk)
        self.assertEqual((state.last_seen_at, state.delete_after, state.notice_email_digest),
                         (before.last_seen_at, before.delete_after, before.notice_email_digest))
        self.assertTrue(LogEntry.objects.filter(user=operator, object_id=str(state.pk),
            content_type=ContentType.objects.get_for_model(AccountActivity), action_flag=CHANGE).exists())

    def test_stale_admin_save_does_not_overwrite_notice_or_activity_fields(self):
        from types import SimpleNamespace
        operator = get_user_model().objects.create_superuser('operator', 'operator@example.com', 'test-pass')
        old = AccountActivity.objects.get(user=self.user)
        self.run_cleanup()
        fresh = AccountActivity.objects.get(user=self.user)
        old.hold_deletion = True
        old.deletion_hold_reason = 'Do not delete'
        admin.site._registry[AccountActivity].save_model(SimpleNamespace(user=operator), old, None, True)
        fresh.refresh_from_db()
        self.assertTrue(fresh.hold_deletion)
        self.assertIsNotNone(fresh.notice_sent_at)
        self.assertEqual(old.last_seen_at, fresh.last_seen_at)

    def test_superuser_can_pause_and_unpause_global_controls_in_admin(self):
        operator = get_user_model().objects.create_superuser('operator', 'operator@example.com', 'test-pass')
        self.client.force_login(operator)
        url = reverse('admin:accounts_accountdeletionpolicy_change', args=[1])
        response = self.client.get(url)
        self.assertEqual(set(response.context['adminform'].form.fields), {'pause_automatic_deletions'})
        self.assertEqual(self.client.post(url, {'pause_automatic_deletions': 'on', '_save': 'Save'}).status_code, 302)
        self.assertTrue(AccountDeletionPolicy.objects.get(pk=1).pause_automatic_deletions)
        self.assertEqual(self.client.post(url, {'_save': 'Save'}).status_code, 302)
        self.assertFalse(AccountDeletionPolicy.objects.get(pk=1).pause_automatic_deletions)
        self.assertEqual(LogEntry.objects.filter(user=operator, content_type=ContentType.objects.get_for_model(AccountDeletionPolicy), action_flag=CHANGE).count(), 2)

    def test_non_superusers_cannot_read_or_change_controls_even_with_model_permissions(self):
        staff = get_user_model().objects.create_user('staff', is_staff=True)
        staff.user_permissions.add(*Permission.objects.filter(content_type__in=[
            ContentType.objects.get_for_model(AccountActivity), ContentType.objects.get_for_model(AccountDeletionPolicy)]))
        paths = [reverse('admin:accounts_accountactivity_change', args=[self.user.account_activity.pk]),
                 reverse('admin:accounts_accountdeletionpolicy_change', args=[1]),
                 reverse('admin:accounts_accountactivity_changelist'),
                 reverse('admin:accounts_accountdeletionpolicy_changelist')]
        for user, expected in ((self.user, 302), (staff, 403)):
            self.client.force_login(user)
            for url in paths:
                with self.subTest(user=user.username, path=url):
                    self.assertEqual(self.client.get(url).status_code, expected)
                    self.assertEqual(self.client.post(url, {'hold_deletion': 'on', 'pause_automatic_deletions': 'on', '_save': 'Save'}).status_code, expected)
        self.assertFalse(AccountActivity.objects.get(user=self.user).hold_deletion)
        self.assertFalse(AccountDeletionPolicy.objects.get(pk=1).pause_automatic_deletions)

    def test_controls_do_not_block_separately_authorized_manual_account_deletion(self):
        operator = get_user_model().objects.create_superuser('operator', 'operator@example.com', 'test-pass')
        self.client.force_login(operator)
        self.pause()
        self.hold()
        response = self.client.post(reverse('admin:auth_user_delete', args=[self.user.pk]), {'post': 'yes'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_individual_activity_or_global_controls_cannot_be_deleted_in_admin(self):
        operator = get_user_model().objects.create_superuser('operator', 'operator@example.com', 'test-pass')
        self.client.force_login(operator)
        for model, key in (('accountactivity', self.user.account_activity.pk), ('accountdeletionpolicy', 1)):
            self.assertEqual(self.client.post(reverse(f'admin:accounts_{model}_delete', args=[key]), {'post': 'yes'}).status_code, 403)
        self.assertTrue(AccountDeletionPolicy.objects.filter(pk=1).exists())
        self.assertTrue(AccountActivity.objects.filter(user=self.user).exists())

    def test_global_controls_link_opens_singleton_form_directly_with_its_title(self):
        operator = get_user_model().objects.create_superuser('operator', 'operator@example.com', 'test-pass')
        self.client.force_login(operator)
        url = reverse('admin:accounts_accountdeletionpolicy_changelist')
        target = reverse('admin:accounts_accountdeletionpolicy_change', args=[1])
        self.assertRedirects(self.client.get(url), target)
        response = self.client.get(target)
        self.assertEqual(response.context['title'], 'Automatic Account Deletion Controls')
        self.assertIsNone(response.context['subtitle'])
        self.assertContains(response, 'Pause Automatic Deletions')

    def test_missing_controls_link_opens_creation_form_without_creating_on_get(self):
        operator = get_user_model().objects.create_superuser('operator', 'operator@example.com', 'test-pass')
        self.client.force_login(operator)
        AccountDeletionPolicy.objects.all().delete()
        self.assertRedirects(self.client.get(reverse('admin:accounts_accountdeletionpolicy_changelist')),
                             reverse('admin:accounts_accountdeletionpolicy_add'))
        self.assertFalse(AccountDeletionPolicy.objects.exists())
