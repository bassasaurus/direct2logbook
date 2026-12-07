# Launch readiness checks — December 7, 2026

## Billing

Run the focused application checks with the existing isolated CI configuration:

```sh
python manage.py test payments.tests.test_billing_journey payments.tests.test_billing_rehearsal payments.tests.test_checkout payments.tests.test_cancellation_security payments.tests.test_webhooks payments.tests.test_services api.tests.test_mobile_profile
```

The journey sends signed events through the webhook endpoint and reads the authenticated mobile profile response. It covers trial, monthly/yearly purchase and renewal, cancellation with continued access, cancellation completion, duplicate events, failed payment, and recovery. Existing checkout tests cover authenticated intent/CSRF, price selection, idempotency, and uncertain-provider retries.

A failed/past-due subscription must never appear Active in the mobile account snapshot. Django determines that state; mobile displays it.

### Real Stripe sandbox drill

With local restore settings and existing **test** credentials, run:

```sh
python manage.py rehearse_billing --run
```

The command refuses live keys and validates that the configured test prices match $3/month and $33/year before creating anything. It uses temporary Stripe test clocks to check purchase, a paid renewal, cancellation at period end, and the thirty-day card-free trial ending without automatic renewal or a payment. It removes only its own clocks and synthetic billing records in `finally` blocks. The invoice-style trial uses a non-deliverable `example.invalid` email, never a real recipient. No local account/logbook rows or live subscriptions are changed. The command is an operator check, not a scheduled job or a public endpoint.

This exercises real Stripe APIs. It does **not** prove Stripe's hosted browser checkout, a deployed webhook endpoint, or an actual live charge; those require a separate controlled browser/deployment check. Do not label a provider API drill as a completed live-money checkout.

Reference: https://docs.stripe.com/billing/testing

## Terms and privacy

- Web `/terms/`: plain-language draft covering accounts, record ownership, signatures, billing/cancellation, exports/deletion, service availability, and contact details.
- Web footer and signup: paired Terms | Privacy links.
- Mobile drawer footer, sign-in, and Getting Started: paired Terms | Privacy links. The legal links are not in Settings.
- Mobile `/terms/mobile/`: the same text with a compact layout, no duplicate navbar, and server-rendered Light/Dark appearance; no JavaScript needed.
- Apple Standard EULA remains referenced for the iOS app; these service terms do not purport to replace it.
- Review the draft before release. No acceptance history or retroactive acceptance is invented for existing accounts. This branch does not add a forced acceptance prompt.

Reference: https://www.apple.com/legal/internet-services/itunes/dev/stdeula/

## Onboarding and support

`/getting-started/` explains verification, defaults, import review, drafts versus completed flights, sync/conflict handling, training/signatures, totals, exports, billing, and support. It is linked from the public FAQ and footer. Mobile has a native Getting Started screen available offline in Settings, plus a sign-in link to the full guide. Reading the guide never marks an account configured or a training item complete.

Support still prepares an email for the user to review. No automatic support email or private-record attachment is sent.

## Release state

Changes are on separate web/mobile launch-readiness branches. Deploy the new public Terms endpoints before releasing a mobile build that links to them. Release deployment is explicitly authorized separately from implementation.

## Verified results

- Real Stripe sandbox: monthly/yearly purchase, paid renewal, cancellation scheduling, period-end cancellation, and thirty-day card-free trial expiry passed. Synthetic records cleaned up; no application database writes or live billing changes.
- Focused Django run: 146 tests passed, including public pages, billing, mobile account snapshots, and defaults.
- Web form-state JavaScript: 9 tests passed, including Saved → Save → Saved transitions.
- Mobile focused run: 44 tests passed, including document navigation, offline guide rendering, Light/Dark document URLs, and gray Saved buttons across iOS/Android and all accent palettes.
- Changed mobile files: ESLint passed.
- iOS simulator: guide navigation, loaded Terms content, and paired legal links verified (subsequently moved to the drawer footer). Saved button visually confirmed gray.
- Web browser: Terms modal verified with Terms of Service header; narrow Dark and wide Light document layouts inspected; X and Facebook icon columns and margins match.

Remaining release review: approve the Terms wording, then merge/deploy web before publishing mobile builds. A controlled hosted-checkout/deployed-webhook browser check remains distinct from the successful API and automated test drills above.


## Reviewed policy wording

The operator is identified as Direct2Logbook, without the owner's personal name. Record-use permission is limited to providing the service; signing requires authorization and performance or verification of the required facts. Material-terms notices are described as advance email notices with an effective date; sending such a notice remains an operator responsibility, not a new automatic mail job.

Refund requests are reviewed case by case without a fixed request window or guaranteed refund. Cancellation does not automatically refund past payments. Statutory refund rights are preserved. A single shared fragment supplies the wording in web Terms, mobile Terms, and the FAQ. No refund-processing automation was added.

The Android copy references Google Play's consumer Terms of Service, without describing them as Apple's equivalent standalone EULA or asking users to accept the developer distribution agreement. Website subscription and refund requests remain with Direct2Logbook.
