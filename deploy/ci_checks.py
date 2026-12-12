"""Select app/regression tests for PRs; every master push runs the full suite."""
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
APPS = {
    'accounts', 'api', 'csv_app', 'errors', 'flights', 'home', 'logbook',
    'operations', 'payments', 'pdf_output', 'profile', 'endorsement', 'registry_lookup',
}
BASELINE = {
    'operations.tests.test_ci_selection', 'operations.tests.test_ci_verification',
    'operations.tests.test_smoke', 'logbook.tests.test_urls',
    'logbook.tests.test_ci_performance',
}
UI_CHECKS = {
    'accounts.tests.test_views', 'flights.tests.test_forms',
    'flights.tests.test_logbook_indexes', 'home.tests.test_reminder_card_layout',
    'home.tests.test_iacra_layout', 'profile.tests.test_views',
    'endorsement.test_training', 'endorsement.test_live_signoffs',
    'csv_app.tests.test_confirmation', 'pdf_output.tests.test_forms',
}
SHARED_CHECKS = UI_CHECKS | {
    'api.tests.test_framework_security', 'api.tests.test_api_ownership',
    'api.tests.test_mobile_sync', 'accounts.tests.test_signup_rate_limit',
    'accounts.tests.test_oauth_jwt_compatibility',
    'flights.tests.test_database_constraints', 'flights.tests.test_summary_constraints',
    'home.tests.test_pilot_time', 'home.tests.test_passenger_currency',
    'home.tests.test_currency_rollover', 'csv_app.tests.test_atomic_import',
    'endorsement.test_signing_security', 'payments.tests.test_stripe_transport_compatibility',
}
DEPLOY_CHECKS = {
    'operations.tests.test_deployment', 'operations.tests.test_ci_verification',
    'operations.tests.test_ci_selection', 'operations.tests.test_smoke',
}
RELATED = {
    'registry_lookup': {'csv_app.tests.test_registry_suggestions'},
    'accounts': {'profile.tests.test_billing_views', 'api.tests.test_api_ownership'},
    'api': {'flights.tests.test_ownership_constraints', 'home.tests.test_pilot_time'},
    'csv_app': {'home.tests.test_pilot_time', 'flights.tests.test_record_validation_parity'},
    'flights': {'home.tests.test_pilot_time', 'home.tests.test_passenger_currency',
                'home.tests.test_currency_rollover', 'api.tests.test_route_airport_checks',
                'api.tests.test_mobile_sync', 'csv_app.tests.test_shared_fields',
                'csv_app.tests.test_airports'},
    'home': {'api.tests.test_mobile_recency', 'profile.tests.test_medical_reminders'},
    'logbook': SHARED_CHECKS,
    'operations': set(),
    'payments': {'profile.tests.test_billing_views', 'accounts.tests.test_user_deletion'},
    'pdf_output': {'home.tests.test_pilot_time', 'home.tests.test_reference_logbook', 'home.tests.test_expanded_currency_misc'},
    'profile': {'home.tests.test_reminders', 'api.tests.test_mobile_profile',
                'api.tests.test_mobile_signature', 'endorsement.tests',
                'pdf_output.tests.test_pdf_rendering_security'},
    'endorsement': {'api.tests.test_mobile_signature', 'profile.tests.test_signature_update'},
    'errors': {'flights.tests.test_record_validation_parity'},
}
PYTHON_CHECKS = {
    # These entry points change frequently for UI work. Their CRUD, validation,
    # ownership and integration checks do not need unrelated migration audits.
    'flights/views.py': {
        'flights.tests.test_flights_CRUD', 'flights.tests.test_aircraft_crud',
        'flights.tests.test_tailnumber_crud', 'flights.tests.test_form_ownership',
        'flights.tests.test_logbook_indexes', 'flights.tests.test_query_performance',
        'flights.tests.test_delete_redirects', 'flights.tests.test_monthly_map',
        'flights.tests.test_web_aircraft_default',
    },
    'flights/forms.py': {
        'flights.tests.test_forms', 'flights.tests.test_form_ownership',
        'flights.tests.test_inline_errors', 'flights.tests.test_night_duration',
        'flights.tests.test_simulator_validation', 'flights.tests.test_launch_methods',
        'flights.tests.test_remarks', 'flights.tests.test_operating_rule_choices',
        'flights.tests.test_aircraft_classification', 'flights.tests.test_record_validation_parity',
    },
}
TEMPLATE_CHECKS = {
    'account': {'accounts'}, 'socialaccount': {'accounts'},
    'profile': {'profile.tests.test_views', 'profile.tests.test_signature_update'},
    'endorsement': {'endorsement'},
    'flights': {'flights.tests.test_forms', 'flights.tests.test_inline_errors',
                'flights.tests.test_form_ownership', 'flights.tests.test_logbook_indexes'},
    'aircraft': {'flights.tests.test_aircraft_crud', 'flights.tests.test_aircraft_classification'},
    'tailnumbers': {'flights.tests.test_tailnumber_crud'},
    'home': {'home.tests.test_reminder_card_layout', 'home.tests.test_medical_card',
             'home.tests.test_iacra_layout', 'home.tests.test_instrument_presentation',
             'home.tests.test_table_zero_display', 'home.tests.test_context_link_spacing'},
    'csv_app': {'csv_app.tests.test_wizard', 'csv_app.tests.test_confirmation',
                'csv_app.tests.test_records', 'csv_app.tests.test_row_corrections'},
    'imported': {'flights.tests.test_forms', 'home.tests.test_pilot_time'},
    'pdf_output': {'pdf_output'},
}


