# Simulator data validation

New completed device entries require FFS, FTD or ATD, a nonblank Device ID, and
BATD/AATD when ATD is selected. Duration remains 0.1–60.0 hours. Device entries
have no aircraft registration, operating rule or XC credit. Training Program is
optional (121, 141 or 142). Practice does not automatically require Dual.

The optional Instrument–Airplane training flag requires a represented airplane,
Dual, and positive simulated-instrument time within Duration. This flag records
the user's assertion about approved instruction; it does not verify device
approval or grant certificate credit. Existing credit caps are unchanged.
Web, API and CSV use server validation. Mobile repeats input checks for offline
entry but consumes server-calculated totals and credit results.

## Database and historical records

Migration 0098 checks existing records before adding constraints. It marks only
fully unclassified historical simulator rows with a private, noneditable
legacy_device_metadata flag. It does not infer a device, instructor, registration
or training credit. Other incomplete/conflicting metadata stops the migration
with flight IDs for review, before any logged values are changed.

New records default to no legacy exemption. The flag is not part of the API's
writable fields. Classifying a legacy session clears the exemption and the
historical registration through the normal form/API flow. Constraints reject
partial device metadata, invalid ATD classifications, registration on a modern
device session, stale device fields on aircraft flights, credit flags without
Dual/instrument time, and simulator XC. Ownership/pair constraints remain active.
Category-dependent training validation stays on the server; credit reports also
filter the represented category from Aircraft, without duplicating category data.

The local audit found eight unclassified simulator records and no aircraft
flights with device metadata. After migration those same eight records retain
30.0 simulator hours and 16.8 simulated-instrument hours. All three new
PostgreSQL checks are validated. No production migration has been performed.

## Update behavior

An API hour field explicitly submitted as an empty string is cleared to null.
A field omitted from PATCH keeps its previous value. Clearing the instrument
portion while retaining the training-credit flag is rejected rather than
silently retaining the old hours.

Simulator Duration and role selections remain excluded from aircraft flight
hours, counts, passenger currency, and maps; device/IACRA and training-program
summaries stay separate. Incomplete local drafts remain outside completed sync.

## Verification

- Full Django suite: 1,955 tests, OK with four skips (467.434 seconds).
- Mobile: 411 tests and lint pass.
- Web JavaScript: 118 tests pass.
- Migration drift/system checks and diff whitespace checks pass.
- The full run also caught a PDF input-compatibility issue from the prior Holding
  change; the renderer now accepts legacy inputs without a direct hold attribute.
- Historical simulator test fixtures explicitly use the legacy marker; modern
  fixture devices have complete metadata and no aircraft registration. Tests of
  malformed credit data use mocked source rows instead of bypassing constraints.
