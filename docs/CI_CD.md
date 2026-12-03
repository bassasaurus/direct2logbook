# CI and manually triggered production deployment

## What runs automatically

GitHub Actions runs **CI / Django and JavaScript** for every pull request targeting
master and every push to master. The workflow uses Ubuntu, Python 3.12.16, Node 22
and an isolated PostgreSQL 16 service. The service container runs on GitHub's
runner; no Docker installation is needed on the production server.

The job installs uv 0.13.6 in a separate tools environment, creates an application
virtualenv, and synchronizes it to the exact requirement pins. It checks dependency
compatibility, Django configuration and missing migrations; runs Python checks
selected as described below and the complete JavaScript suite; applies migrations
to the empty CI database; collects static files and checks deployment script syntax. Third-party actions are
pinned to verified commit SHAs and receive read-only repository permissions.

### Pull requests: targeted Python checks

`deploy/ci_checks.py` selects tests from the actual checkout's Git diff against the
PR base commit. Checkout includes history so this works for fork PRs, deleted
files, and renamed files without a GitHub API changed-file pagination limit.
The diff head must be the commit actually checked out (the PR merge commit in
Actions); missing/invalid commit context fails the check instead of guessing.

- Reviewed Python entry points select explicit regression modules. Admin changes
  exercise registration, permissions, account deletion and signed-lesson locking;
  support access includes ownership and signing restrictions. Signing and invitation
  services retain catalog, security, races, retry and mobile integration checks.
  Common Home/Profile/flight view and form entry points select their rendering,
  validation, ownership and integration checks. Files without a reviewed mapping
  still run their whole app and related regressions.
- Changed test modules run directly. Deleted test modules are not invoked.
- Certificate Progress templates select airplane/category progress tests; the
  endorsement form selects catalog/form, ground-training and instructor rendering
  tests. Unreviewed endorsement templates still run the whole endorsement app.
  Other template changes select relevant rendering/form tests. Shared templates,
  styles, and JavaScript select a cross-page UI smoke set. The complete JavaScript
  suite remains cheap enough to run on every PR.
- Models/migrations, dependencies, and unfamiliar code receive a broader cross-app
  safety set. New/deleted applications do not silently produce an empty test run.
- Documentation-only and empty diffs still run CI/deployment-verification and
  project URL checks. CI/deployment changes add deployment-script regressions.
- CSV backend changes still run the CSV app's capacity/retry tests; those expensive
  tests are not selected just for a CSV template change.

The job logs selected labels and reasons and puts the Python test scope in the
Actions summary. Overlapping app/module labels are deduplicated. Update the maps
in `deploy/ci_checks.py` when adding apps, integrations, or renaming mapped tests;
a missing mapped test fails explicitly. Reviewed mappings are complete scopes and
do not automatically add the generic whole-app related checks. Model/migration
and unknown-code fallbacks remain conservative. An empty targeted selection is rejected
so Django cannot interpret it as a request to run the whole suite.

To inspect a selection locally without running tests (use full commit SHAs and
the currently checked-out commit as HEAD_SHA):

```bash
python deploy/ci_checks.py --event pull_request --base BASE_SHA --head HEAD_SHA --plan-only
```

PR checks provide focused feedback, not exhaustive coverage. Cross-app failures
can first appear after merge; production remains blocked until master CI passes.
New pushes to a PR cancel its obsolete in-progress check. Master runs are not
cancelled in progress. The required check name stays **Django and JavaScript**;
no branch-protection change or additional Actions permissions are needed.

### Slow-test timings and progress

Both PR and full-master runs pass `--durations 25 --timing` to Django. The test
log lists the 25 slowest tests (including setup/teardown) plus database setup,
teardown and total run time. Use these measurements before removing coverage or
changing parallelism; a slow test is not automatically an unnecessary test.
The Actions summary identifies the selected scope and notes where timing output appears.

CI exposes configuration checks, the selected Django test run, and
migration/static/JavaScript checks as separate steps. The required job name
remains **Django and JavaScript**. No production checks, deployment CI reuse,
full-master coverage or branch protections are weakened.