# Reviewed, complete scopes: do not add whole-app RELATED fallbacks to these.
# Unknown files/templates still take the conservative app/shared path below.
ADMIN_CHECKS = {
    'operations.tests.test_admin_registry', 'accounts.tests.test_support_access',
    'accounts.tests.test_user_deletion',
}
SUPPORT_CHECKS = {
    'accounts.tests.test_support_access', 'accounts.tests.test_urls',
    'api.tests.test_framework_security', 'api.tests.test_api_ownership',
    'endorsement.test_signing_security',
}
SIGNING_CHECKS = {
    'endorsement.test_relationship_grid',
    'endorsement.tests', 'endorsement.test_endorsements', 'endorsement.test_signing_security',
    'endorsement.test_signing_races', 'endorsement.test_catalog_save',
    'endorsement.test_catalog_audit', 'endorsement.test_draft_preview',
    'endorsement.test_month_fields', 'endorsement.test_expiry_timezone',
    'endorsement.test_lesson_custody', 'endorsement.test_async_custody',
    'endorsement.test_replacement_workflow', 'endorsement.test_instructor_records',
    'endorsement.test_solo_rescission', 'accounts.tests.test_support_access',
    'api.tests.test_mobile_signature', 'api.tests.test_mobile_instructor_signing',
    'api.tests.test_mobile_endorsement_forms', 'profile.tests.test_signature_update',
}
INVITATION_CHECKS = {
    'endorsement.test_invitation_delivery', 'endorsement.test_delivery_policy',
    'endorsement.test_relationship_grid',
    'endorsement.tests', 'endorsement.test_ground_training',
    'endorsement.test_resend', 'endorsement.test_unsigned_edits',
    'endorsement.test_instructor_corrections', 'endorsement.test_live_signoffs',
    'endorsement.test_solo_rescission', 'endorsement.test_lesson_custody',
    'endorsement.test_catalog_save', 'endorsement.test_instructor_records',
    'accounts.tests.test_support_access', 'api.tests.test_mobile_instructor_signing',
    'api.tests.test_mobile_endorsement_retries', 'api.tests.test_mobile_lessons',
}
CERTIFICATE_TEMPLATE_CHECKS = {
    'endorsement.test_certificate_progress', 'endorsement.test_certificate_categories',
}
ENDORSEMENT_FORM_CHECKS = {
    'endorsement.test_relationship_grid',
    'endorsement.test_catalog_save', 'endorsement.test_catalog_audit',
    'endorsement.test_draft_preview', 'endorsement.test_month_fields',
    'endorsement.test_training', 'endorsement.test_ground_training',
    'endorsement.test_instructor_records',
}
FOCUSED_CHECKS = {
    'accounts/admin.py': ADMIN_CHECKS,
    'flights/admin.py': ADMIN_CHECKS | {'endorsement.test_lesson_custody'},
    'accounts/support_access.py': SUPPORT_CHECKS,
    'accounts/urls.py': SUPPORT_CHECKS | {
        'accounts.tests.test_login_landing', 'accounts.tests.test_login_session',
        'accounts.tests.test_logout_security', 'accounts.tests.test_redirect_targets',
        'accounts.tests.test_user_update_security', 'accounts.tests.test_email_removal',
        'accounts.tests.test_views',
    },
    'endorsement/endorsements.py': SIGNING_CHECKS,
    'endorsement/invitations.py': INVITATION_CHECKS,
    'home/views.py': {
        'home.tests.test_urls', 'home.tests.test_dashboard_performance',
        'home.tests.test_expanded_currency_misc', 'home.tests.test_iacra_full_form',
        'home.tests.test_iacra_layout', 'home.tests.test_instrument_presentation',
        'home.tests.test_reminder_card_layout', 'home.tests.test_reminder_banners',
        'home.tests.test_medical_card', 'home.tests.test_table_zero_display',
        'home.tests.test_context_link_spacing', 'accounts.tests.test_support_access',
        'api.tests.test_mobile_recency', 'profile.tests.test_medical_reminders',
    },
    'profile/views.py': {
        'profile.tests.test_views', 'profile.tests.test_billing_views',
        'profile.tests.test_forms', 'profile.tests.test_defaults',
        'profile.tests.test_private_fields', 'profile.tests.test_certificates',
        'profile.tests.test_medical_reminders', 'profile.tests.test_signature_update',
        'accounts.tests.test_support_access', 'api.tests.test_mobile_profile',
        'api.tests.test_mobile_signature', 'endorsement.test_instructor_records',
        'pdf_output.tests.test_pdf_rendering_security',
        'flights.tests.test_flights_CRUD', 'flights.tests.test_aircraft_crud',
        'flights.tests.test_tailnumber_crud', 'flights.tests.test_form_ownership',
    },
    'templates/endorsement/certificate_requirements.html': CERTIFICATE_TEMPLATE_CHECKS,
    'templates/endorsement/certificate_category_requirements.html': CERTIFICATE_TEMPLATE_CHECKS,
    'templates/endorsement/endorsement_form.html': ENDORSEMENT_FORM_CHECKS,
    'templates/accounts/support_access_start.html': SUPPORT_CHECKS,
    'templates/accounts/support_access_banner.html': SUPPORT_CHECKS,
    'static/js/support_access.js': SUPPORT_CHECKS,
}
# Preserve reviewed flight-view selection after moving the public module into
# a package. These endpoints still need the same ownership/integration checks.
for _view_module in ('__init__', 'common', 'lookups', 'routes', 'logbook', 'records',
                     'aircraft', 'tailnumbers', 'previous_totals'):
    FOCUSED_CHECKS[f'flights/views/{_view_module}.py'] = (
        PYTHON_CHECKS['flights/views.py'] | RELATED['flights'] | {
            'operations.tests.test_view_imports', 'flights.tests.test_urls',
            'flights.tests.test_inline_errors', 'flights.tests.test_friendly_database_errors',
            'flights.tests.test_related_record_modals', 'flights.tests.test_starting_balances',
            'endorsement.test_lesson_custody', 'accounts.tests.test_support_access',
        })

