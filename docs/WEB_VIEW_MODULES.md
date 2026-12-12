# Web view responsibilities

Public URL names and paths are unchanged. The modules below contain the actual
HTTP handlers; shared saving, validation, delivery, and PDF services remain
outside the views.

## Flights

`flights.views` remains the public import path, now backed by a package:

- `common`: ownership/subscription checks, owned forms, database feedback,
  related-record modals, and protected reference deletion.
- `lookups`: aircraft/tailnumber autocomplete, route airport checks, and the
  existing cached GeoJSON endpoints.
- `routes`: year/month/day map archives.
- `logbook`: logbook pagination, remarks, and expanded lesson rows.
- `records`: flight creation, update, detail, deletion, and airport confirmation.
- `aircraft`: aircraft creation, update, detail, and deletion.
- `tailnumbers`: aircraft/tailnumber lists and tailnumber CRUD.
- `previous_totals`: Previous Aircraft Totals views and serialized balance writes.

The form mixin imports FlightCreate only in its database-error handler to avoid
an import cycle while preserving the existing special handling for creation.

## Training

`endorsement.endorsement_views` remains a compatibility export module. Its
handlers live in `endorsement.views`:

- `common`: record-list destinations and remembered creation mode.
- `catalog`: received/issued records, training tabs, and certificate progress.
- `creation`: the creator-role action, form workflow, and live preview.
- `records`: signed details, downloads, audit, lifecycle state, and invalidation.
- `invitations`: cancellation, resend, and invitation polling.
- `signing`: private-link/account signing and the common signing response.
- `corrections`: instructor review, correction requests, and lesson correction.
- `solo`: rescission request and confirmation.
- `instructor`: test-result recording.

CSV views already use the same pattern, grouped by wizard stage. Smaller view
modules are left intact.

Tests patch dependencies in the module that uses them, for example
`flights.views.records.get_map_data` and
`endorsement.views.signing._signing_response`. URL/import contract tests live in
`operations.tests.test_view_imports`. The reviewed flight-view CI selection
covers the new package paths, including ownership and integration regressions.
