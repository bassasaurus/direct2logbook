# Endorsement service boundaries

`endorsement.endorsements` remains a compatibility export for existing imports.
New application code imports from the module that owns each responsibility:

| Module | Responsibility |
| --- | --- |
| `endorsement.forms` | EndorsementForm fields, defaults, validation, authorization preview, and request-field normalization |
| `endorsement.documents` | Wording and consent constants, canonical hashing, document preparation, and initial signed snapshot payloads |
| `endorsement.signing_service` | Signing authorization, account/flight/invitation locks, retry receipts, immutable storage, lifecycle/reminder updates, and delivery scheduling |

Forms retain `document()` as a thin delegate to `build_document()`. The signing
service uses `signing_payload()` after acquiring the same locks as before.
Document helpers do not query or write the database; they preserve the original
keys, coercions, wording, version constants, and canonical JSON hashing.

The signing service retains the original transaction and callback boundaries.
An existing receipt is still returned before checking a consumed invitation;
changed request details remain rejected. Private-link and account signing,
challenge verification, corrections, participant linking, reminders, and
recipient selection keep their existing rules.

No migration, signed-record rewrite, template/consent version change, or API
payload change accompanies this split. Internal callers use the owning modules;
legacy imports resolve to the same class/functions rather than wrapper copies.
Clock-dependent form tests now patch the form module's clock dependency.

`test_service_boundaries` checks compatibility exports, document serialization,
and an original canonical signing hash without database access. Existing catalog,
security, relationship-grid, correction, reminder, delivery, PDF, and race tests
exercise the complete workflow through the separated modules.
