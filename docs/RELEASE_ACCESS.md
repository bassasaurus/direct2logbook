# Release notices and early access

## Mobile update notices

Admin → API → Mobile Releases controls the current downloadable version/build for each distribution channel. Only superusers can change these records. Enter the exact native build number, version, and official store/TestFlight link. Enable **Available** only after processing/review finishes and the release is accessible to everyone in that channel. Do not enable notices for staged rollouts or a TestFlight build still awaiting external beta review.

The app checks on launch/foreground, at most once every six hours after success (15 minutes after a failed check). A notice is dismissible per channel/version/build. It opens the official download page and never installs, restarts, or changes drafts/sync automatically. No active release record means no notice. Older servers returning 404 are handled quietly.

iOS identifies TestFlight versus App Store from its native signing/store environment. Simulator, development, enterprise/ad-hoc, and unknown environments are suppressed. Android store builds set `EXPO_PUBLIC_UPDATE_CHANNEL=google_play`; the EAS production profile supplies this by default. Internal/ADB APKs leave the channel unset because their signing certificate may be incompatible with Play. These notifications require a native app release containing the new code; existing installed builds cannot gain them from Django alone.

## Alpha/Beta/Public access

Admin → Accounts → **Release Phase and Beta Access** controls the shared product phase. The initial phase is **Beta** for web, iOS, and Android. New real signups (including supported social signups) are enrolled once in Alpha or Beta according to the current phase. Existing accounts and paid subscriptions are unchanged. Beta/alpha still require verified email; they do not create a Stripe trial or change permanent free-access flags.

Selecting Public records the first launch time and starts a 30-day grace period for enrolled accounts. That original time cannot be extended by saving again or by reverting to Beta through Admin. Public signups follow the existing 30-day trial workflow.

Public launch queues emails to verified alpha/beta users explaining the deadline, explicit subscription choice, and continued read/export access. Delivery uses the existing Celery worker, retries failures, and records successful sends. The **Retry Public Launch Notices** Admin action retries unsent notices. Inspect errors before retrying after an uncertain mail-provider response; delivery acknowledgments and database writes cannot be one atomic transaction.

When grace ends, enrolled users without another valid access grant retain read/export access but cannot add or change logbook/training records. Access is checked against the deadline on each request; no expiry cron is needed. Explicit checkout can create a Stripe customer and hosted subscription checkout for these users. There is no automatic charge or conversion to a paid subscription.
