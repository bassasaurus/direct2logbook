# Release notices and early access

## Mobile update notices

Admin → API → Mobile Releases controls the current downloadable version/build for each distribution channel. Only superusers can change these records. Enter the exact native build number, version, and official store/TestFlight link. Enable **Available** only after processing/review finishes and the release is accessible to everyone in that channel. Do not enable notices for staged rollouts or a TestFlight build still awaiting external beta review.

The app checks on launch/foreground, at most once every six hours after success (15 minutes after a failed check). A notice is dismissible per channel/version/build. It opens the official download page and never installs, restarts, or changes drafts/sync automatically. No active release record means no notice. Older servers returning 404 are handled quietly.

iOS identifies TestFlight versus App Store from its native signing/store environment. Simulator, development, enterprise/ad-hoc, and unknown environments are suppressed. Android store builds set `EXPO_PUBLIC_UPDATE_CHANNEL=google_play`; the EAS production profile supplies this by default. Internal/ADB APKs leave the channel unset because their signing certificate may be incompatible with Play. These notifications require a native app release containing the new code; existing installed builds cannot gain them from Django alone.

## Android beta download emails

### Android update push notifications

New Google Play builds register update-notification support with their installed version/build. After a beta publication is confirmed, opted-in Android devices receive **Direct2Logbook Update Available** with a Google Play download link. Tapping opens that link; the app never installs an update, restarts, or changes local drafts or pending edits automatically. Android's **App Updates** notification channel can be managed independently in system notification settings.

Only active testers with a matching verified account email and an active device session qualify. Old clients without update-push support, iOS, development/ADB builds, current/newer installed builds, revoked sessions, and superseded releases are excluded. There is one push per device/build even when the same build is published on both beta tracks. Pushes contain only public release information.

The existing Expo service, Celery worker, and scheduled training-push recovery handle delivery; no additional service or cron is needed. Admin → API → **Android Update Push Deliveries** shows pending, accepted, confirmed, failed, and uncertain delivery states. An unknown send result is not automatically resent, preventing duplicate alerts. Expo receipt confirmation does not prove a person saw the notification. `APP_UPDATE_PUSH_ENABLED` controls delivery and defaults to the existing push-service setting. Emails and the in-app banner remain independent fallbacks.

Builds 63/64 cannot gain notification-tap handling from a server deployment. Install a build containing the new handler before expecting system update pushes for subsequent releases.

Superusers manage **Android Beta Testers**, **Android Beta Publications**, and **Android Beta Deliveries** in Admin → API. Tester membership is explicit and separate for Internal Testing and Closed Beta; adding a website user or beta-access enrollment does not subscribe them. Keep these lists aligned with the corresponding Play Console tester lists. Disable a tester to stop queued and future notifications.

After Play Console shows a release **Available to testers**, the final publication step is to confirm its publication in Admin using **Confirm Published in Google Play and Email Testers**, or run:

```sh
python manage.py publish_android_beta --track internal --app-version 0.32.0 --build 63 --download-url https://play.google.com/apps/internaltest/4701642067587273040 --confirmed-published
```

For Closed Beta, use `--track closed` and `https://play.google.com/apps/testing/com.direct2lobook.mobile` only after review/rollout completes. This command is the release workflow's confirmation hook; Django does not independently poll Google Play. Running it after a build/upload or while a release is in review would send a premature notice.

Confirmed beta publications also appear in the existing in-app Update Available banner, only for active testers whose verified account email matches that track’s tester list. Unpublished builds and non-testers are excluded. No global Google Play release notice needs to be enabled for an internal beta.

Confirmation queues individual HTML/plain-text download emails through the existing Celery worker. Each track/build/tester gets one durable delivery record. Repeated confirmation and task delivery do not resend successful emails. Admin can retry Pending/Failed records after a queue or confirmed non-submission failure. Sending/Delivery Uncertain records are never automatically resent: inspect provider logs first, because provider acceptance and the database receipt cannot be committed atomically. No new service or scheduler is required.

## Alpha/Beta/Public access

Admin → Accounts → **Release Phase and Beta Access** controls the shared product phase. The initial phase is **Beta** for web, iOS, and Android. New real signups (including supported social signups) are enrolled once in Alpha or Beta according to the current phase. Existing accounts and paid subscriptions are unchanged. Beta/alpha still require verified email; they do not create a Stripe trial or change permanent free-access flags.

Selecting Public records the first launch time and starts a 30-day grace period for enrolled accounts. That original time cannot be extended by saving again or by reverting to Beta through Admin. Public signups follow the existing 30-day trial workflow.

Public launch queues emails to verified alpha/beta users explaining the deadline, explicit subscription choice, and continued read/export access. Delivery uses the existing Celery worker, retries failures, and records successful sends. The **Retry Public Launch Notices** Admin action retries unsent notices. Inspect errors before retrying after an uncertain mail-provider response; delivery acknowledgments and database writes cannot be one atomic transaction.

When grace ends, enrolled users without another valid access grant retain read/export access but cannot add or change logbook/training records. Access is checked against the deadline on each request; no expiry cron is needed. Explicit checkout can create a Stripe customer and hosted subscription checkout for these users. There is no automatic charge or conversion to a paid subscription.
