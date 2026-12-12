# Shared map preparation

Flight Detail, Aircraft Detail, and Routes use `flights.map_routes.flight_map_data`.
Aircraft and route lists use `map_queryset` to load only the map fields; monthly
and daily lists also join the registration displayed by their templates.
Flight Detail reuses its request-owned flight object, with aircraft, registration,
approaches, and lesson-state annotations loaded together.

Detail pages no longer populate the unused legacy per-user map cache. Legacy
endpoints remain available for compatibility. No persistent visit cache or database
migration was introduced.

## Lifetime visit history

Only the complete, owner-scoped Routes archive may pass `full_history=True`.
It reuses the route data already loaded for the map, avoiding a second read and
decode of the same history. The helper checks ownership and applies the existing
date/simulator exclusions before aggregating visits in date/primary-key order.

Filtered maps (individual flight, aircraft, year, month, or day) still query the
owner's lifetime history. Their popup counts must not be limited to visible flights.
All reuse is confined to a request, so edits and deletions need no new cache
invalidation mechanism.

## Local measurements — December 12, 2026

Same restored local database, account, and pages before and after. Each view had
one warmup followed by five timed requests; values below are medians. Measurements
include view execution and template rendering through RequestFactory, with read-only
database transactions. They exclude HTTP transport and browser map rendering and
are not production latency guarantees.

| View | Routes | Before | After | Queries before → after |
| --- | ---: | ---: | ---: | ---: |
| Flight Detail | 1 | 85.88 ms | 53.96 ms | 19 → 12 |
| Aircraft Detail | 79 | 79.77 ms | 59.25 ms | 10 → 10 |
| Routes: all | 3,228 | 252.45 ms | 157.31 ms | 7 → 6 |
| Routes: year | 136 | 95.88 ms | 64.43 ms | 10 → 9 |
| Routes: month | 2 | 83.75 ms | 57.65 ms | 9 → 9 |

Sorted JSON hashes of the full map payload match before and after on all five
pages, including route geometry, distances, airport visits, and grouping data.
Map templates and JavaScript layouts were unchanged by this optimization.

## Focused verification

123 Django tests passed across airport visits/resolution, monthly maps, query
performance, inline errors, mileage, lesson custody/live signoffs, route flags,
and contextual actions. Another 32 map JavaScript tests passed.

New regressions cover zero-query reuse of loaded complete history, account
isolation, future/simulator exclusions, absence of legacy map-cache writes, and
the rendered Flight Detail query budget. Existing tests cover lifetime history
on filtered maps and changes after flight edits/deletions. Timing thresholds are
not asserted in tests because machine load varies.
