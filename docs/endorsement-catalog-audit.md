# FAA Endorsement Catalog Audit

Reviewed November 28, 2026 against [FAA AC 61-65K, November 14, 2025, Appendix A](https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_61-65K.pdf).

91 currently included FAA forms; the 73 remaining forms A.19–A.94 completed in this audit. LES tested separately. Previously excluded A.22/A.40/A.41/A.95/A.96 remain excluded.

Form/snapshot correctness and sample correspondence are verified. Actual instruction, applicant eligibility, instructor privileges, and FAA designation are certified by the person signing, not independently determined by the app.

Only BFR had a local signed record and invitation. They were retained; the existing invitation still validates. No saved records were rewritten.

## Verification

- Searched Google by each remaining endorsement ID and compared the corresponding official sample. Google challenged the repeated A.23 query; its sample was checked directly in the AC and through a separate search.
- Checked all 91 formal forms in the browser: specific fields present, certificate requirements, grade visibility, and signer headings.
- Added one actual web/mobile preview → invitation → instructor review → signature → encrypted save → PDF → duplicate-retry test for every catalog entry (91 FAA forms plus Lesson Details). Test email and signature data are synthetic and queues are mocked.
- Added validation regressions for special credentials, derived test wording, conditional dates, optional limitations, grades, and ground-only retest training.

## Results

- Full Django suite: 1,570 tests, 4 skipped, no failures.
- Latest save/regression checks: 99 passed (including all 92 catalog save paths).
- Mobile unit tests: 390 passed; browser-script tests: 74 passed; mobile lint passed.
- Browser inventory: 91 formal forms, no missing schema fields or mismatched certificate/grade/signer display.
- System and migration checks passed. The title-only migration updates A.45/A.51 choices without rewriting endorsement data.
- Synthetic PDF samples for instructor, inspector, towing, and historical verification were rendered and visually inspected.

Latest A.78 follow-up: 213 Django tests, 390 mobile tests and mobile lint passed. The tailored form was verified in the browser with one category/class selection and no obsolete rating/test fields.

## Changes

- Both clients now use server-provided field labels, grade choices, signer labels, conditional fields, and derived values. All date/expiration calculations remain on Django.
- Made pilot certificate grade visible where the sample uses it; kept it optional to preserve existing signed/pending records.
- Added explicit inspector/DPE/evaluator authority fields and omitted irrelevant instructor-recency dates from their rendered copies.
- Corrected A.46 paragraph-dependent knowledge-test naming and towing wording; tightened additional sport category/class choices.
- Preserved agreed Training versus flight-linked Lesson Details entry points and previously reviewed form behavior.

## Per-Form Review

