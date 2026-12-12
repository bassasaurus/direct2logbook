# Training delivery

Signing invitations now use the same durable-delivery pattern as signed PDF
copies, correction notices, invalidation warnings, and student notices:

1. Save the workflow record and delivery intent in the same database transaction.
2. Publish to the existing Celery worker only after commit.
3. Lock the delivery before sending, record attempts/success, and skip completed
   work. Broker failures leave the persisted intent available for recovery.
4. Use the existing `recover_training_requests` job to recover pending work.
   No extra service or cron entry is required.

`endorsement.delivery` provides the common bounded broker publisher and email
transport policy. SMTP waits are limited to 15 seconds. Existing task names,
email backends, subjects, HTML/plain-text content, recipient rules, and signing
permissions remain unchanged. Immediate security-code and rescission-confirmation
emails keep their existing workflow, using the same bounded email transport.

## Invitations

`EndorsementInvitationDelivery` stores the rendered message encrypted with the
existing record encryption keys. It includes the private signing link, so its
payload is excluded from Admin and cleared after delivery or cancellation.
Admin exposes only delivery status and timestamps; operators cannot edit/replay
these records there. Existing historical requests are not changed or backfilled.
The schema migration is `signature.0043_invitation_delivery_outbox`.

A submission retry reuses the same invitation and email intent. Sign On This
Device creates no invitation email. Resending retains the previous token and
expiry until the replacement email is accepted, then rotates the token. Repeated
resends while an email is pending reuse that intent. The emailed link gets its
full 24-hour lifetime when delivery is accepted, so a queue delay does not shorten it. Expired unsent intents are
cancelled before preparing a fresh resend. Revoked, consumed, deleted, or expired
requests do not send stale invitation emails.

The HTTP response means the request was saved and its email queued. A mail outage
no longer discards the request or requires re-entering the form. The worker and
recovery sweep retry it. Failures while creating the request/outbox still roll
back the entire operation, including replacement/correction changes.

Email transport is at-least-once: if a server accepts mail and the worker dies
before committing its success marker, a retry can deliver the same message
again. The single invitation, immutable signed record, token checks, and
submission IDs protect against duplicate signing; SMTP cannot promise exactly
one inbox message.

## Testing

`test_invitation_delivery` uses real transaction commits and concurrent database
connections for commit/rollback, transport/broker outages, resend cutover, stale
requests, encrypted payload handling, and duplicate worker execution.
`test_delivery_policy` checks bounded transport and privacy-safe logging.
Existing TestCase signing fixtures explicitly drain invitation delivery intents
through `test_delivery_support`, since their outer transaction never commits.
Their email/signing assertions still exercise the real renderer and worker.
