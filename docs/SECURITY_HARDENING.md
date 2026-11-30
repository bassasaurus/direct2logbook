# Focused security hardening

This change does not upgrade dependencies or alter application identifiers.

- Mobile replay masks all text, images and vectors. Signature-specific masking
  remains enabled. Network bodies remain excluded. Before releasing a native
  build, inspect a replay of login, medical information and signature capture.
- `/api/users/` is read-only and account-scoped. Verified email changes stay in
  the account email flow.
- Basic authentication and the unused DRF login/logout routes are removed.
  Existing mobile token authentication remains supported.
- Token login allows five attempts per normalized account and thirty per source
  address in a five-minute window. All attempts count, including successes.
  Counters use keyed hashes and database row locks across workers; they do not
  store passwords, usernames or IP addresses. Old windows are pruned on login.
  Account budgets apply across source addresses. Client identification reuses
  allauth's existing trusted-proxy boundary (one Nginx hop in production). Only
  the rightmost Nginx-appended address is trusted; visitor-supplied prefixes are
  ignored. Deployment verifies the Nginx forwarding rule and private socket
  before stopping services. Missing client identity fails closed.
  These limits are not a substitute for network-level abuse protection.
- Ownership-protected record views also enforce subscription access.
- `/sentry-debug/` is removed, including in development.
- PDF requests serialize on the account: an existing pending request is reused;
  uncertain delivery requires review; terminal requests have a five-minute
  cooldown. Existing worker retries remain responsible for recovery.
- Aircraft images are read-only through the general API. Existing image URLs
  remain available, and mobile sync already excludes uploaded images.

Deferred work includes token lifecycle changes, HSTS rollout, conflict retry
scheduling, dependency upgrades, GET logout, flight-form transactions and
structural cleanup.

## Validation

- Full Django discovery exercised 1,882 tests (four skipped). Four expectations
  depended on removed behavior: two inactive-user page fixtures and two uses of
  the public crash route. Those fixtures/URL tests were updated without relaxing
  access checks. The affected groups and the API/PDF security checks were rerun:
  287 tests passed, including PostgreSQL concurrency tests for login and PDFs.
- All 383 mobile tests and ESLint passed.
- All 141 web JavaScript tests passed.
- Django system checks, migration consistency checks and diff whitespace checks
  passed. No production deployment or native build was performed.
- Release verification additionally passed 14 proxy/auth tests, including Unix
  socket requests, spoofed forwarded prefixes and separate real client budgets.