### CI fixture performance

`logbook.settings_ci` uses Django's fast MD5 hasher for synthetic user/password
and signing-code fixtures. Production `logbook.settings` keeps its normal
password policy. Production hash algorithms remain available as fallbacks in CI;
a focused regression verifies that production-format passwords still validate
and incorrect passwords fail. No password validators, access controls, encryption
or signature-integrity checks are disabled. The complete master suite is retained.

Use the timing report to measure the resulting master-run improvement. A focused
before/after benchmark does not establish the full-suite speedup. Parallel execution
remains a separate change: temporary media paths and subprocess/encryption state
need isolation before enabling workers.

### Master: one full suite before deployment

Every push to master runs the complete Django suite once, with all JavaScript,
configuration, migration, static, and deployment-script checks. Non-PR reusable
CI invocations also use the full suite. The deploy workflow verifies the existing
successful result for that exact master SHA; it never launches another suite.
Redeploying the same current master commit reuses its pass, even if that result
is older. A newer failed, pending, or cancelled rerun still blocks deployment.

`logbook.settings_ci` supplies fake service keys, in-memory mail/broker/cache and
local file storage. No production secrets, broker or database are required by PR
tests. DATABASE_URL must be explicit; the workflow supplies its throwaway database.
Production continues to use logbook.settings.

## What runs manually

After this workflow is merged into master and production setup is complete:

1. Open **Actions → Deploy production → Run workflow**.
2. Select **master**. Other refs fail the branch guard.
3. The selected commit must already have a successful push-CI run on master.
   Deployment verifies that exact SHA without reinstalling the CI environment or
   rerunning its test suite. Missing, pending or unsuccessful CI blocks deployment
   before production secrets are available. Wait for CI and run deployment again.
4. GitHub's production environment protections, if configured, require approval.
5. The server verifies it is clean/on master and that the requested exact SHA is
   still the current master head. If master advanced, run the workflow again.
6. A fresh backup is uploaded and download-verified before service changes begin.
7. Django and Celery stop for a short maintenance window. Code fast-forwards,
   dependencies synchronize (including removal of unused packages), checks and
   migrations run, and static files are collected.
8. Both services start; Supervisor and a public HTTPS login-page check must pass.

Deployment runs are serialized in GitHub and locked on the server. A failed
backup leaves the running app unchanged. Failures after stopping services leave
them stopped for reviewed repair rather than guessing at a database rollback.
The script records previous/target/success revisions in the private
`/home/blakepowell/deploy-state` directory. Deployment installs or updates only the managed aircraft-registry cron entry,
preserving other cron jobs. It does not change Nginx configuration, startup
scripts or environment files.

This is an in-place deployment matching the current server layout, with planned
downtime. It is not a zero-downtime release system. Cron jobs still run on their
existing schedules; review migrations that could conflict with those jobs.

## One-time production setup

These steps grant GitHub's production deployment job access to the app account.
Do not place a private key in the repository, chat, or PR. Use a dedicated key,
not your personal SSH key, and keep it only in the production environment secret.

### 1. Verify the existing paths/tools on the server

```bash
/home/blakepowell/venv312/bin/python --version
/home/blakepowell/python-upgrade-tools/bin/uv --version
command -v supervisorctl
command -v flock
command -v curl
cd /home/blakepowell/app
git status --short
```

Expected: Python 3.12, uv 0.13.6, Supervisor at `/usr/bin/supervisorctl`, and a
reviewed clean checkout. If necessary, update uv in its tools environment only:

```bash
/home/blakepowell/python-upgrade-tools/bin/python -m pip install 'uv==0.13.6'
```

Verify backups remain configured and `manage.py backup_database` succeeds using
the production app environment. Confirm Supervisor already uses venv312 for both
services. Review any untracked server files rather than deleting them blindly.

### 2. Create a dedicated SSH key on your Mac

