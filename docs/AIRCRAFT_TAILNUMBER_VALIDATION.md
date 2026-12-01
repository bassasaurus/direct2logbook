# Aircraft and tailnumber validation

The local development audit checked all 3,712 flights: no cross-account
relations, mismatched aircraft/tailnumber pairs, or actual flights without a
tailnumber were found. All four ownership/pair composite foreign keys and the
actual-flight registration constraint are installed and validated in PostgreSQL.
Eight existing simulator records have blank device metadata and a historical
registration. These records are preserved.

## Entry behavior

Changing Aircraft Type clears Tailnumber on both web create/edit and mobile.
Reselecting the same type preserves it. Mobile clears the value in the same
Formik update as the aircraft change and resets the picker's search text, so a
stale registration cannot flash a mismatch or be submitted for the new aircraft.
Restoring a draft does not itself clear a valid saved aircraft/tailnumber pair.

Mobile completed-flight validation checks the selected aircraft and registration
against account-scoped merged server/offline reference records. Matching pending
local aircraft and tailnumbers are valid while offline. Missing, unavailable or
mismatched selections cannot become completed queued flights. Incomplete drafts
remain separate. The server remains authoritative and checks ownership and pair
consistency again, including PATCH updates and CSV confirmation.

New API simulator entries must provide Device Type and Device ID (plus the
existing ATD requirements); normal device entries clear Registration. A PATCH
omitting Registration no longer clears the historical registration on a legacy
simulator record. Unrelated legacy edits do not invent device metadata.

## Stored data safeguards

Existing composite foreign keys enforce user ownership for Flight aircraft,
Flight registration and Tailnumber aircraft, plus matching Flight aircraft and
Tailnumber aircraft. They also reject parent edits that would corrupt linked
flights. Coherent corrections of the complete relationship within one transaction
remain possible. CSV saves resolve only the importing user's records and roll
back the batch on a conflicting pair.

Aircraft → Tailnumbers → Flights remains the sync order. A flight is not sent
while its aircraft or registration has an unacknowledged local change. Tests run
the sync coordinator with delayed acknowledgments and blocked dependencies.

## Retired checks

Migration 0097 removes aircraft_type_error and registration_error. Their
post-save checks, Admin columns, and persisted-error presentation are removed.
Post-save airport ambiguity and crew checks remain pending their own audits;
field validation and operational/sync failure handling remain necessary.
The migration was applied only to the local development database.
