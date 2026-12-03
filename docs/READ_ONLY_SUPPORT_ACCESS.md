# Read-only support access

Superusers can open a user in Admin and select **View as This User (Read Only)**
under Support. Enter a support reason, then start the session. Inactive accounts
and superusers cannot be targets. No credentials are requested or changed.

The package is pinned to django-impersonate 1.9.5. Only our CSRF-protected
start/exit wrappers are exposed; the package's GET start/list/search routes are
not installed. Sessions last 15 minutes. A banner identifies the target and
provides Exit Support Access. Existing subscription and ownership checks still
apply, using the target user.

## Restrictions

- Only GET/HEAD requests to the reviewed `DISPLAY_ROUTES` allowlist may run as
  the target. New endpoints are denied until reviewed. All APIs are denied.
- Signing pages (including private-link signing), correction/rescission actions,
  invitations, imports, exports/PDFs/audits, billing, authentication, account
  changes, Admin and media URLs are denied, even for GET requests.
- Signing services independently reject users marked as impersonated.
- Home does not refresh derived statistics during support access. The profile
  does not generate checkout authorization tokens.
- Sensitive support responses use no-store/private cache controls and vary by
  Cookie. Target identity is never a fallback to administrator identity.
- Administrator status, target status, audit-session binding and expiry are
  checked on each request. The session key rotates on entry; its salted digest,
  rather than its raw value, binds the audit record to the browser session.

Read-only support still exposes the user's displayed private information to the
administrator. Use it only for a legitimate support reason. Do not enter secrets
or certificate numbers in the reason. A denied action currently shows a 403;
Back returns to the support view, where Exit restores the administrator.

## Audit

**Admin → Accounts → Support Access Sessions** records administrator, target,
reason, start, expiry, end and termination reason. Audit entries cannot be added,
edited or deleted in Admin. The session digest is hidden. This replaces the
package's built-in log, which otherwise stores raw Django session keys.

Idle sessions expire at `expires_at` even without another visit. `ended_at` is
recorded when the browser explicitly exits, or next requests a page after expiry
or access revocation. Viewing this record does not schedule services or jobs.

## Installation and validation

Install requirements and run migrations (`accounts` and `impersonate`). No new
service or mobile API changes are required. Production deployment is separate.

Focused tests cover authorization, CSRF, audit persistence, timeout, account
revocation, session/target tampering, read-only routing, signing-service denial,
cache headers, Admin permissions, and ordinary instructor/account workflows.