SLOW_TEST_COUNT = 25


def changed_paths(base, head, root=ROOT):
    """Use Git, without API pagination limits, and include both sides of renames."""
    for revision in (base, head):
        if not re.fullmatch(r'[0-9a-f]{40}', revision or ''):
            raise ValueError('PR checks require exact base and checkout commit SHAs.')
    checked_out = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root,
                                capture_output=True, text=True, check=True).stdout.strip()
    if checked_out != head:
        raise ValueError('The diff head must be the commit actually checked out for testing.')
    result = subprocess.run(['git', 'diff', '--name-only', '--no-renames', '-z', base, head, '--'],
                            cwd=root, capture_output=True, check=True)
    return [os.fsdecode(path) for path in result.stdout.split(b'\0') if path]


def compact_labels(labels):
    result = []
    for label in sorted(set(labels), key=lambda value: (value.count('.'), value)):
        if not any(label == parent or label.startswith(parent + '.') for parent in result):
            result.append(label)
    return result


def select_tests(paths, root=ROOT):
    labels, reasons = set(BASELINE), {}
    for name in sorted(set(paths)):
        path = PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts:
            raise ValueError('Invalid changed-file path.')
        parts = path.parts
        if not parts:
            continue
        # Test-only PRs run the actual changed modules, not their entire app.
        if path.suffix == '.py' and path.name.startswith('test') and parts[0] != 'docs':
            if (root / name).is_file():
                module = '.'.join(path.with_suffix('').parts)
                if not all(part.isidentifier() for part in module.split('.')):
                    raise ValueError('Changed Python test has an invalid module name.')
                labels.add(module)
            reasons[name] = 'changed test module (deleted modules are not invoked)'
        elif name in FOCUSED_CHECKS:
            labels.update(FOCUSED_CHECKS[name])
            reasons[name] = 'reviewed file-specific regressions'
        elif parts[0] == 'deploy' or name.startswith('.github/workflows/'):
            labels.update(DEPLOY_CHECKS)
            reasons[name] = 'CI/deployment regressions'
        elif 'templates' in parts:
            index = parts.index('templates') + 1
            section = parts[index] if len(parts) > index + 1 else ''
            labels.update(TEMPLATE_CHECKS.get(section, UI_CHECKS))
            reasons[name] = 'template/rendering checks' if section in TEMPLATE_CHECKS else 'shared UI checks'
        elif parts[0] == 'static' or path.suffix in ('.js', '.cjs', '.css'):
            labels.update(UI_CHECKS)
            reasons[name] = 'shared UI checks; JavaScript suite also runs'
        elif name in PYTHON_CHECKS:
            labels.update(PYTHON_CHECKS[name])
            labels.update(RELATED[parts[0]])
            reasons[name] = 'view/form entry-point checks plus related regressions'
        elif parts[0] in APPS and (root / parts[0]).is_dir():
            app = parts[0]
            labels.add(app)
            labels.update(RELATED[app])
            if path.name == 'models.py' or 'models' in parts[1:-1] or 'migrations' in parts:
                labels.update(SHARED_CHECKS)
            reasons[name] = 'changed app plus related regressions'
        elif parts[0] == 'docs' or path.suffix in ('.md', '.rst') or name in ('.gitignore', '.gitattributes', 'LICENSE'):
            reasons[name] = 'baseline checks (documentation/configuration only)'
        else:
            # New apps, root Python files, dependency pins and unfamiliar paths
            # never silently skip validation. Master remains the full-suite gate.
            labels.update(SHARED_CHECKS)
            reasons[name] = 'cross-app safety checks for shared/unmapped code'
    labels = compact_labels(labels)
    for label in labels:
        location = root.joinpath(*label.split('.'))
        if not (location.is_dir() or location.with_suffix('.py').is_file()):
            raise ValueError(f'Selected test label {label} is missing; update the CI selection map.')
    if not labels:
        raise ValueError('PR test selection must not be empty.')
    return {'mode': 'targeted', 'labels': labels, 'reasons': reasons}


