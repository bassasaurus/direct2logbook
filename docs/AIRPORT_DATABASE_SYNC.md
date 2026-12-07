# Airport reference data refresh

`sync_airports` reads the official OurAirports worldwide airports, countries, and
regions CSV downloads from https://davidmegginson.github.io/ourairports-data/.
The OurAirports data is public domain: https://ourairports.com/data/.
Schema: https://ourairports.com/help/data-dictionary.html.

## Protected initial production update

After deployment and migration, run this once, separately from the monthly job:

```bash
cd /home/blakepowell/app
set -o pipefail
/usr/bin/flock -n /home/blakepowell/logs/airport-sync.lock /home/blakepowell/venv312/bin/python manage.py initial_airport_sync 2>&1 | tee -a /home/blakepowell/logs/airport-sync-initial.log
```

This creates a fresh full database backup using the existing encrypted Backblaze
storage, downloads and verifies it, and only then applies the airport update.
Any backup or verification failure stops the update. It does not modify cron or
prune backups. Preserve the printed backup remote path, SHA-256, and JSON report.
Future daily backup retention still applies; keep a separate protected copy if
this checkpoint needs to outlive normal retention.

Database write failures roll back the airport transaction. If an unforeseen data
problem appears later, disable the monthly airport entry first. Retrieve the exact
pre-update backup using `DATABASE_BACKUPS.md`, verify its recorded SHA-256, and
restore it into a separate recovery database with
`pg_restore --exit-on-error --no-owner --no-privileges`. Compare affected
`flights_mapdata` rows (including their `identifiers`) with the audit report before a
targeted correction. Existing airport IDs are retained. Do not blindly delete new
airports, since users may have selected them after the update.

A full production restore is a disaster fallback requiring stopped web/workers
and a plan for newer records: it would also roll back flights, accounts and billing
state created since the backup. Recovery is manual to avoid overwriting newer user
data. A verified archive is an integrity check, not a guarantee of correct source
semantics or a replacement for an isolated restore test.

Check existing flights/maps, route validation, and CSV preview after the initial
run, then enable the monthly entry below. The local database already received its
initial update; its pre-update dump is `/tmp/d2l-before-airport-sync.dump`.

## Monthly automatic cron job

The normal production path is `scheduled_airport_sync`. Each invocation downloads
fresh official datasets and **applies safe additions and updates automatically**.
There are no prompts or manual approval steps. Closed/missing airports remain,
and uncertain identities are skipped while the rest of the refresh proceeds.

After deploying the airport sync migrations,
append the entry from `deploy/airport-sync.cron` to the existing production user's
crontab with `crontab -e`. Do not replace the existing backup/monitor entries.

```cron
30 8 1 * * cd /home/blakepowell/app && /usr/bin/flock -n /home/blakepowell/logs/airport-sync.lock /home/blakepowell/venv312/bin/python manage.py scheduled_airport_sync >> /home/blakepowell/logs/airport-sync.log 2>&1
```

The server runs UTC, so this is **08:30Z on the first of every month**, after the
existing 08:00Z database backup. `flock` prevents overlapping scheduled runs.

- Cron output: `/home/blakepowell/logs/airport-sync.log`.
- Each run writes a separate dated JSON report under
  `/home/blakepowell/logs/airport-sync/`, including source hashes, changes, and
  skipped identities. The directory is created automatically outside the Git
  checkout. `AIRPORT_SYNC_REPORT_DIR` or `--report-dir` can override it.
- Download/schema/database failures exit nonzero and are sent to the existing
  Sentry service when production monitoring is active. These alerts use the
  existing Sentry issue notification rules. A missed cron invocation is not
  detected by exception reporting alone.
- Skipped matches are recorded in the report, rather than stopping the monthly
  update or requiring interaction. They remain eligible for a later review.

To run the same job immediately while keeping the cron schedule:

```bash
/home/blakepowell/venv312/bin/python manage.py scheduled_airport_sync
```

The cron entry is prepared in the repository, not installed by deployment. Add it
once after deployment. The existing logs directory must already be writable by
`blakepowell`. Reports should be included in normal log retention planning.

## Optional preview and manual commands

`sync_airports` remains available for previews and troubleshooting. Without
`--apply`, it writes no airport records. `--dry-run` is also accepted.

```bash
python manage.py sync_airports --report /tmp/airport-sync-preview.json
```

