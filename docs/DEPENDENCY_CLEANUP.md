# Production dependency cleanup

This change removes 25 unused pins and upgrades the Stripe Python SDK from
5.5.0 to 17.1.0. It is isolated on `chore/dependency-cleanup`; it does not contain
the pending device-session, currency, or interface changes.

## Audit and removals

The audit covered Python imports (including tests and historical migrations),
Django's installed apps/providers, scripts, CI/deployment commands, and installed
package dependency metadata in Python 3.12. A fresh environment was then built
from the resulting requirements, rather than testing with leftover packages.

Removed packages:

- Unused tooling and its support packages: autopep8, django-upgrade, docutils,
  isort, jedi, mccabe, more-itertools, parso, pluggy, pycodestyle, pydocstyle,
  pyflakes, snowballstemmer, tokenize_rt.
- Unused runtime packages: chicken, egg, huey, django-sslserver, python3-openid,
  pytz.
- Unneeded legacy support packages: asn1crypto, attrs, chardet,
  importlib-metadata, zipp.

Absence of a direct application import was not sufficient for removal.
`python-crontab` stays because django-celery-beat requires it. Django extensions,
columns, extra-views, widget-tweaks, storage, signature-pad, and picklefield remain
because settings, templates, application code, or historical migrations use them.
Spreadsheet/PDF readers and their required support packages remain. OAuth packages
used by the compatibility tests remain. Other retained version pins are unchanged.

The result has 78 pinned packages. Dependency checking verifies that all required
packages are present, and an installed-package inventory verifies that the fresh
environment contains none of the removed packages. The only unlisted installer
package in the test environment is pip.

## Stripe compatibility

The SDK upgrade deliberately does not upgrade the Stripe account or webhook API
version. `PaymentsConfig.ready()` sets `stripe.api_version = None` so outgoing V1
requests continue to use the account default, as they did with SDK 5. Transport
regressions assert that no Stripe-Version header is sent.

SDK 15+ resources no longer implement dictionary/Mapping methods. Billing paths
convert SDK objects to ordinary nested dictionaries using the public `to_dict()`
method before validating them. This covers signed webhook events, subscription
reconciliation/cancellation, hosted checkout, trial recovery, and account cleanup.
Exception handling now uses the public top-level Stripe exception names.

Tests exercise actual SDK resource types and real SDK request serialization with
a mocked HTTP transport. They check customer/trial creation, hosted checkout,
cancellation, customer deletion, idempotency keys, account identity, subscription
state, and webhook handling. No Stripe account configuration, subscription, charge,
or customer is changed by these tests.

References:

- [Stripe API versioning](https://docs.stripe.com/api/versioning)
- [SDK 15 resource migration](https://github.com/stripe/stripe-python/wiki/Migration-guide-for-v15)
- [Stripe Python SDK releases](https://github.com/stripe/stripe-python/releases)

## Validation and deployment

Use an isolated Python 3.12 environment and the explicit synthetic CI settings:

```sh
python3.12 -m venv /tmp/d2l-dependency-check
/tmp/d2l-dependency-check/bin/python -m pip install -r requirements.txt
/tmp/d2l-dependency-check/bin/python -m pip check
DATABASE_URL=postgresql://localhost/d2l_dependency_check \
  DJANGO_SETTINGS_MODULE=logbook.settings_ci \
  /tmp/d2l-dependency-check/bin/python manage.py test --noinput
```

Django creates and destroys the separate `test_d2l_dependency_check` database.
Django checks, migration drift checks, and static collection also run against the
fresh dependency environment. No model migration is introduced by this cleanup.

After review and merge, the existing production deployment uses `uv pip sync`
with requirements.txt, which removes omitted packages as well as installing the
new SDK. Plain `pip install -r requirements.txt` alone does not remove old packages.
Rollback must restore both the previous code and its previous requirements; code
from before this change expects the old SDK resource shape.

## Verified results

On November 30, 2026, the clean Python 3.12 environment passed:

- Full Django suite: 1,895 tests, 4 skipped, no failures or errors (94 seconds
  using four isolated test-database workers).
- SDK transport checks for all five request paths, with outbound HTTP mocked.
- `pip check`, exact-pin inventory, and Linux/Python 3.12 dependency-marker audit.
- Django system checks, migration drift check, static collection, and billing,
  PDF, and CSV Celery task imports.

An obsolete serializer-test mock of a formerly billing-enabled profile signal was
removed: profile creation no longer contacts Stripe, and SDK 17's lazy module
exports made the old full-module autospec invalid. Serializer behavior remains
covered by the same validation and persistence assertions.

These are local results. Production and the existing development environment have
not been changed by this branch.
