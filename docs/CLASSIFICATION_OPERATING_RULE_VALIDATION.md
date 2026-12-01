# Operating rules and aircraft classification audit

## Completed flight rules

Actual flights require one of 91, 121, 125, 135, or 137. Simulator entries clear
Operating Rule before saving and contribute no operating-rule flight hours.
These rules are enforced by shared web/API validation, CSV validation, and the
existing flight_operating_rule_valid / flight_operating_rule_required constraints.
Account defaults apply only to new flights. Changing a registration or account
default does not rewrite saved flights. API legacy snapshots are read-only.

The historical exception is for an existing blank rule with a saved snapshot.
It does not permit an unsupported explicit value. Web and mobile now enforce
that distinction before submission, matching server validation.

## Aircraft classifications and changes

Category/class pair validation is shared by web/API, and CSV aircraft resolution
uses AircraftForm. Airplane, Rotorcraft and Lighter-Than-Air require compatible
classes. Glider and Powered-Lift have no class choice. Mobile uses the same
category/class matrix. Category switching clears incompatible class selections;
hidden engine/equipment selections are normalized on web/API and mobile.
Flight aircraft changes clear the selected registration on both platforms.

New aircraft require one applicable engine and one wake category. Untouched
historical gaps remain editable. Mobile now preserves those unchanged selection
gaps in the same way as web/API, including Save-button and field feedback.
Changing the engine/classification requires a valid applicable engine; changing
the wake selection requires exactly one wake category. No wake value is inferred.

## Local audit

Read-only audit of d2l_local_production:

- 28 aircraft, all with compatible category/class pairs.
- Four aircraft have historical blank wake selections.
- 3,712 flights, including eight historical simulator sessions.
- 98 actual flights have preserved missing/ambiguous operating-rule snapshots.

No historical classification, wake selection, operating rule, or totals were
rewritten. No new schema migration is needed for this audit. Existing warnings
about airport resolution and duplicate review remain meaningful; no additional
persisted classification-warning checker was found to remove.

## Validation results

- Complete Django suite: 1,960 tests, passed; four skipped (434.248 seconds).
- Web JavaScript suite: 131 passed.
- Mobile suite: 415 passed; ESLint passed.
- Migration drift and whitespace checks passed.

Coverage includes the category/class matrix, incompatible class/equipment
clearing, historical wake edits, unsupported legacy operating-rule selections,
CSV aircraft creation through the shared form, per-flight rule summaries,
simulator exclusion, and sync receipt replay.
