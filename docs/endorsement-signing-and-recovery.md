# Endorsement signing and recovery

## Release scope and entry points

Endorsements are a web feature for this release. Mobile endorsement work remains on its feature branch and is not part of the mobile release. Django owns the catalog, validation, wording, and date calculations.

Formal endorsements, including BFR and IPC, start from Training. Only signed Lesson Details starts from Flight Detail and requires the associated flight. Existing formal endorsements linked to flights keep their references and signed snapshots. Flight indexes are correlation references outside the signed endorsement wording.

The catalog contains 91 FAA definitions plus Lesson Details. A.21, A.56, A.63, A.67, A.87, and A.90 are hidden from new choices. Their definitions remain available for historical records, existing signing invitations, PDFs, and corrections. The separately deferred examples A.22/A.40/A.41/A.95/A.96 remain excluded. See the [catalog audit](endorsement-catalog-audit.md).

## Signed records and custody

The pilot enters details and emails an expiring private invitation to the instructor. The instructor reviews the exact text, draws their signature on their own device, and explicitly consents. New invitations require a connection. Email access does not establish identity, certificate validity, qualifications, or completion of training; the signer certifies those facts.

New encrypted snapshots include the exact consent/version, signing method, document digest, client signing time, server receipt time, and any original record/correction reason. The record hash covers the snapshot. Historical records retain their original wording, versions, and hashes without retroactively invented verification evidence. PostgreSQL update protection prevents normal SQL updates of signed content; a database administrator can still alter or disable that protection.

Corrections require the same instructor email and a newly signed replacement. Originals, replacements, invalidations, and their reasons remain in the custody history. Signed records cannot be edited through Admin. Deletion is disabled by default and can be enabled temporarily using Admin → Signature → Endorsement Testing → Allow Endorsement Deletion; normal user-facing custody/invalidation behavior is unchanged. PDF delivery to the pilot and instructor is queued after the signed transaction commits; persisted delivery rows support retries without losing the signature if the broker or email provider fails.

## Solo authorization dates and restrictions

The primary endorsement date controls the written authorization where configured. Forms that depend on a qualifying training date collect that date separately and apply their reviewed training-recency limit. Actual electronic signing timestamps remain in the audit trail. Instructor credential expiration/recent-experience selection uses Month/Year, separately from these full dates.

Applicable student-solo authorizations allow an instructor-selected shorter duration within the reviewed 1–90-day limit. Other solo forms use their own optional limits; no universal 90-day or month-end rule is applied. Authorization expiration appears in the review and signed document before submission. Conditions/weather restrictions are included where applicable. Changes require a fresh review and signature; resending an invitation never extends the authorization.

## Key backup and restore drill

1. Back up the entire signature key file, including previous keys needed for older records, separately from database backups. Use an encrypted password manager attachment or encrypted offline archive; restrict access to the operator responsible for recovery. Do not put keys in Git, email, application logs, or database rows. Keep a second encrypted recovery copy and its recovery credentials in a separate location.
2. Back up PostgreSQL using the verified backup workflow. A database backup alone cannot recover signatures without the matching keys. Record the backup dates and key rotation dates without copying the key contents into the record.
3. Restore a verified database backup into an isolated development database. Use local/console email, Stripe test mode, disabled outbound delivery tasks, and no production worker connection. Restore the key backup to an owner-only regular file (`chmod 600`). Never replace a production key to run this drill.
4. Against that isolated database, run:

   ```sh
   python manage.py verify_signature_recovery --key-file /private/path/restored-signature.key
   ```

   The command reads without updating records, authenticates encrypted data, checks endorsement hashes, and generates PDF copies in memory. It prints only record counts or a generic failure. An empty database is not evidence that a key works: confirm the restored database contains representative historical signatures and endorsements from before and after each rotation.
