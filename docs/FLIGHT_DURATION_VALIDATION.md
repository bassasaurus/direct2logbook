# Flight Duration validation

Completed aircraft flights and simulator sessions require Duration between 0.1
and 60.0 hours inclusive, stored to one decimal place. Missing, null, zero and
negative Duration are rejected. Durations above 30.0 through 60.0 hours show a
nonblocking review notice; they can still be saved or imported.

- Web forms and the API use model bounds plus shared record validation.
- Web input feedback and mobile form feedback show the same upper-limit wording:
  “Duration Cannot Exceed 60.0 Hours.”
- Mobile leg additions cannot increase Duration above 60.0. Incomplete drafts
  remain in the existing device draft store, outside the flight sync queue.
- CSV validation uses the shared flight rules. Its final preview identifies
  long entries for review without requiring acknowledgment or blocking import.
  Existing time-unit conversion and rounding remain unchanged.
- The database requires non-null Duration and checks the 0.1–60.0 range, including
  bulk inserts and direct updates that bypass form validation.
- Migration 0093 checks historical rows before applying constraints. If invalid
  rows exist, it stops and reports flight IDs; it does not repair or discard data.

The verified local development database was audited before implementation:
no missing, zero/negative, or above-60-hour Duration values were found. Production
has not been audited for these new constraints or migrated by this change.
PIC/SIC selections and partial-role CSV review behavior are unchanged.

## Verification

- Full Django suite: 1,917 tests, passing with four skips.
- Web/CSV JavaScript: 148 tests pass.
- Mobile: 400 tests and React Hooks lint pass, including local draft persistence,
  the 60-hour boundary, leg additions and nonblocking long-duration feedback.
- Migration drift and system checks pass. Migration 0093 was applied locally;
  PostgreSQL reports the range constraint validated and Duration NOT NULL.
- CSV summary tests pass again after sharing the review-message constant.

The broader run also required updating historical test fixtures that used blank
or 90-hour completed flights. It exposed an existing instructor-settings parity
issue: web-only disabled-field preservation now remains separate from API field
validation. The Admin registry test recognizes the existing, permission-protected
session-revocation action and checks secrets only where those model fields exist.
No new instructor or Admin feature is introduced here.

## Instrument time and Remarks follow-up

Actual Instrument and Simulated Instrument are each bounded by Duration for
both aircraft flights and simulator sessions. Shared validation merges stored
values on partial updates, so reducing Duration also rechecks the existing
instrument values. Migration 0094 adds database constraints with a read-only
historical-data preflight. CSV errors stay attached to their editable fields.
The local audit found no affected records for either field.

Mobile Remarks now matches Django's 500-character limit and rejects commas or
tabs anywhere in completed entries, showing the existing export-corruption
wording and red field outline. Invalid text can remain in local drafts for later
correction.

Lesson Details is a separate endorsement field. Its new/edited text limit is
2,000 characters; encrypted historical records are not rewritten or truncated.

Follow-up verification: the full Django suite passes 1,923 tests (four skipped),
all 149 web/CSV JavaScript tests pass, and all 402 mobile tests plus lint pass.

## Combined aircraft instrument time

For aircraft flights, Actual Instrument plus Simulated Instrument cannot exceed
Duration. Both fields receive feedback when their combined value is excessive;
changing either field or Duration revalidates the pair. Browser/mobile validation
compares rounded tenths to avoid floating-point false positives. Simulator
sessions retain their existing individual per-field bounds.

Migration 0095 includes a preflight and does not rewrite historical entries.
The local audit found flights 10749 and 10750 over the combined limit by 0.2 hours
apiece. The owner requested clearing Actual Instrument on both and setting Simulated
Instrument 0.5 hours below Duration: 4.5 and 3.7 respectively. Both changes were
saved atomically through model signals; All-aircraft and C172 summaries were
verified against source records. No combined overages remain, and migration
0095 is applied locally. Production is unchanged.

Combined-time verification: 1,928 Django tests pass (four skipped), 403 mobile
unit tests and lint pass, and all 150 web/CSV JavaScript tests pass.

## Landing counts

The API's former 20-landing maximum is removed. Counts accept zero and positive
whole numbers up to the existing PostgreSQL integer storage bound; optional
blank values remain null and count as zero for totals. An unrecorded Night Full
Stop count stays distinct from an explicit zero, and no legacy checkbox is used
to infer a qualifying count. Full stops cannot exceed Night Landings and require
positive Night time. Django remains authoritative for passenger currency.

Mobile mirrors these entry checks before completed entries enter its sync queue.
Only mobile's layout changes: Day Landings sits beside a bordered Night
section containing Night Landings, Night Full Stops, and Night Duration.
Day Landings stays outside that border. The web layout is unchanged.
No database migration is needed: existing integer types and full-stop constraints
already enforce the storage rules.

Verification: 863 API/flight/CSV/passenger-currency regression tests pass (three
capacity tests skipped), 21 focused landing tests pass, 405 mobile tests plus
lint pass, and 151 web/CSV JavaScript tests pass. A CSV entry with four Night
Landings and three Night Full Stops is verified to count four landings for day
recency and only three qualifying night full stops.

## Approach, Holding and Tracking validation

- New or edited approach rows require a positive whole count within PostgreSQL's
  integer range. Empty unused rows are ignored; a selected type with no count is
  rejected instead of silently discarded by the API. Legacy approach codes remain
  recognized. Mobile errors appear beside the appropriate row and input.
- Web create and update use the same ApproachForm. Live validation includes
  dynamically added approach rows. API errors retain the original row positions,
  including unused rows preceding a bad row.
- CSV exports that only provide an approach count keep that count with an
  unspecified type; no approach type is guessed. Existing unspecified counts
  remain editable/syncable. New manually entered counts require a type.
- Migration 0096 rejects zero counts at database level while preserving historical
  unknown/null counts. Its preflight stops on nonpositive recorded counts and
  reports IDs without rewriting data. The local audit found three null counts:
  approach IDs 58, 59 (flight 13367) and 118 (flight 14142).
- Web Holding formsets now set Flight.hold before saving, inside the transaction.
  API writes also mirror that flag into the legacy Holding relation for PDF and
  export compatibility. Tracking remains a separately entered boolean.
- Currency and API reads honor historical related Holding rows as well as the
  flight flag. This addresses 18 local legacy mismatches without changing records.
  Unattached historical Holding rows are not attributed to any flight.
- Tests cover typed and unspecified CSV counts, web and API input bounds,
  whole-transaction rollback, mobile snapshot sync/retry and per-row error paths.

Approach follow-up verification: 25 focused Django checks passed, followed by
10 integrity/snapshot/retry checks; 406 mobile tests and lint passed, and 116 web
JavaScript tests passed. The iOS simulator showed a red count outline and
“Enter approach count.” for a selected ILS with no count. Migration 0096 was
applied only to the audited local development database and PostgreSQL confirms
its check is validated. No production migration or deployment was performed.
Currency test fixtures use no Approach row for zero approaches, rather than
creating a zero-count row that the new constraint rejects.
The API/CSV/currency regression run completed with four zero-count fixture
errors; after correcting those fixtures, all 180 Home/currency tests passed.
API/CSV checks had no failures. Historical unknown approach counts remain
untouched and need user review before being assigned a count.