def test_plan(event, base=None, head=None, root=ROOT):
    if event != 'pull_request':
        return {'mode': 'full', 'labels': [], 'reasons': {'event': 'full master/reusable CI'}}
    paths = changed_paths(base, head, root)
    # Test infrastructure must prove that the complete suite works before it
    # becomes the master gate. Ordinary application PRs remain targeted.
    full_suite_changes = {'.github/workflows/ci.yml', 'deploy/ci_checks.py',
                          'logbook/settings_ci.py', 'requirements-ci.txt'}
    if full_suite_changes.intersection(paths):
        return {'mode': 'full', 'labels': [],
                'reasons': {'infrastructure': 'validate complete suite after test-runner changes'}}
    return select_tests(paths, root)


def run_tests(plan, runner=subprocess.run, full_suite_processes=1):
    if (plan['mode'] not in ('targeted', 'full')
            or (plan['mode'] == 'targeted' and not plan['labels'])
            or (plan['mode'] == 'full' and plan['labels'])):
        raise ValueError('Refusing an empty or invalid PR test plan.')
    if not isinstance(full_suite_processes, int) or not 1 <= full_suite_processes <= 4:
        raise ValueError('Full-suite processes must be between 1 and 4.')
    command = [sys.executable, 'manage.py', 'test', *plan['labels'],
               '--durations', str(SLOW_TEST_COUNT), '--timing', '--noinput']
    if plan['mode'] == 'full' and full_suite_processes > 1:
        command.extend(['--parallel', str(full_suite_processes)])
    return runner(command, cwd=ROOT, check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--event', required=True)
    parser.add_argument('--base')
    parser.add_argument('--head')
    parser.add_argument('--plan-only', action='store_true')
    parser.add_argument('--full-suite-processes', type=int, choices=range(1, 5), default=1,
                        help='Isolated Django workers for full runs only; PR checks stay serial.')
    args = parser.parse_args(argv)
    try:
        plan = test_plan(args.event, args.base, args.head)
        print(json.dumps(plan, indent=2), flush=True)
        if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
            with open(summary, 'a') as target:
                target.write(f"## Python tests: {plan['mode']}\n\n")
                target.write('\n'.join(f'- `{label}`' for label in plan['labels']) if plan['labels'] else 'Full Django suite.')
                processes = args.full_suite_processes if plan['mode'] == 'full' else 1
                target.write(f'\n\nDjango processes: {processes}. Separate test database per worker.\n')
                target.write(f'\n\nThe test log reports the {SLOW_TEST_COUNT} slowest tests and database/total timings.\n')
        if not args.plan_only:
            run_tests(plan, full_suite_processes=args.full_suite_processes)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f'CI selection/checks failed: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