5. Independently open representative downloaded PDFs, compare them with copies retained by the pilot/instructor, and record the drill date, backup identifiers, counts, result, and operator. Retain no unencrypted temporary key or PDF copies after the drill.
6. Run a drill after key rotation and periodically with backups. Keep old keys while records still depend on them. Loss of all matching keys is irreversible; a newly generated key will not decrypt older signatures.

Email provider acceptance is not proof of receipt or retention. The pilot and instructor remain responsible for retaining and presenting their records. The app's electronic signatures are not certificate-based PDF digital signatures and this implementation does not itself establish FAA compliance.

## Signing-link handling

Signing URLs are bearer credentials. The response uses no-store, no-referrer and noindex headers; the raw token is not persisted in the database or returned to the pilot API. Redact `/training/sign/` paths from reverse-proxy, access-monitoring, support and analytics logs. Do not paste live links into issue trackers. Configure HTTPS and the trusted production host before use; local console emails are only for development. Database administrators and email providers are still trusted parties. SMTP acceptance is not proof of delivery; a pilot can cancel and send a new invitation if necessary.

## Flight references

The original numeric flight ID appears above the date in the logbook and as the flight index on new endorsements and their PDF copies. This keeps references stable, sequential by record creation, and straightforward to search during inspection. The index identifies the associated log entry; it is not part of the signed endorsement wording. A signed snapshot retains its original index when the flight is removed. Internal keys, API IDs and URLs stay unchanged. No endorsement is inferred solely from a flight's presence or index.

## Current signing and development delivery

The active flow uses an expiring, single-use emailed invitation, explicit consent and a drawn signature. It does not send a second email code. Legacy email-code proof is still verified when an already-issued request supplies it; historical audit data is retained. The audit identifies the method as `email_invitation_link` for new signatures and records the invitation, recipient, document digest and server timestamp. Link possession does not verify FAA credentials.

Pending invitations have Resend on web and mobile. Resending rotates the private link, is limited to once per minute and five sends per invitation, and leaves the prior link intact if the provider rejects sending. The draft stays unchanged; qualifying training dates and solo limits are not extended by resending.

Local restored development defaults to console email. Explicit `LOCAL_RESTORE_LIVE_EMAIL=True` uses the configured Mailgun backend; the developer has enabled it in the ignored local `.env`. Stripe remains in test mode. PDF delivery is always queued in Celery, including live local email; local development needs a worker attached to its isolated local queue. A broker outage leaves signed records saved and pending for retry. To run `restore_local_backup`, temporarily set `LOCAL_RESTORE_LIVE_EMAIL=False` for that command.

A temporary signing tunnel can use `LOCAL_ENDORSEMENT_PUBLIC_URL` and the exact origin in `LOCAL_RESTORE_CSRF_TRUSTED_ORIGINS`. The current local gateway allows only private instructor-signing routes and static assets. No tunnel bearer link is committed to the repository.

## Temporary Admin deletion during testing

Use **Admin → Signature → Endorsement Testing → Allow Endorsement Deletion**. This checkbox defaults to off in every database, including production, and takes effect immediately after Save. No environment change or server restart is required. Only active superusers can view or change it; Admin records who changed it and when. Turn it off when testing ends. Training and endorsements remain available to all signed-in users; this control only affects Admin deletion.

When enabled, active superusers can use Delete on an endorsement or the confirmed Delete Selected action. Related delivery and invalidation records are deleted together. Signed content remains read-only, other staff cannot delete endorsements, and the public Training pages continue to use corrections/invalidation. Existing protected replacement relationships still apply when deleting only part of a correction chain. Deletion is permanent and does not retract PDFs already emailed or downloaded.

## Live form preview

The web form displays its complete unsigned wording immediately, using bracketed field labels for missing values. Django replaces those placeholders with cleaned entries as fields are filled; unknown dates show placeholders rather than fabricated expiration dates. Instructor credentials are previewed separately from the certification body. Validation and signable wording remain separate: incomplete draft text cannot create an invitation or become a signed snapshot. Completed previews use the exact wording sent for instructor review.