| FAA ID | Form | Specific Fields | Notes |
|---|---|---|---|
| A.1 | Prerequisites for practical test | Test / Rating Name | Sample variables accounted for; common date and signer fields included. |
| A.2 | Review of deficiencies identified on airman Knowledge Test | Test / Rating Name | Sample variables accounted for; common date and signer fields included. |
| A.3 | Pre-solo aeronautical knowledge | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.4 | Pre-solo flight training | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.5 | Pre-solo flight training at night | Airport name; Authorization Duration (Days); Weather Limitations (or No Additional Restrictions) | Sample variables accounted for; common date and signer fields included. |
| A.6 | Solo flight (first 90-calendar-day period) | Authorization Duration (Days); Weather Limitations (or No Additional Restrictions) | Sample variables accounted for; common date and signer fields included. |
| A.7 | Solo flight (each additional 90-calendar-day period) | Authorization Duration (Days); Weather Limitations (or No Additional Restrictions) | Sample variables accounted for; common date and signer fields included. |
| A.8 | Solo takeoffs and landings at another airport within 25 nautical miles (NM) | Airport name; Conditions and Limitations (Including Weather); Authorization Duration (Days, Optional) | Sample variables accounted for; common date and signer fields included. |
| A.9 | Solo cross-country flight | Aircraft Category | Sample variables accounted for; common date and signer fields included. |
| A.10 | Solo cross-country flight | Departure Airport; Destination Airport; Route; Landing Airports; Planned Flight Date; Conditions and Limitations (Including Weather) | Sample variables accounted for; common date and signer fields included. |
| A.11 | Repeated solo cross-country flights not more than 50 NM from the point of departure | Airport names; Conditions and Limitations (Including Weather); Authorization Duration (Days, Optional) | Sample variables accounted for; common date and signer fields included. |
| A.12 | Solo flight in Class B airspace | Class B Airspace Area; Conditions and Limitations (Including Weather); Authorization Duration (Days) | Sample variables accounted for; common date and signer fields included. |
| A.13 | Solo flight to, from, or at an airport located in Class B airspace | Airport; Conditions and Limitations (Including Weather); Authorization Duration (Days) | Sample variables accounted for; common date and signer fields included. |
| A.14 | Endorsement of U.S. citizenship recommended by the Transportation Security Administration (TSA) | Document Description; Document Number (Optional — If Applicable) | Sample variables accounted for; common date and signer fields included. |
| A.15 | Solo flight in Class B, C, and D airspace | Qualifying Training Date; Specific Airspace Area; Airport; Conditions and Limitations (Including Weather); Authorization Duration (Days) | Sample variables accounted for; common date and signer fields included. |
| A.16 | Solo flight to, from, or at an airport located in Class B, C, or D airspace or at an airport having an operational control tower | Qualifying Training Date; Airport; Airport Airspace; Conditions and Limitations (Including Weather); Authorization Duration (Days) (conditional) | Sample variables accounted for; common date and signer fields included. |
| A.17 | Aeronautical Knowledge Test | Test / Rating Name (derived/hidden) | Sample variables accounted for; common date and signer fields included. |
| A.18 | Taking flight proficiency check for different category or class of aircraft | Category / Class | Sample variables accounted for; common date and signer fields included. |
| A.19 | Passing flight proficiency check for different category or class of aircraft | Category / Class | Additional sport category/class choices exclude airplane and helicopter. Checking instructor must differ from training instructor. |
| A.20 | Taking sport pilot practical test | Test / Rating Name (derived/hidden) | Sample variables accounted for; common date and signer fields included. |
| A.21 | Passing a sport pilot practical test | Category and class of; Examiner / Evaluator Authorization | Examiner-issued completion. Authority details are collected; an email link does not establish FAA examiner authorization. |
| A.23 | Class B, C, or D airspace; at an airport located in Class B, C, or D airspace; or to, from, through, or at an airport having an operational control tower | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.24 | Aircraft that has a maximum speed in level flight with maximum continuous power (VH) less than or equal to 87 Knots Calibrated Airspeed (KCAS) | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.25 | Aircraft that has a VH greater than 87 KCAS | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.26 | Flight training at night | Category and class | Sample variables accounted for; common date and signer fields included. |
| A.27 | To act as pilot in command (PIC) in an aircraft with retractable landing gear | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.28 | To act as PIC in an airplane with a manual controllable pitch propeller | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.29 | Aeronautical Knowledge Test | Test / Rating Name (derived/hidden) | Sample variables accounted for; common date and signer fields included. |
| A.30 | Flight proficiency/practical test | Test / Rating Name (derived/hidden) | Sample variables accounted for; common date and signer fields included. |
| A.31 | Recreational pilot to operate within 50 NM of the airport where training was received | Name of airport | Sample variables accounted for; common date and signer fields included. |
| A.32 | Recreational pilot to act as PIC on a flight that exceeds 50 NM of the departure airport | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.33 | Recreational pilot with less than 400 flight hours and no logged PIC time within the preceding 180 calendar days | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.34 | Recreational pilot to conduct solo flights for the purpose of obtaining an additional certificate or rating while under the supervision of an authorized flight instructor | Planned Flight Date; Conditions and Limitations (Including Weather); Authorization Duration (Days, Optional) | Sample variables accounted for; common date and signer fields included. |
| A.35 | Class B, C, or D airspace; at an airport located in Class B, C, or D airspace; or to, from, through, or at an airport having an operational control tower | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.36 | Aeronautical Knowledge Test | Test / Rating Name (derived/hidden) | Sample variables accounted for; common date and signer fields included. |
| A.37 | Flight proficiency/practical test | Test / Rating Name (derived/hidden) | Sample variables accounted for; common date and signer fields included. |
| A.38 | Aeronautical Knowledge Test | Test / Rating Name (derived/hidden) | Sample variables accounted for; common date and signer fields included. |
| A.39 | Flight proficiency/practical test | Test / Rating Name (derived/hidden) | Sample variables accounted for; common date and signer fields included. |
| A.42 | Aeronautical Knowledge Test | Airplane, helicopter, or powered-lift | Sample variables accounted for; common date and signer fields included. |
| A.43 | Flight proficiency/practical test | Airplane, helicopter, or powered-lift | Sample variables accounted for; common date and signer fields included. |
| A.44 | Prerequisites for instrument practical tests | Airplane, helicopter, or powered-lift | Sample variables accounted for; common date and signer fields included. |
| A.45 | Flight Instructor - Fundamentals of Instructing (FOI) Knowledge Test | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.46 | Flight instructor aeronautical Knowledge Test | Applicable Paragraph — (2) or (3); Test / Rating Name (derived/hidden) | The selected §61.185(a)(2)/(3) paragraph derives Flight Instructor/Instrument Instructor test wording on the server. |
| A.47 | Flight instructor ground and flight proficiency/practical test | Aircraft category and class | Sample variables accounted for; common date and signer fields included. |
| A.48 | Flight instructor certificate with instrument–(category/class) rating/practical test | Airplane, helicopter, or powered-lift | Sample variables accounted for; common date and signer fields included. |
| A.49 | Spin training | An airplane, a glider | Sample variables accounted for; common date and signer fields included. |
| A.50 | Helicopter Touchdown Autorotation | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.51 | Sport Pilot Flight Instructor - Fundamentals of Instructing (FOI) Knowledge Test | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.52 | Sport pilot flight instructor aeronautical Knowledge Test | Test / Rating Name (derived/hidden) | Sample variables accounted for; common date and signer fields included. |
| A.53 | Flight instructor with a sport pilot rating flight proficiency check for additional category/class | Category / Class | Additional sport instructor proficiency-check choices exclude airplane/helicopter. |
| A.54 | Flight instructor with a sport pilot rating proficiency check completion endorsement for additional category or class privilege | Category / Class | Additional sport instructor proficiency-check completion choices exclude airplane/helicopter; different checking instructor. |
| A.55 | Flight instructor with a sport pilot rating practical test endorsement | Aircraft category and class | Sample variables accounted for; common date and signer fields included. |
| A.56 | Flight instructor with a sport pilot rating practical test completion endorsement | Aircraft category and class; Examiner / Evaluator Authorization | Authorized-evaluator completion. Authority details are collected; review who should initiate this specialist workflow. |
| A.57 | Flight instructor with a sport pilot rating to train sport pilots on flight by reference to instruments | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.58 | Spin training | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.59 | Ground instructor who does not meet the recent experience requirements | Basic, advanced, instrument | Sample variables accounted for; common date and signer fields included. |
| A.60 | R-22/R-44 ground training | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.61 | R-22 solo endorsement | Authorization Duration (Days); Weather Limitations (or No Additional Restrictions) | SFAR 73 solo endorsement duration uses endorsement date, up to 90 days. |
| A.62 | R-22 PIC endorsement | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.63 | R-22 flight instructor endorsement | Position / FAA Authorization; DPE Designation Expiration (conditional) | FAA inspector or authorized DPE only. Separate inspector/DPE credential paths added; authorization itself is an attestation, not an FAA registry verification. |
| A.64 | Flight review in an R-22 helicopter | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.65 | R-44 solo endorsement | Authorization Duration (Days); Weather Limitations (or No Additional Restrictions) | SFAR 73 solo endorsement duration uses endorsement date, up to 90 days. |
| A.66 | R-44 PIC endorsement | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.67 | R-44 flight instructor endorsement | Position / FAA Authorization; DPE Designation Expiration (conditional) | FAA inspector or authorized DPE only. Separate inspector/DPE credential paths added; authorization itself is an attestation, not an FAA registry verification. |
| A.68 | Flight review in an R-44 helicopter | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.69 | Completion of a flight review | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.70 | Completion of any phase of an FAA-sponsored Pilot Proficiency Program (WINGS) | Basic/Advanced/Master, as appropriate; Phase Number | Sample variables accounted for; common date and signer fields included. |
| A.71 | Completion of an instrument proficiency check (IPC) | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.72 | To act as PIC in a complex airplane | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.73 | To act as PIC in a high-performance airplane | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.74 | To act as PIC in a pressurized aircraft capable of high-altitude operations | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.75 | To act as PIC in a tailwheel airplane | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.76 | To act as PIC of an aircraft in solo operations when the pilot does not hold an appropriate category/class rating | Specific category and class; Conditions and Limitations (Optional, Including Weather); Authorization Duration (Days, Optional) | Single optional conditions/weather field; no blank limitations clause and no automatic mandatory expiry. |
| A.77 | Retesting after failure of a knowledge or practical test | Flight and/or ground, as appropriate; Test / Rating Name; Retest Type | Appropriately authorized ground instructors may certify ground-only remedial training; flight training still requires a flight instructor. |
| A.78 | Additional aircraft category or class rating (other than ATP) | Category / Class Rating Sought | Tailored by user approval to §61.63(b)/(c): knowledge competence, flight proficiency and practical-test readiness; no type-rating claim. |
| A.79 | Type rating only, already holds the appropriate category or class rating (other than ATP) | Type Rating | Sample variables accounted for; common date and signer fields included. |
| A.80 | Type rating concurrently with an additional category or class rating (other than ATP) | Name of specific category/class/type; Test / Rating Name; Name of specific aircraft category/class/type | Sample variables accounted for; common date and signer fields included. |
| A.81 | Type rating only, already holds the appropriate category or class rating (at the ATP level) | Type Rating | Sample variables accounted for; common date and signer fields included. |
| A.82 | Type rating concurrently with an additional category or class rating (at the ATP level) | Category / Class and Type Rating | Sample variables accounted for; common date and signer fields included. |
| A.83 | Launch procedures for operating a glider | Ground-tow, aerotow, self-launch | Sample variables accounted for; common date and signer fields included. |
| A.84 | Glider and unpowered ultralight vehicle towing experience | Towing Experience | Each towing alternative forms a complete grammatical clause, including simulated towing. |
| A.85 | Glider and unpowered ultralight vehicle towing ground and flight | Towing Training; Towed Aircraft (derived/hidden) | One towing choice derives the corresponding plural wording, preventing contradictory clauses. |
| A.86 | Review of a home-study curriculum | Test / Rating Name | Sample variables accounted for; common date and signer fields included. |
| A.87 | Aeronautical experience credit—ultralight vehicles | Number of hours; Certificate/rating/privilege; FAA-Recognized Ultralight Organization | Hidden from new choices; historical records and corrections retained. |
| A.88 | Endorsement required for ground training to act as PIC of an aircraft using night vision goggles (NVG) | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.89 | Endorsement required for flight training and statement of proficiency to act as PIC of an aircraft using NVG | Common pilot/date/instructor fields only | Sample variables accounted for; common date and signer fields included. |
| A.90 | Endorsement required to provide training for NVGOs | FAA-Authorized Position | FAA inspector/FAA-authorized person only. Position field added; review authorization scope before publication. |
| A.91 | Endorsement for EFVS ground training | Aircraft Category | Sample variables accounted for; common date and signer fields included. |
| A.92 | Endorsement for EFVS flight training | Aircraft Category; 14 CFR § 91.176(a), (b), or both 14 CFR § 91.176(a) and (b) | Sample variables accounted for; common date and signer fields included. |
| A.93 | Endorsement for EFVS ground and flight training | Aircraft Category; 14 CFR § 91.176(a), (b), or both 14 CFR § 91.176(a) and (b) | Sample variables accounted for; common date and signer fields included. |
| A.94 | Endorsement for EFVS supplementary training | Aircraft Category; 14 CFR § 91.176(a), (b), or both 14 CFR § 91.176(a) and (b) | Sample variables accounted for; common date and signer fields included. |

## Availability Decisions


The five previously excluded examples remain excluded. No new simplified-flight-controls or institutional ATP workflow was added.

The structured [audit matrix](endorsement-catalog-audit.json) includes each sample’s bracketed variables, schema fields, conditional rules, and test name.

A.87: Hidden from new web/mobile choices by user decision; historical records, existing invitations, PDFs, and corrections remain supported.

A.21, A.56, A.63, A.67, and A.90: Hidden from new web/mobile choices by user decision. Definitions, historical records, pending signing invitations, PDFs, and corrections remain supported.
