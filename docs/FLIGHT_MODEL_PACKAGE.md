# Flight model boundaries

`flights.models` remains the public import path. Django loads the package's
`__init__.py`, which imports each concrete model exactly once.

```text
flights/models/
    __init__.py          Public model and legacy helper exports
    aircraft.py          Aircraft, TailNumber
    flight.py            Flight, FlightQuerySet, LogbookSequence
    training.py          Approach, Holding
    previous_totals.py   Imported (Previous Aircraft Totals)
    totals.py            AircraftTotal, AllTotal, Power, Regs, Weight,
                         AircraftAttributeTotal
    airports.py          MapData
    fields.py            Existing shared validators and upload callback
```

Model names, app labels, tables, fields, constraints, ordering and save behavior
are unchanged. Relations retain their existing targets. Aircraft deletion checks
import Flight and Imported inside the method to avoid circular model imports.
Historical migrations can still import `flights.models.user_directory_path`;
the callback retains that serialized path.

Model-specific tests patch the date validator in `flights.models.flight`, where
the save methods now resolve it. The CI selector treats model package files as
shared model changes, just as it treats `models.py`.

## Saving and recalculation

- `flights.saving` owns transactional web/API writes, account checks, signed
  lesson locks, and related approach/holding writes.
- Model save methods retain numbering, normalization, default application and
  their existing validation hooks.
- `flights.change_coordinator` tracks source changes and requests affected
  summaries and route recalculation. Its receivers stay inside model save
  transactions; a calculation failure rolls back source changes.
- `flights.summary_batch` defers CSV summary work until the batch is ready,
  before the outer transaction commits.

Aircraft totals are derived rows keyed by account and aircraft name. Older
renames can leave an obsolete label alongside the current total. Aircraft
summary recalculation now removes labels with no matching Aircraft in that
account before calculating affected totals. It does not merge stale totals,
modify source flights or previous balances, or touch other accounts. Normal
renames still remove the previous label and calculate the current one in the
same transaction.

This refactor requires no database migration.