For an exact-source preview/apply, download all three official CSVs and supply
all three local files together. The report includes proposed field changes,
additions, aliases, skipped rows, source SHA-256 hashes, and a UTC timestamp:

```bash
python manage.py sync_airports \
  --airports-file /path/airports.csv \
  --countries-file /path/countries.csv \
  --regions-file /path/regions.csv \
  --report /tmp/airport-sync-preview.json

python manage.py sync_airports --apply \
  --airports-file /path/airports.csv \
  --countries-file /path/countries.csv \
  --regions-file /path/regions.csv \
  --report /path/to/logs/airport-sync-applied.json
```

Omitting local files downloads the current official datasets over HTTPS, with a
timeout, 50 MiB per-file limit, and redirects restricted to the official host.
Download URLs are fixed in the command, not read from CSV contents. No new
external packages are required.

## Identity and preservation

- OurAirports' integer `id` is stored separately from the application's primary
  key. Subsequent syncs match that source ID, even when airport codes change.
- The first sync links an existing row only when its unique ICAO match is in the
  same country and within 2 km, or a unique nearby code match is in the same
  country within 2 km. Duplicate or conflicting identities are skipped/reported.
- Even for linked records, country changes, conflicting current/historical ICAOs, and coordinate
  changes over 10 km require review and are not applied automatically.
- Existing primary keys and saved per-flight airport selections are retained.
  The command never deletes or merges database rows.
- Airports absent from a later source file are retained. Previously linked airports marked `closed`
  are retained and their type is updated. The current dataset clears all codes
  from closed rows; on the first sync, unlinked closed rows without codes cannot
  be matched safely and are skipped. Any corresponding legacy database rows
  remain available for historical routes. Blank source codes do not erase old
  codes; previous codes remain aliases. Historical flights continue to resolve.
- New rows without any source airport codes are skipped/reported. Invalid coordinates/countries/overlong values are reported;
  missing CSV columns, duplicate source IDs, empty/malformed files, or a wholly
  invalid dataset abort the run before airport writes.
- Updates/additions/aliases are applied in one transaction. PostgreSQL's advisory
  lock prevents overlapping apply runs. A failed database write rolls back the
  whole airport change set.
- Reapplying identical input does not create new rows or aliases or rewrite
  unchanged rows. Manual custom rows are retained; uncertain matches are reviewed.

## FAA, IATA, ICAO, and historical codes

The source distinguishes `icao_code`, `iata_code`, `gps_code`, and `local_code`.
US and US-territory local identifiers with three or four alphanumeric characters
are stored as **FAA** aliases. Other local and GPS codes are retained separately as reference metadata. They
are not treated as FAA or IATA aliases in route validation: for example, a local
`BOG` code outside the US must not make IATA `BOG` (Bogota) ambiguous.
Never invent an ICAO code by prefixing a local code with K.

For example Texas Gulf Coast Regional Airport has ICAO `KLBX`, IATA `LJN`, and FAA
`LBX`. All resolve to the same airport. Numeric FAA identifiers such as `1G3` and
`8FL6` also resolve. These are airports, not arbitrary navigation fixes.

The shared resolver is used by live route feedback, FlightForm validation,
normal flight maps and saved warnings, CSV imports, and route-warning/map refresh.
A four-letter alphabetic input still selects ICAO (including historical ICAO
aliases). Alphanumeric FAA codes are allowed. Three-character collisions still
use the airport-country rule: one US match is preferred, otherwise ambiguity
requires confirmation. Matching is based on the airport country, never user/IP
location. Codes remain as entered in the flight record.

The legacy `MapData.iata` field may contain FAA identifiers from earlier FAA
imports; previous values are retained as aliases when the current IATA code is
updated. No bulk conversion of historical route text is performed.

## Existing maps and scheduling

The sync changes reference data only. It does not save flights, recalculate
hours/totals, or rebuild previously stored maps. If desired, preview a map/warning
refresh separately after reviewing the reference changes:

```bash
python manage.py refresh_flight_route_warnings --refresh-maps --dry-run
python manage.py refresh_flight_route_warnings --refresh-maps
```

The monthly schedule refreshes reference data only; it does not automatically
rewrite historical flight maps. The report is an audit trail, not an automatic
rollback mechanism. Existing database backup/restore procedures still apply.

## Single airport model

