# Aircraft registry lookup

One scheduled refresh combines two FAA references into the registration lookup used
by the CSV wizard:

- Current and deregistered aircraft: FAA `ReleasableAircraft.zip` and its model
  reference table. OpenAirDocs' CC0 mirror is the routine source; the official FAA
  download is the fallback. Older mirror data never replaces a newer local snapshot.
- Type designators: the complete Appendix A of the FAA's current JO 7360.1 order.
  The downloader discovers the PDF from the FAA's current-order page, rather than
  pinning a particular edition URL. This catalog is checked every six calendar
  months, or on the first run. No ICAO API account or trial calls are used.

The full designator catalog is registered in Admin under **Registry Lookup →
Aircraft Type Designators**. **Aircraft Registry Entries** contains the combined
registration/model/designator results. Both are read-only public reference data;
they do not create or modify users' Aircraft or TailNumber records.

## Refresh

```sh
python manage.py refresh_aircraft_registry
```

The production deployment installs `deploy/registry-sync.cron`. Its UTC half-hour
invocation uses a timezone-aware guard to start at 01:30 America/Chicago, retrying
failures through 05:30 and avoiding duplicate runs across DST. No production cron
is installed by running the command locally. Routine registry checks run daily;
the same command checks the FAA type-designator source only when its six-month
interval is due. A missing/corrupt check-state file falls back to the catalog's
download date. Failed checks do not postpone the next attempt.

For an offline/local verification with downloaded official files:

```sh
python manage.py refresh_aircraft_registry --file /path/ReleasableAircraft.zip \
    --types-file /path/FAA_Order_JO_7360.1K_Aircraft_Type_Designators.pdf
```

Downloads use isolated `curl_cffi` Chrome-compatible sessions for FAA resources.
Cookies are not persisted or sent to Sentry. A failed primary registration source is logged locally.
Only failure of both OpenAirDocs and the FAA triggers a registration-source
warning in Sentry. The 14-day freshness limit applies to both sources.
Separate job errors, including type-designator failures, remain reportable. Monitoring failures do not interrupt the data-protection safeguards.

SHA-256 hashes avoid re-parsing an unchanged designator PDF and avoid replacing
an unchanged registry. PDF parsing runs in the refresh command only, never during
a user's upload; the development PDF skill and AI are not runtime dependencies.
Page/code coverage checks, count checks, edition checks and table-layout checks
reject incomplete or changed layouts. Catalog and registration changes commit in
one transaction, retaining the previous combined snapshot if either source fails.

## Matching

The downloaded FAA catalog is the sole source of designator codes. Manufacturer
and model names are matched conservatively; `type_designators.py` contains naming
normalization and reviewed model-name aliases, not a separate list of codes.
Unknown and ambiguous pairs remain blank. FAA registry naming and type-designator
families do not correspond one-to-one, so the full catalog does not guarantee a
match for every registration. Historical registrations may refer to different
aircraft; the wizard requires the user to confirm each selected result.

The wizard supports up to 100 distinct registrations in one suggestion request.
Larger files can supply an Aircraft Type column instead. This does not change the
normal CSV flight-row limits.
