# Endorsement workflow and reusable Profile signatures

The workflow package is `endorsement`, with templates in `templates/endorsement`.
Django Admin displays its heading as **Endorsements**. Signed formal endorsements
and Flight Lesson records remain in the existing `Endorsement` model; `LES`
identifies a lesson. Signed snapshots, hashes, and custody history are retained.

The user's reusable personal signature is stored in
`Profile.encrypted_signature`. Capture forms/views/templates now live under
Profile. No plaintext image or vector-stroke field is added to Profile. Existing
owner-bound ciphertext is copied byte-for-byte before removing the old Signature
model/table. Any legacy image encountered by the migration is encrypted first.
Reversing the migrations restores ciphertext to the original table.

The deployment provisions/verifies encryption keys before migrating. Existing
keys must be retained; losing a key cannot be repaired by generating a replacement.
The key setup command checks both old and new storage during the transition.
Web capture, mobile signature revisions, logbook PDFs, rotation, and recovery
checks use the Profile field. Removing a reusable signature clears only that
field, never the Profile or the account.

## Stable internal identities

The app's migration label remains `signature`, so deployed migration history,
database table identities, content types, and permissions remain valid. This is
an internal identifier, not the Python package or Admin display name. Continue to
address its migrations by that label when using Django management commands.

Existing Celery task names (`signature.tasks.*`) are explicitly retained while
implementation modules move to `endorsement.tasks`. This permits previously
queued work and database schedules to finish normally after worker restart.
Existing public URLs, mobile API schemas, and signing-token salts are unchanged.

## Lesson and expiration presentation

Training tabs are Endorsements, Lessons, and Certificate Progress. Lessons lists
all owned signed LES records, including historical and invalidated records, with
independent pagination. Formal checks remain in Endorsements.

Lessons require an instructor signing invitation but do not generate emailed
PDF copies or subsequent notification emails. Pending old copy/notification
records are cancelled by the migration; already sent delivery history remains.
Lesson edits still preserve and invalidate the original signed record according
to the existing custody rules. Corrections require a new signature.

Expired list rows retain the normal table background, use muted text, and have
no clickable links. PDF download links are also hidden on expired detail pages.
Stored records and authorized archival PDF endpoints remain retained.