`MapData` is the single source for airport locations, source IDs, primary ICAO/IATA
codes, and historical/alternate identifiers. `identifiers` groups aliases by kind,
for example `{"icao": ["KLBX"], "iata": ["LJN"], "faa": ["LBX"]}`.
GPS, local, and legacy identifiers are retained without promoting them to FAA or
IATA codes. The Admin shows the grouped identifiers on the airport record and
searches them alongside primary codes and locations.

Migration `0089_consolidate_map_identifiers` copies and verifies every former
`AirportCode` entry before removing that table. It preserves all existing airport
IDs, primary fields, source IDs, flight selections, and raw historical aliases.
Saved flight map snapshots containing prefetched `AirportCode` objects have only
that obsolete prefetch removed; their original airport coordinates and IDs remain.
Failure rolls back the migration. Reversing the migration recreates the typed
identifier rows (their former internal row IDs need not be the same).

Route validation and CSV imports query indexed identifier arrays on `MapData`;
there is no second airport model or separate alias-table query. The monthly job
continues unchanged and writes reference fields and identifiers together in one
transaction. No cron replacement is required for this consolidation.


## Control-tower reference status

The same monthly `scheduled_airport_sync` now downloads and refreshes tower
reference status. Its existing cron schedule, locking, Admin job monitoring,
error alerts and per-run JSON reports remain in use. No new service or cron
entry is required. Production activates this change only after deployment and
migration; this development branch has not been deployed.

`MapData.has_control_tower` is nullable: True = Yes, False = No, NULL = Unknown.
Existing records start Unknown. Source, FAA effective date (where supplied),
source-file modification timestamp and the local check timestamp are separate
fields. All are read-only in Admin, where tower status is displayed and filterable.
This data is not used to automatically confirm certificate requirements and does
not assert tower operating hours or historical status on a flight date.

Sources:

- FAA NASR: discover the latest effective (not preview) cycle from
  https://www.faa.gov/air_traffic/flight_info/aeronav/aero_data/NASR_Subscription/,
  then read only APT_BASE.csv from the linked APT CSV ZIP. ATCT, ATCT-A/C,
  ATCT-RAPCON, ATCT-RATCF and ATCT-TRACON mean Yes; NON-ATCT means No;
  blank means Unknown. Unexpected codes or mixed/future cycles reject the input.
  FAA datasets refresh every 28 days; this app checks at its existing monthly run.
- Transport Canada: the free Canadian Airports with Air Navigation Services CSV,
  https://ftp.cartes.canada.ca/pub/tc_tc/Airports_Aeroport/canadian_airports_w_air_navigation_services/Airports_Aeroports.csv.
  Control Tower and Control Tower / Flight Service Station mean Yes; Flight
  Service Station means No. Missing airports remain Unknown. The source's
  catalogue says updates occur as needed. At implementation, HTTP Last-Modified
  was 2024-07-26; that is file metadata, not an aeronautical effective date.
  A stale-source notice is included in the report/log. Data includes historical
  entries, so currently closed or unclassified MapData airports are left Unknown until the main
  airport refresh establishes an active classification.

Matching uses the current ICAO code or typed FAA identifiers for U.S./territory
records, plus coordinates (2 km FAA; 5 km Canada because the dataset uses coarse
positions). IATA and historical aliases are not treated as FAA IDs. Multiple
source candidates or multiple MapData records claiming one source record remain
Unknown. Partial FAA coverage of Canada does not override Canada's own source.
A complete successful refresh resets unmatched status to Unknown. A download,
parse or apply failure retains the entire previous reference snapshot: OurAirports
and both tower sources are parsed before the single apply transaction.

Downloads accept only bounded HTTPS content from the specific official hosts.
ZIP data is read in memory without extracting paths. Source hashes and effective/
modified dates are recorded in the JSON report. Newer FAA status cannot be
replaced by an older FAA cycle. Reference IDs, user flights and saved airport
choices are never changed by the tower enrichment.

For a reproducible offline combined run, provide the three OurAirports files plus
`--faa-airports-file APT_BASE.csv` (or the downloaded APT CSV ZIP) and
`--canadian-airports-file Airports_Aeroports.csv`. Supplying only the original
three local files still performs an offline OurAirports-only refresh, preserving
existing tower metadata. Offline CSVs without HTTP headers have no asserted
source modification timestamp.
