# CSV orchestration boundaries

The wizard's pages, transitions, field parsing, and presentation remain unchanged.

- `csv_app.orchestration.preview_state` prepares staged rows with defaults,
  exclusions, source indexes, XC review flags, and source metadata. It also owns
  completion receipt updates and clearing the source content after import.
- `csv_app.orchestration.validation` checks final preview readiness, expiry,
  record snapshots, required choices, and overlap review. Existing row/field
  validation stays in `rows`, `validation`, and shared flight validators.
- `csv_app.orchestration.execution` owns transactional flight writes and final
  confirmation. It retains account-first locking, duplicate completion receipts,
  stale-worker guards, date-zone scope, atomic rollback, and summary batching.
- `csv_app.orchestration.notifications` sends the existing completion email after
  commit; transport failures do not undo imported flights.

`csv_app.csv_import` retains its public imports. The Celery task keeps its original
`csv_app.csv_import.csv_import` name so already-queued messages remain usable.
Views still construct their existing contexts, and the background task still
claims its batch before calling the same confirmation API.

Tests patch dependencies in their owning module. In particular, completion email
patches target `orchestration.notifications.email_confirmation`; interruption
patches target `orchestration.execution.csv_import`.
