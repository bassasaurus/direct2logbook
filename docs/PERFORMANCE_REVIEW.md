# Performance review: logbook and monthly map lists

The first measurement uses synthetic records in Django's disposable test database.
It does not load-test production or measure complete browser/network render times.

## Baseline and change

| Measured component | Flights | Before | After |
| --- | ---: | ---: | ---: |
| Logbook queryset and rendered table | 1 | 5 queries | 3 queries |
| Logbook queryset and rendered table | 40 | 161 queries | 3 queries |
| Monthly queryset and registration access | 1 | 2 queries | 1 query |
| Monthly queryset and registration access | 40 | 41 queries | 1 query |

These are component query counts, excluding authentication, pagination counts,
base-template/context queries and other page work. The monthly component count
also excludes archive date-navigation queries. This is not a claim that a full
page executes only one or three queries or loads a corresponding factor faster.

The logbook fetched each flight's aircraft, registration, approaches and holds
individually while rendering. `select_related` now joins the two single-object
relations to the flight query; `prefetch_related` loads approaches and holds in
two additional queries for the displayed page. Pagination remains 40 rows.

The monthly list now joins registrations, and map generation reuses the same
owner-scoped, month-filtered queryset that the template renders, avoiding another
flight query and duplicate loading of route payloads. Map routes, ownership
filters, pagination and displayed fields keep their existing behavior.

## Regression coverage

```bash
python manage.py test flights.tests.test_query_performance flights.tests.test_monthly_map flights.tests.test_flights_CRUD
```

The query tests compare one and forty flights, check that related details still
render, and exclude another user's flight. Existing monthly-map tests check date
and owner filtering and route output. The tests print the component counts.
No migration, dependency or server configuration change is required.

## Remaining review

The home dashboard performs many independent aggregates and should be measured
separately before changing its currency/statistics calculations. Browser asset
sizes, map payload sizes, large-account indexes and production request latency
also remain outside this first change. Avoid broad caching until ownership,
freshness and invalidation requirements are clear.

## Home dashboard: repeated per-request calculations

The next pass measures the complete rendered home response with Django's test
client, synthetic owner/foreign-user flights, and three recent ASEL landings.
Unlike the earlier table-component numbers, these counts include authentication,
context and template work. Counts vary with account contents and cache warmth.

| Dashboard fixture | Before | After |
| --- | ---: | ---: |
| Three flights, one aircraft, cold Site/template caches | 77 queries | 64 queries |
| Three flights, one aircraft, warmed caches | 74 queries | 61 queries |
| Three flights, 21 aircraft, warmed caches | 114 queries | 61 queries |

Each landing-currency helper used to run twice to retrieve its count and current
flag. Each now runs once, unpacking its existing result. The medical helper runs
once instead of five times. No formulas or currency windows change, and nothing
is cached between requests. Missing aircraft registration/import information is
now found with two correlated `Exists` predicates in a single aircraft query,
keeping both child lookups scoped to the logged-in owner. Onboarding flags use
`exists()` rather than loading all aircraft, registrations or flights into memory.

Regression tests verify helper call counts, current/non-current landing results,
medical current status, onboarding flags, owner isolation, registration/import
handling, and a constant query count when adding 20 aircraft. Run:

```bash
python manage.py test home.tests.test_dashboard_performance
```

This reduces duplicate work but does not combine the many independent totals and
aggregates. It does not benchmark production latency or revise aviation currency
rules. Those are separate reviews, not implied by these query-count reductions.

## December 1, 2026: API, summaries, Home, maps and assets

This pass uses 100- and 5,000-flight synthetic accounts in a disposable local
PostgreSQL database. Each account has one aircraft/registration, and 100 flights
have approaches and holding. Times below are medians of three warmed runs,
including SQL capture overhead. API authentication is forced; Home includes its
normal session/template work. These are local component/request measurements,
not production latency, a concurrent-user load test, or browser frame rates.

| Operation | Flights | SQL before → after | Median ms before → after |
| --- | ---: | ---: | ---: |
| Download 100 flights | 100 | 602 → 4 | 245.16 → 37.06 |
| Download 100 flights | 5,000 | 602 → 4 | 171.84 → 30.19 |
| Render Home | 100 | 76 → 41 | 76.26 → 45.57 |
| Render Home | 5,000 | 76 → 41 | 168.88 → 84.22 |
| Save an existing flight | 100 | 156 → 54 | 83.58 → 47.94 |
| Save an existing flight | 5,000 | 156 → 54 | 197.79 → 57.01 |

Changes and safeguards:

- Flight GETs join aircraft/registration and prefetch approaches/holding once.
  Serialization and revision hashing reuse the same children. Writes still query
  fresh children; the original revision algorithm is checked for compatibility.
- Lifetime, role, instrument, simulator and rolling totals now use conditional
  aggregates instead of separate queries for each field. Equipment, propulsion
  and weight summaries batch their reads too. Existing rounding, imported
  balances, historical NULL simulator flags, owner scopes and date cutoffs remain
  intact. Summary writes remain in their existing transactions and CSV batching.
