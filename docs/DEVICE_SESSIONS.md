# Device sessions and transport follow-up

This branch is separate from the deployed focused-security release.

## Mobile account sessions

`api.DeviceSession` records a mobile sign-in's account, device model, platform,
OS/app version, creation, last-seen and expiry dates, and revocation time. Admin
supports filtering by device, platform, app/OS version and session state, and a
superuser can revoke selected sessions. It does not display bearer tokens or
credential hashes. Last Seen is activity observed by the server, not an online
presence indicator. Metadata is self-reported and is intended for usability
troubleshooting, never authorization decisions.

New mobile sign-ins receive independent 256-bit random credentials. Only SHA-256
digests are stored. Credentials expire after 90 days, are checked against the
current password authentication hash, and update last-seen at most every five
minutes. Logging out revokes only that session. Password changes invalidate these
new credentials. Browser sessions continue to use Django/allauth sessions.

Legacy shared DRF tokens remain compatible while older apps are in use. The new
app exchanges its legacy token for an independent device session when online.
The exchange does not invalidate another device still using the shared token.
Because a legacy shared token has no device identity, a logout performed offline
before that exchange can clear local access but cannot revoke only that legacy
device on the server. Retiring shared tokens globally needs a separate rollout
once old clients have upgraded. Do not claim that password changes invalidate
legacy DRF tokens.

The mobile revocation queue uses OS-backed secure storage and retains the
original token and API origin across offline logout. Network/foreground events
retry revocation even when signed out. A login change cannot redirect a queued
revocation to the new account. Before publishing a rotated token, authenticated
account IDs bind old/new cache scopes to the same account, preserving pending
records and operation IDs. Failed/superseded installations enqueue revocation of
the unused new token.

## Other changes

- Background retries count only currently retryable operations, excluding blocked
  conflicts and respecting retry delays. Review counts still include those items.
- Initial production HSTS is five minutes, with no subdomain/preload promise.
  `SECURE_HSTS_SECONDS` can be raised after validating HTTPS. Development remains
  at zero.
- New web flight creation saves the flight, approaches, holding and derived
  database totals in one transaction; failed inline writes roll back the entire
  save. Existing flight-edit and API transactions remain in place.
- Web logout requires POST and CSRF. Navbar Logout submits a form directly;
  visiting the logout URL cannot end a session.

Validation covers per-device logout, expiry, password changes, legacy upgrades,
metadata refresh, read-only Admin visibility, CSRF, offline revocation retries,
late-login races and blocked sync operations. The new model migration is
`api.0004_devicesession`.
