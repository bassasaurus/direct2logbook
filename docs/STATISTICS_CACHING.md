# Statistics caching

Stats uses the existing Django cache backend; no extra service or scheduled job is needed.

- Year summaries are keyed by owner, selected year/cutoff, selected-year flight content, and the prior comparison period's dates and durations.
- Career summaries are keyed by the owner's dated duration history.
- Airport visits and distances share a resolved route history across years. Its key includes the owner's flight IDs, dates, routes, and explicit airport choices. Repeated route/choice combinations resolve only once per build.
- Changes through forms, bulk imports, queryset updates, and deletions change the appropriate content fingerprints without depending on save signals. Unrelated yearly summaries remain reusable.
- Cache entries expire after five minutes, bounding reference-airport staleness and obsolete-key storage. Cache failures fall back to live calculations.
- All-time cards can legitimately change after edits to any year. First-visit and connected-trip calculations can also depend on earlier years.
- Unit preferences are applied after the cached calculations. No cached HTML is shared between accounts.

The small flight projection is still read on each request to verify freshness. A warm report needs one flight query with the local-memory cache used in tests; database-backed cache deployments also perform cache-table lookups.