- Home reads category totals once and reuses its default instrument snapshot.
  Instrument reports are evaluated only for categories with instrument records
  or completed IPCs, including the historical unclassified/imported scope.
  Results are compared with independently evaluating every category. No personal
  data is cached between HTTP requests. Reports remain synchronous; this pass
  does not introduce tab-loading requests or background worker services.
- Identical map routes share geometry, with each flight retaining its selection
  and mileage. A test with 1,000 identical flights creates one route layer.
  Distance labels are created on demand. Ordinary arcs use zoom-dependent detail;
  polar/high-latitude, antimeridian, wide and >=5,000 km arcs retain 200 steps.
  Zooming refines arcs, and the actual vendored Vincenty generator is compared
  with its original 200-step paths (endpoints and <=1 pixel deviation on the
  tested domestic, transatlantic, polar and antimeridian examples).
- Signature Pad, formsets, jQuery UI and confirmation libraries load on their
  consuming pages, rather than globally. Table helpers load only with tables.
  Render tests check dependency ordering and that ordinary pages omit them.
  Asset byte sizes and real browser/Lighthouse performance were not measured.

Reproduce the synthetic request benchmark against an isolated test database:

```sh
python manage.py test operations.tests.test_performance_paths --noinput
```

Set `PERFORMANCE_RESULTS` to a local file to append JSONL measurements. Do not
point benchmark setup scripts at an application database. Fixed SQL regression
checks live in `api.tests.test_flight_list_performance`; summary-source, rolling,
record-change, device, CSV recovery, currency and signing tests cover behavior.
No migration, dependency upgrade, production configuration or API shape changes
are required.

The companion mobile branch caches immutable SQLite display snapshots, detects
both local queued writes and writes from other connections, and memoizes flight
cards. Its benchmark uses Node SQLite, not a phone: at 5,000 retained records,
warm reads fell from 12.418 ms/two queries to 0.004 ms/one version check. Cold
reads increased from 16.294 ms/two queries to 21.882 ms/three queries because the
snapshot is built and checked; at the normal 100-row download window the cold
change was 0.669 → 0.747 ms. These are storage-read timings, not UI frame rates.
The cache is bounded to four namespaces and remains owner-scoped. Durable
outbox requests and generation/duplicate protections are unchanged.

### Completed verification

Focused runs passed 188 Django checks (including the two synthetic benchmark
cases), 120 mobile logic/storage tests, and 38 web JavaScript tests. Coverage
includes independently reconciled summary numbers, rolling boundaries, edits and
deletions, ownership, API revisions, CSV batching/interruption/retries, currency,
signatures and feature-asset ordering. Django checks, the migration-drift check,
mobile ESLint, and iOS/Android Expo exports passed. These were focused runs, not
the complete repository suites.

On the dedicated iOS simulator, the actual app/API passed both flight creation
and an offline-save/restart/reconnect/refresh scenario. The latter left zero
server flights/receipts while offline and exactly one flight/receipt after sync
and refresh; exact values and IDs were checked. The screen harness was corrected
for shared test-only encryption keys, the inspected system password prompt,
keyboard/viewport actions, local calendar-day expectations and grouped iOS
accessibility labels. No production signing or encryption configuration changed.

Both branches are committed locally for review. Production and the existing
localhost:8000 UI work were preserved. Temporary databases and API/Metro
listeners created for this verification were removed. The separate UI branch
also edits maps/templates; reconcile those changes and rerun map-sharing/layout
checks when preparing the combined release. Production concurrency, real-device
memory/FPS, and complete browser load performance remain unmeasured.

### December 2 release additions

Home and mobile stats downloads now check whether the signed-in owner's stored
rolling summaries are current. Nullable, read-only `rolling_as_of` dates on Stat
and Total record the day each row was successfully calculated. Missing or older
stamps trigger recalculation only of that user's stale rolling windows, YTD and
Last Flown. Lifetime totals and source flights are unchanged. Already-current
rows cost one combined existence query on Home (42 queries in the earlier
one-aircraft warmed fixture). Passenger and instrument currency still use live
queries.

The daily command skips current rows, supports `--force` for an explicit repair,
and retains reporting for unsupported historical categories. Worker/request
races use the same owner lock and recheck row freshness inside the transaction;
failed transactions do not leave success stamps, and an older worker cannot
replace a newer day's results. The freshness date is visible read-only in Admin.
Migration 0102 adds two nullable columns; existing mobile response fields and
schema version remain unchanged.

The combined UI release also keeps the wrapping years navigation below the
navbar, removes automatic document scrolling on map date navigation, and allows
regional maps to auto-fit without the old 4.5 zoom cap. Map framing and image
preview were checked on localhost, including a 390-pixel viewport.

Dedicated route maps now size to the available viewport below navigation before
Leaflet initializes, keeping their bottom edge visible without a page scroll.
Detail-page map heights remain unchanged.
