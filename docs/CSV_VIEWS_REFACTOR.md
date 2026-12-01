# CSV wizard view boundaries

`csv_app.views` is now a package. Its public facade continues to export the same
14 decorated HTTP handlers, and URL names/paths, form fields and response formats
are preserved. URL configuration imports those handlers explicitly.

| Module | Responsibility |
| --- | --- |
| `views/upload.py` | Upload inspection, worksheet selection and initial format recognition |
| `views/mapping.py` | Column matching and date-order confirmation |
| `views/references.py` | Registry suggestions, aircraft creation and tailnumber resolution |
| `views/corrections.py` | Row correction, exclusions and possible-duplicate decisions |
| `views/review.py` | Final preview, queue submission and import progress |
| `views/exports.py` | Logbook CSV download and import-template download |
| `views/presentation.py` | Shared template contexts, progress payloads and wizard rendering |
| `views/workflow.py` | Preview transitions through references, rows, dates and final review |
| `views/guards.py` | Editing eligibility and reference-review stage ordering |

Business logic remains in the existing adapters, validation, records, rows,
duplicates, submission and worker modules. Reference-first imports still resolve
Aircraft → Tailnumbers → Flights. No model, migration, upload-limit, time/date
interpretation or record-saving change is part of this refactor.

## Shared policies

- Wizard rendering uses one helper, preserving the template and caller's status.
- Preview edit guards consistently reject expired previews with 410 and submitted
  imports with 409. Plain-text and rendered feedback keep their previous wording.
- The reference-first continuation decision lives in the workflow module rather
  than being repeated by the date and record handlers.
- Ownership-scoped batch queries remain visible in each handler. Transaction,
  login, HTTP-method and CSRF decorators stay on the same handlers.
- Import submission and status deliberately do not use the edit guard: an already
  submitted import must remain available for safe retries and progress reporting.
  Submission retains `non_atomic_requests` and the existing queue/idempotency path.

The original 28 function bodies/decorators were AST-compared after the mechanical
move, allowing only the required relative-import depth adjustment. Shared-helper
extraction followed that verified move. Existing HTTP-security test assertions
were retained; their mock target now points to `views.review.queue_csv_import`,
where the dependency is consumed.

## Validation

- Standard CSV suite: 338 tests, passing with the three opt-in capacity tests
  skipped in that run.
- Five added HTTP-boundary tests pass, covering all public handlers, CSRF,
  ownership, expired/submitted response formats, progress and completed retries.
- All 36 existing CSV JavaScript tests pass.
- Django system checks and migration drift checks pass; no migration is needed.
- All three PostgreSQL 10,000-entry acceptance cases pass against a separate
  disposable database with broker/email delivery mocked: concurrent accounts
  with duplicate worker delivery, interruption at entry 5,000 followed by retry,
  and an 18.4 MiB wide export. Saved records, approaches, holding and totals are
  verified, including separation of device time. The run took 1,071 seconds.
- Local acceptance measurements: concurrent workers took 179 seconds, the retry
  worker 315 seconds, and the wide-file worker 339 seconds. The process peaked
  at 567.4 MiB during the wide-file case. These Mac test measurements are not a
  production capacity guarantee and do not change production upload limits.

Native mobile screen testing is a separate task and is not replaced by these web
checks. The local development server and production have not been switched to
this checkout or modified by the tests.