```bash
ssh-keygen -t ed25519 -f ~/.ssh/direct2logbook-actions -C direct2logbook-actions
```

For unattended deployment this dedicated key must have an empty passphrase.
Add the public key (`.pub`) to `/home/blakepowell/.ssh/authorized_keys` on the
server, prefixed with `restrict ` to disable forwarding and PTY access. This still
allows commands as blakepowell, including access to the application configuration.
Keep the existing personal SSH key entries intact.

### 3. Allow only the required unattended Supervisor commands

On the server, use `sudo visudo -f /etc/sudoers.d/direct2logbook-deploy` to add:

```sudoers
blakepowell ALL=(root) NOPASSWD: /usr/bin/supervisorctl stop logbook celery, /usr/bin/supervisorctl start logbook celery, /usr/bin/supervisorctl status logbook celery
```

Validate with `sudo visudo -c`. The workflow does not need unrestricted passwordless
sudo. Stopping Celery respects its configured graceful shutdown/stopwaitsecs.
Before each deployment, let long-running CSV/PDF/billing jobs finish where possible.

### 4. Verify and pin the SSH server host key

Get the trusted fingerprint from your existing server session:

```bash
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

On your Mac, collect the host entry (replace SERVER_HOST with the actual IP/domain):

```bash
ssh-keyscan -t ed25519 SERVER_HOST > /tmp/direct2logbook-known-hosts
ssh-keygen -lf /tmp/direct2logbook-known-hosts
```

Compare fingerprints before trusting the file. The workflow requires strict host
verification; it does not trust a fresh ssh-keyscan result during deployment.

### 5. Configure GitHub's production environment

In **Settings → Environments**, create **production**. Restrict deployment branches
to **master** only. You can also require a reviewer; do not enable prevention of
self-review if you need to approve deployments as the sole maintainer.

Add environment variables:

| Variable | Value |
| --- | --- |
| PRODUCTION_HOST | Server IP/domain used in the verified known-host entry |
| PRODUCTION_USER | blakepowell |
| PRODUCTION_DEPLOY_ENABLED | true, only after all setup checks pass |

Add environment secrets:

| Secret | Contents |
| --- | --- |
| PRODUCTION_SSH_KEY | The dedicated private key from your Mac |
| PRODUCTION_KNOWN_HOSTS | The fingerprint-verified known-host entry |

SSH uses port 22. The enable variable defaults to absent, so deployments fail
before connecting until setup is deliberately completed. Database, Stripe, Mailgun,
Sentry and B2 secrets stay on the server and are not copied into GitHub.

## Required PR check

Once the CI check has succeeded on a PR, protect master and require the
**Django and JavaScript** check from GitHub Actions before merging. Keep it current
with master. Do not use pull_request_target to execute untrusted PR code or pass
production secrets to the CI workflow. A human merge/deployment step remains.

## Failure and rollback

Read the Actions log and `/home/blakepowell/deploy-state/last-attempt`. If services
were stopped, fix the failed step before restarting. Schema changes need a reviewed
rollback plan; blindly checking out older code or restoring a database can discard
new writes or make code incompatible with the schema.

For a reviewed code-only rollback with no incompatible migrations, use the recorded
previous revision, synchronize its requirements with the tools uv against venv312,
run Django checks/collectstatic, then start logbook and celery and verify HTTPS.
Keep the off-server backup and existing restore procedure available.

## Sources

- https://docs.github.com/en/actions/tutorials/use-containerized-services/create-postgresql-service-containers
- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request
- https://github.com/actions/checkout#fetch-all-history-for-all-tags-and-branches
- https://docs.github.com/en/actions/concepts/workflows-and-actions/deployment-environments
- https://docs.astral.sh/uv/pip/sync/

## Post-deployment smoke checks

After the SSH deployment succeeds, Actions runs `python3 deploy/smoke.py` from the
GitHub runner. It checks the public login/signup forms, signup reCAPTCHA, linked
same-origin CSS/JavaScript, and anonymous redirects for home and CSV upload.
Requests use HTTPS certificate verification and a 15-second timeout each. Missing
content, unexpected redirects, and unavailable assets fail the workflow with the
failed check in its log. This checks HTTP content, not browser rendering or Google
verification. It does not log in, submit forms, create users, send email, or queue jobs.

A smoke-check failure occurs **after deployment**: the new code stays running.
Inspect the failing URL and server logs; do not assume a red workflow rolled back.
The earlier server-side deployment failure handling remains unchanged.

For a manual check from your Mac:

```bash
python deploy/smoke.py
```

After changes affecting authenticated flows, use a dedicated test account and:

1. Sign up and complete email verification (or use Google); confirm trial details.
2. Sign out and sign back in.
3. Create a test flight and confirm it appears correctly in the logbook.
4. Preview and confirm a small CSV import; wait for the completion message and
   verify the imported records, then delete the test records.
5. Request a logbook PDF; confirm the live status completes and the email arrives
   with a readable attachment.

These authenticated checks remain manual until a dedicated production test account
and cleanup procedure are configured. Automated read-only checks do not prove
Celery processing, Stripe provisioning, or actual email delivery.

## Allauth client IP behind Nginx

Production defaults `ALLAUTH_TRUSTED_PROXY_COUNT` to 1; development defaults to 0.
The environment variable of the same name can override this for another topology.
This matches Nginx's `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for`
and Gunicorn's private Unix socket. Allauth uses the rightmost forwarded address,
which Nginx appends, rather than trusting a visitor-supplied prefix. Keep Gunicorn
inaccessible directly from the Internet. Revisit this setting if the proxy chain
changes; do not disable rate limiting to resolve IP detection errors.

Without this configuration, a Unix-socket request can have no `REMOTE_ADDR`, and
allauth rejects authentication with `Unable to determine client IP address` (403).
After deploying, verify email/password login in a fresh browser session.

## Reusing CI verification during deployment

The `Verify existing master CI` job uses a read-only Actions token to query
GitHub's `ci.yml` workflow runs, restricted to event `push`, branch `master` and
the exact `GITHUB_SHA` selected by Run workflow. A successful PR run is not a
substitute: squash merges produce a different master commit that must pass CI.

The latest matching run must be completed with conclusion success. Its workflow,
repository, branch and SHA are checked again in the response. The required
`Django and JavaScript` job must also have succeeded in that run's exact attempt;
a skipped job or an old successful attempt cannot satisfy the gate. Missing runs,
API errors, unexpected responses, pending/failed/cancelled runs or jobs all block
the deployment. There is no bypass or fallback to testing an older commit.

Run deployment after the CI check for master is green. If you start too early,
wait for CI to finish and rerun deployment. The gate does not wait for tests,
trigger a new CI run, or access production secrets. It uses Python's standard
library and no new packages or third-party Actions.

PR CI uses targeted Python checks; master CI runs the complete suite. The production backup, dependency sync,
Django checks, migration plan/application, collectstatic, Supervisor restarts,
HTTPS health check and read-only smoke tests are unchanged. The server still
rejects deployment if master advances after the workflow was dispatched.

API reference: https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-workflow

## Full-suite parallel execution

Master and reusable CI still discover every Django test, with no app or tag
exclusions. The workflow requests four Django processes, each with an isolated
PostgreSQL test database. Django distributes test classes among them; migration
audits and concurrent import tests remain enabled. Targeted PR runs stay serial. PRs modifying the CI workflow, test runner, CI
settings or CI dependency file run the full suite too, so runner changes are
validated before becoming the master gate.
`requirements-ci.txt` includes the exact production pins plus `tblib==3.2.2` so
worker failures retain readable tracebacks. Production installs still use
`requirements.txt` and do not install this CI-only helper.

For a serial diagnostic run, omit `--full-suite-processes` (defaults to one).
The allowed range is one through four. Slow-test and database/total timing
reports remain enabled. The deployment gate still requires a successful complete
master run for the exact deployed SHA.
