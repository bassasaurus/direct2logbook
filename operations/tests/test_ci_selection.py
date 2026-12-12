"""Exercise PR scope selection, real Git diffs, and the full-master command."""
import os
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from deploy.ci_checks import (
    APPS, BASELINE, DEPLOY_CHECKS, FOCUSED_CHECKS, ROOT, SLOW_TEST_COUNT, TEMPLATE_CHECKS,
    changed_paths, compact_labels, main, run_tests, select_tests, test_plan,
)


class CISelectionTests(SimpleTestCase):
    def test_training_entry_points_select_the_relationship_grid(self):
        for path in ('endorsement/endorsements.py', 'endorsement/invitations.py',
                     'templates/endorsement/endorsement_form.html'):
            with self.subTest(path=path):
                self.assertIn('endorsement.test_relationship_grid', select_tests([path])['labels'])


    def test_profile_changes_cover_reusable_signature_integrations(self):
        labels = select_tests(['profile/models.py'])['labels']
        for label in ('api.tests.test_mobile_signature','endorsement.tests','pdf_output.tests.test_pdf_rendering_security'):
            self.assertIn(label,labels)

    def test_reviewed_admin_and_support_changes_do_not_select_whole_apps(self):
        for path in ('accounts/admin.py', 'flights/admin.py', 'accounts/support_access.py'):
            with self.subTest(path=path):
                labels = set(select_tests([path])['labels'])
                self.assertFalse(labels & APPS)
                self.assertIn('accounts.tests.test_support_access', labels)
        labels = select_tests(['flights/admin.py'])['labels']
        self.assertIn('operations.tests.test_admin_registry', labels)
        self.assertIn('accounts.tests.test_user_deletion', labels)
        self.assertIn('endorsement.test_lesson_custody', labels)

    def test_reviewed_signing_scopes_keep_security_and_retry_integrations(self):
        labels = set(select_tests(['endorsement/endorsements.py'])['labels'])
        self.assertFalse(labels & APPS)
        for required in ('endorsement.test_signing_security', 'endorsement.test_signing_races',
                         'endorsement.test_catalog_save', 'api.tests.test_mobile_signature',
                         'accounts.tests.test_support_access'):
            self.assertIn(required, labels)
        labels = select_tests(['endorsement/invitations.py'])['labels']
        self.assertIn('endorsement.test_resend', labels)
        self.assertIn('endorsement.test_invitation_delivery', labels)
        self.assertIn('endorsement.test_delivery_policy', labels)
        self.assertIn('api.tests.test_mobile_endorsement_retries', labels)
        self.assertIn('api.tests.test_mobile_lessons', labels)

    def test_reviewed_templates_are_focused_but_unknown_templates_stay_conservative(self):
        for filename in ('certificate_requirements.html', 'certificate_category_requirements.html'):
            with self.subTest(filename=filename):
                labels = set(select_tests(['templates/endorsement/' + filename])['labels'])
                self.assertFalse(labels & APPS)
                self.assertIn('endorsement.test_certificate_progress', labels)
                self.assertIn('endorsement.test_certificate_categories', labels)
                self.assertNotIn('endorsement.test_signing_races', labels)
        labels = select_tests(['templates/endorsement/endorsement_form.html'])['labels']
        self.assertNotIn('endorsement', labels)
        self.assertIn('endorsement.test_catalog_save', labels)
        self.assertIn('endorsement', select_tests(['templates/endorsement/unreviewed.html'])['labels'])

    def test_reviewed_view_scopes_keep_context_and_account_integration_checks(self):
        labels = set(select_tests(['home/views.py', 'profile/views.py', 'accounts/urls.py'])['labels'])
        self.assertFalse(labels & APPS)
        for required in ('home.tests.test_dashboard_performance', 'home.tests.test_expanded_currency_misc',
                         'api.tests.test_mobile_recency', 'profile.tests.test_billing_views',
                         'api.tests.test_mobile_profile', 'flights.tests.test_form_ownership',
                         'flights.tests.test_flights_CRUD', 'accounts.tests.test_urls',
                         'accounts.tests.test_logout_security'):
            self.assertIn(required, labels)

    def test_support_release_replay_keeps_model_checks_without_six_whole_apps(self):
        paths = ['accounts/models.py', 'accounts/migrations/0003_supportaccesssession.py',
                 'logbook/settings.py', 'requirements.txt', 'templates/base.html',
                 'accounts/tests/test_support_access.py', *FOCUSED_CHECKS]
        labels = set(select_tests(paths)['labels'])
        self.assertEqual(labels & APPS, {'accounts', 'logbook'})
        self.assertIn('api.tests.test_mobile_sync', labels)
        self.assertIn('csv_app.tests.test_atomic_import', labels)
        self.assertIn('flights.tests.test_database_constraints', labels)

    def test_every_reviewed_scope_has_existing_tests_and_a_selection_reason(self):
        for path, expected in FOCUSED_CHECKS.items():
            with self.subTest(path=path):
                plan = select_tests([path])
                self.assertTrue(expected <= set(plan['labels']))
                self.assertEqual(plan['reasons'][path], 'reviewed file-specific regressions')

    def test_documentation_and_empty_diffs_have_explicit_nonempty_baseline(self):
        for paths in ([], ['docs/CI_CD.md'], ['README.md', '.gitignore']):
            with self.subTest(paths=paths):
                plan = select_tests(paths)
                self.assertEqual(plan['mode'], 'targeted')
                self.assertEqual(set(plan['labels']), BASELINE)

    def test_signing_code_selects_its_app_and_related_signature_flows(self):
        labels = select_tests(['endorsement/endorsement_views.py'])['labels']
        self.assertIn('endorsement', labels)
        self.assertIn('api.tests.test_mobile_signature', labels)
        self.assertIn('profile.tests.test_signature_update', labels)
        self.assertNotIn('csv_app', labels)
        self.assertNotIn('csv_app.tests.test_capacity', labels)

    def test_flight_views_and_forms_select_their_behavior_without_migration_audits(self):
        for path in ('flights/views.py', 'flights/forms.py', 'flights/views/records.py',
                     'flights/views/common.py', 'flights/views/previous_totals.py'):
            with self.subTest(path=path):
                labels = select_tests([path])['labels']
                self.assertIn('flights.tests.test_form_ownership', labels)
                self.assertIn('api.tests.test_mobile_sync', labels)
                self.assertNotIn('flights', labels)
                self.assertNotIn('flights.tests.test_map_identifier_migration', labels)

    def test_csv_backend_changes_include_capacity_tests_but_template_changes_do_not(self):
        self.assertIn('csv_app', select_tests(['csv_app/csv_import.py'])['labels'])
        labels = select_tests(['csv_app/templates/csv_app/rows.html'])['labels']
        self.assertIn('csv_app.tests.test_row_corrections', labels)
        self.assertNotIn('csv_app', labels)
        self.assertNotIn('csv_app.tests.test_capacity', labels)

    def test_static_and_shared_templates_use_ui_checks_without_full_app_discovery(self):
        for path in ('static/css/custom.css', 'static/js/signature_strokes.js', 'templates/base.html'):
            with self.subTest(path=path):
                labels = select_tests([path])['labels']
                self.assertIn('endorsement.test_live_signoffs', labels)
                self.assertIn('home.tests.test_iacra_layout', labels)
                self.assertFalse(set(labels) & APPS)

    def test_models_migrations_dependencies_and_unknown_code_get_cross_app_checks(self):
        for path in ('flights/models.py', 'flights/models/flight.py', 'flights/models/__init__.py',
                     'profile/migrations/0099_example.py',
                     'requirements.txt', 'new_app/service.py', 'manage.py'):
            with self.subTest(path=path):
                labels = select_tests([path])['labels']
                self.assertIn('api.tests.test_mobile_sync', labels)
                self.assertIn('csv_app.tests.test_atomic_import', labels)
                self.assertIn('endorsement.test_signing_security', labels)
                self.assertIn('home.tests.test_passenger_currency', labels)

    def test_changed_test_modules_are_run_directly_and_deleted_tests_do_not_break_selection(self):
        labels = select_tests(['endorsement/test_month_fields.py', 'endorsement/test_removed.py'])['labels']
        self.assertIn('endorsement.test_month_fields', labels)
        self.assertNotIn('endorsement.test_removed', labels)
        self.assertNotIn('endorsement', labels)

    def test_every_app_and_template_rule_resolves_to_existing_test_labels(self):
        for app in APPS:
            with self.subTest(app=app):
                self.assertIn(app, select_tests([app + '/service.py'])['labels'])
        for section in TEMPLATE_CHECKS:
            with self.subTest(section=section):
                self.assertTrue(select_tests(['templates/' + section + '/example.html'])['labels'])
        # The map itself is exercised by a workflow-only PR.
        self.assertTrue(DEPLOY_CHECKS <= set(select_tests(['.github/workflows/ci.yml'])['labels']))

    def test_missing_mapped_tests_fail_instead_of_silently_skipping_or_running_everything(self):
        with patch('deploy.ci_checks.BASELINE', {'missing_app.tests.test_missing'}):
            with self.assertRaisesMessage(ValueError, 'missing; update the CI selection map'):
                select_tests([])

    def test_full_app_labels_remove_duplicate_child_modules(self):
        self.assertEqual(compact_labels(['endorsement', 'endorsement.test_training', 'endorsement', 'api.tests.test_mobile_sync']),
                         ['endorsement', 'api.tests.test_mobile_sync'])

    def test_master_and_reusable_runs_always_use_the_full_suite_without_a_pr_diff(self):
        with patch('deploy.ci_checks.changed_paths', side_effect=AssertionError('No PR diff expected')):
            for event in ('push', 'workflow_call', 'workflow_dispatch'):
                with self.subTest(event=event):
                    plan = test_plan(event)
                    self.assertEqual(plan['mode'], 'full')
                    self.assertEqual(plan['labels'], [])

    def test_pr_selection_cannot_fall_back_to_the_full_suite_on_a_diff_error(self):
        with patch('deploy.ci_checks.changed_paths', side_effect=ValueError('Missing base commit')):
            with self.assertRaisesMessage(ValueError, 'Missing base commit'):
                test_plan('pull_request', 'a'*40, 'b'*40)
        runner = Mock()
        with self.assertRaises(ValueError):
            run_tests({'mode': 'targeted', 'labels': []}, runner)
        with self.assertRaises(ValueError):
            run_tests({'mode': 'full', 'labels': ['endorsement']}, runner)
        runner.assert_not_called()

    def test_runner_passes_explicit_labels_for_prs_and_no_labels_for_master(self):
        runner = Mock()
        run_tests(select_tests(['docs/CI_CD.md']), runner)
        command = runner.call_args.args[0]
        self.assertEqual(command[1:3], ['manage.py', 'test'])
        self.assertTrue(BASELINE <= set(command))
        self.assertEqual(command[-1], '--noinput')
        self.assertIn('--timing', command)
        self.assertEqual(command[command.index('--durations') + 1], str(SLOW_TEST_COUNT))
        runner.assert_called_once_with(command, cwd=ROOT, check=True)
        runner.reset_mock()
        run_tests(test_plan('push'), runner)
        self.assertEqual(runner.call_args.args[0][1:],
                         ['manage.py', 'test', '--durations', str(SLOW_TEST_COUNT), '--timing', '--noinput'])

    def test_parallel_full_runs_preserve_complete_discovery_and_prs_stay_serial(self):
        runner = Mock()
        run_tests(test_plan('push'), runner, full_suite_processes=4)
        command = runner.call_args.args[0]
        self.assertEqual(command[-2:], ['--parallel', '4'])
        self.assertEqual(command[1:3], ['manage.py', 'test'])
        self.assertFalse(set(command) & APPS)
        self.assertNotIn('--exclude-tag', command)
        runner.reset_mock()
        run_tests(select_tests(['docs/CI_CD.md']), runner, full_suite_processes=4)
        self.assertNotIn('--parallel', runner.call_args.args[0])

    def test_test_infrastructure_changes_validate_the_whole_suite_on_prs(self):
        for path in ('.github/workflows/ci.yml', 'deploy/ci_checks.py',
                     'logbook/settings_ci.py', 'requirements-ci.txt'):
            with self.subTest(path=path), patch('deploy.ci_checks.changed_paths', return_value=[path]):
                self.assertEqual(test_plan('pull_request')['mode'], 'full')
        with patch('deploy.ci_checks.changed_paths', return_value=['accounts/admin.py']):
            self.assertEqual(test_plan('pull_request')['mode'], 'targeted')

    def test_invalid_parallelism_fails_before_invoking_runner(self):
        runner = Mock()
        for processes in (0, -1, 5, '4'):
            with self.subTest(processes=processes), self.assertRaises(ValueError):
                run_tests(test_plan('push'), runner, full_suite_processes=processes)
        runner.assert_not_called()

    def test_cli_reports_scope_and_only_plans_when_requested(self):
        plan = select_tests(['docs/CI_CD.md'])
        with tempfile.TemporaryDirectory() as directory:
            summary = Path(directory) / 'summary'
            with patch('deploy.ci_checks.test_plan', return_value=plan), patch('deploy.ci_checks.run_tests') as run, \
                 patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(summary)}), patch('builtins.print'):
                self.assertEqual(main(['--event', 'pull_request', '--plan-only']), 0)
            run.assert_not_called()
            self.assertIn('Python tests: targeted', summary.read_text())
            self.assertIn('25 slowest tests', summary.read_text())

    def test_paths_cannot_escape_checkout(self):
        for path in ('/private/test.py', '../test.py', 'flights/../../test.py'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                select_tests([path])


class GitDiffSelectionTests(SimpleTestCase):
    def test_real_diff_includes_new_deleted_and_both_renamed_paths_with_spaces(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                env = {**os.environ, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull}
                return subprocess.run(['git', *args], cwd=root, env=env,
                                      capture_output=True, text=True, check=True).stdout.strip()
            def commit():
                git('add', '.')
                git('-c', 'user.name=CI Test', '-c', 'user.email=ci@example.test', 'commit', '-qm', 'test')
                return git('rev-parse', 'HEAD')
            git('init', '-q')
            (root/'old name.py').write_text('before')
            (root/'deleted.py').write_text('gone')
            base = commit()
            (root/'old name.py').rename(root/'renamed name.py')
            (root/'deleted.py').unlink()
            (root/'new file.py').write_text('new')
            extra = {f'document {index}.md' for index in range(350)}
            for name in extra:
                (root/name).write_text('new')
            head = commit()
            self.assertEqual(set(changed_paths(base, head, root)),
                             {'old name.py', 'renamed name.py', 'deleted.py', 'new file.py'} | extra)
            self.assertEqual(changed_paths(head, head, root), [])
            with self.assertRaisesMessage(ValueError, 'actually checked out'):
                changed_paths(head, base, root)

    def test_invalid_commit_arguments_never_invoke_git(self):
        with patch('deploy.ci_checks.subprocess.run') as command:
            for revision in ('HEAD', '--output=/tmp/result', 'a'*39, 'a'*40+'; echo bad'):
                with self.subTest(revision=revision), self.assertRaises(ValueError):
                    changed_paths(revision, 'b'*40)
            command.assert_not_called()
