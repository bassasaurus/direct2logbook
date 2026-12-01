# Flight role validation

Manual web and mobile entry uses Duration with full-duration role checkboxes.
At least one of PIC, SIC, Solo, Dual Received, or CFI is required for a completed
record. CFI alone is valid and never automatically selects PIC. Sim and XC do
not satisfy the role requirement. Incomplete mobile drafts remain allowed.

Both forms use the same checkbox interactions:

- PIC clears SIC; SIC clears PIC and Solo.
- Selecting Solo also selects PIC and clears SIC, Dual Received, and CFI.
- Dual Received clears Solo, SIC, and CFI while retaining PIC.
- CFI clears Dual Received and Solo while retaining PIC or SIC.
- As before, deselecting a role also clears its incompatible selections.

These are manual-entry shortcuts, not a global ban on imported combinations.
CSV partial role hours remain flagged for explicit review before saving. Existing
PIC/SIC selections are preserved during unrelated edits. The account owner must
review what time they are entitled to log; selecting CFI does not assert that
the instructor acted as PIC.

Web form and API validation merge updates with stored roles, reject removing the
last role, and allow replacing it with CFI. No new constraint banning combined
PIC/SIC selections has been introduced.

The local pre-removal audit found 3,712 flights, zero records without a role,
and zero nonempty persisted crew errors. Migration 0099 removes the obsolete
crew_error column, its post-save checker, admin display, cloning and presentation
references. Route and duplicate review remain in place.

Regression coverage includes actual web checkbox handlers, mobile toggle/schema
rules, form/API create and PATCH validation, imported selections, and CSV partial
hours review.
