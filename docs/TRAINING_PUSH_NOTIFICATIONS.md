# Training push notifications

Push is an additional channel. Existing invitation emails, signed copies, and
student training notices continue independently, including when push is denied,
unavailable, disabled, or fails. No new worker or scheduler is needed.

## Recipients

| Student | Instructor | Request/prepared | Signed |
| --- | --- | --- | --- |
| Account | Account | Student request → instructor; instructor initiation → student | Student |
| Account | No account | Instructor uses email link | Student push + existing email |
| No account | Account | Student receives prepared email | Student receives signed email/copy |
| No account | No account | Cannot initiate in D2LB | Not applicable |

Only linked account participants can receive push. Counterparty links are made
through verified email ownership by the existing participant workflow. Signing
permissions remain in Django. A notification never authorizes a signature.

## Delivery and privacy

- `MobilePushDevice` stores an encrypted Expo token tied to a revocable device
  session, plus a unique digest to move the endpoint when a phone changes accounts.
- Registration accepts only the current authenticated device session, not a
  submitted user/session ID. Logout removes its endpoint. Revocation, expiry,
  disabled accounts and changed passwords are checked before delivery.
- `TrainingPushEvent` is deduplicated per recipient, source and event. Its UUID
  and a fixed event type are the only navigation data sent to Expo. Alert copy
  contains no names, aircraft, certificate details, signatures, or signing links.
- Delivery rows are committed with the invitation/signature; enqueueing happens
  after commit. The existing `retry_pending_endorsements` recovery path (called by
  the background-jobs cron) recovers broker outages and due retries.
- Tickets are recorded as Accepted, not delivered. Receipts are checked after
  15 minutes without re-sending an accepted message. Confirmed means Expo's
  downstream provider accepted it, not that the user read it. Invalid device
  tokens are removed. Send retries are capped at five; work older than a day is
  skipped. Provider exception text and tokens are not logged.
- Push providers can deliver alerts more than once or not at all. Django's
  existing idempotent signing flow and email fallback remain the source of truth.
- Tapping calls the authenticated, recipient-scoped `/api/mobile/push-events/UUID/`
  endpoint. Django rechecks record access and chooses the screen. Expired/revoked
  requests cannot be signed. Already-consumed requests open the record list.

## Activation (not performed as part of implementation)

1. Apply API migration `0005_mobilepushdevice_trainingpushevent_and_more`.
2. Configure the Expo project's Apple APNs key and Android FCM v1 service-account
   credentials. Enable Expo enhanced push security; store its access token in the
   server's `EXPO_PUSH_ACCESS_TOKEN` environment variable. Never commit keys.
3. Supply Android `google-services.json` through the `GOOGLE_SERVICES_JSON` file
   environment variable for local/EAS builds. The mobile config maps that path
   to `android.googleServicesFile`.
4. Build new native iOS and Android binaries with `expo-notifications`. Existing
   binaries without the module keep working and display that a build is required.
5. Enable notifications from mobile Settings → Allow Notifications (above
   Training Notifications). The app
   asks for OS permission only when Enable is tapped. Manage/disable permission
   through OS Settings. Denial removes the server endpoint on foreground/reconnect.
6. Set `TRAINING_PUSH_ENABLED=True` on the server and restart the existing worker
   with the new code. It defaults False so implementation/testing cannot contact
   real devices unintentionally.
7. Verify real-device foreground, background and cold-start alerts for both
   platforms and every participant combination before release. Verify revoked
   sessions, disabled permissions, offline retries, receipts and email fallback.

iOS simulators use the APNs sandbox explicitly because they have no embedded
provisioning profile for Expo's environment detection. Physical iOS builds retain
Expo's native provisioning-profile detection, including production TestFlight.

Official provider references:
- https://docs.expo.dev/push-notifications/push-notifications-setup/
- https://docs.expo.dev/push-notifications/sending-notifications/
