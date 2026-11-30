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


## Issuing-instructor records

Settings enables the CFI tab and stores an optional instructor certificate number.
Starting an endorsement from the CFI tab leaves the pilot/student fields blank and
prefills the account owner’s instructor name, email, and saved certificate number.
Student-initiated endorsements have no issuing-instructor checkbox. Expiration/recent-experience type and month are saved in Instructor Features on
web/mobile Settings and prefill new instructor-initiated endorsements. Settings
normalizes the chosen month to its last day. Ground instructors do not need an
expiration/recent-experience date. The instructor email must match the account’s
email. Instructor-initiated web forms offer Sign Here (authenticated owner only)
or Mobile Device (the existing private email link). Sign Here redirects to the
same touchscreen signature/consent form without sending an invitation email.
Its audit method is `authenticated_instructor_account`, with the account user ID;
it does not claim mailbox-link verification or FAA qualification verification.
The unsigned draft still expires after 24 hours, is immutable during signing,
and supports cancellation, editing, retries, and resumption from the Instructor tab.

The mode is preserved in the signed encrypted document and immutable record.
The CFI tab separates issued records, pending invitations and correction requests
from endorsements received as a pilot. Issuing an endorsement to a student never
updates the instructor’s own BFR/IPC reminders.

Signed records are retained without an automatic purge. The CFI list shows a
minimum retention date three calendar years after signing or the latest result
update, whichever is later. Expiration/invalidation does not remove the stored
record; account holders remain responsible for their own copies. The instructor
recordkeeping source is 14 CFR § 61.189(b)–(c).

Student knowledge-test results allow Pending, Passed or Failed. Practical-test
records also allow Discontinued. Results and test dates are account-owned metadata
with separate change history; they never modify the signed endorsement. The CFI
list uses mutually exclusive checkboxes and a test date; saving a Passed or Failed result with a test date locks those controls. Pending and
Discontinued remain editable.
The last-column themed lock button explicitly unlocks them for corrections. This
UI lock is an accidental-edit guard; the original signed document stays immutable.


## Test endorsement corrections

Knowledge-test and practical-test endorsements (including pre-solo knowledge)
expose Correct / Replace rather than standalone invalidation. The old standalone
URL redirects to the correction confirmation and never invalidates a test record
from a direct POST. A correction requires a reason, preserves the original signed
snapshot and audit trail, marks it invalid on confirmation, and prepares a separate
replacement requiring a new instructor signature. Test results are separate metadata;
a failed test does not invalidate an endorsement. Rescission remains limited to solo
authorizations through the existing instructor-confirmation flow.
