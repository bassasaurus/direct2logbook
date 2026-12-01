# Web integration verification

Branch: `integration/web-security-validation-cleanup`
Base: `ef71514` (local master and origin/master at integration time).

The integration snapshots five existing sets of local work without modifying
their original branches or working copies:

| Commit | Included work |
| --- | --- |
| `c791d93` | Web device sessions, logout security, atomic flight creation, data integrity and form/interface changes |
| `1e7b096` | Remove 25 unused dependency pins, upgrade Stripe to 17.1.0, billing SDK compatibility |
| `7f7c7d2` | Repair profile trial-provisioning utility |
| `3567dea` | Supported production runtime paths and deployment documentation |
| `efb3f82` | CSV wizard view-module refactor and HTTP-boundary tests |

All source patches combined without content conflicts. One trailing blank line
was removed from api/authentication.py during the integration whitespace check.
No mobile changes are included.

## Combined validation

Validation used the isolated clean Python 3.12 dependency environment, including
Stripe 17.1.0. It did not reuse the normal development environment's old packages.

- Full Django suite: 1,982 tests passed, four skipped, 97.316 seconds using four
  isolated PostgreSQL test databases. No external billing or email operations.
- Combined flight/site and CSV JavaScript suite: 167 passed.
- pip check: no broken requirements.
- Django system checks: passed.
- Migration drift: no changes detected, using a temporary check database which
  was created and dropped by the check.
- Shell syntax checks: deploy/gunicorn_start and deploy/production.sh passed.
- Static collection and Git whitespace checks: passed.

The capacity tests remain opt-in; their existing separate 10,000-entry evidence
is documented in CSV_VIEWS_REFACTOR.md. This integration does not increase the
production import limits.

## Release state

The combined work is committed locally for review. It has not been pushed,
merged into master, or deployed. The running development server and production
services were not switched to this worktree. Production data needs the normal
migration preflight/review before deployment; historical values are never
inferred to make a migration pass. The external live Gunicorn launcher also
needs the installation step in PRODUCTION_RUNTIME_PATHS.md when released.
