# Flight validation boundaries

Web forms, API requests (including mobile sync), and CSV imports use
`flights.record_validation` for flight business rules. Keep new cross-field
rules there, with parity tests in `flights/tests/test_record_validation_parity.py`.

- `validate_flight` validates effective flight values, merging omitted update
  fields with the stored record. An explicitly submitted blank/false value is
  a change, not an omitted field.
- `flight_time_errors` owns duration, night, and individual/combined instrument
  comparisons. Numeric parsing, nonnegative/finite checks, precision, and
  field-specific required messages stay in the adapters and model fields.
- `flight_approach_errors` validates the approaches remaining after a write.
  It shares the Visual exception and instrument-time requirement across all
  three entry points. Callers supply effective child rows: web excludes deleted
  forms, legacy API PATCH merges rows, and mobile sync replaces the list.
- `approach_locations.approach_airport_errors` checks recorded airports against
  route codes. The API reports an `approaches` error; CSV adds its row/location
  context; web uses its route-populated airport choice field.
- Device rules remain in `simulator_validation`, launch rules in
  `launch_methods`, and shared date, remarks, runway, and operating-rule
  validators retain their existing entry points.

Adapters still own representation and workflow rules. CSV role-hours review,
file parsing, staged aircraft resolution, and row labels differ intentionally
from JSON parsing and web form fields. A CSV missing an operating-rule column
receives its account default after review. Unknown CSV aircraft identities are
checked again once resolved. API nested errors keep row positions. These are
not reasons to duplicate flight business rules in the adapters.

Model validators/constraints remain the last integrity boundary. Do not add
blanket full validation to every model save: historical metadata exceptions,
untouched legacy role/classification values, and existing signed records must
remain supported. PIC and SIC together remain importable/reviewable; CFI alone
is a valid role. Validation must not save data or silently repair records.

For changed rules, test web/API/CSV parity as well as partial updates, explicit
clears, deleted approaches, invalid-write rollback, and mobile retry receipts.
