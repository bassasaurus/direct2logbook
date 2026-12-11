# Training relationship regression checks

## Automated contract

`endorsement.test_relationship_grid` creates a separate synthetic scenario for
each of the following relationships and record types. Non-users have no account.

| Student | Instructor | Initiator | Record types |
| --- | --- | --- | --- |
| Account | No account | Student | Endorsement, flight lesson, ground lesson |
| No account | Account | Instructor | Endorsement, flight lesson, ground lesson |
| Account | Account | Student | Endorsement, flight lesson, ground lesson |
| Account | Account | Instructor | Endorsement, flight lesson, ground lesson |

Each scenario checks invitation retries, account linkage, unauthorized signing,
web signing with mobile receipt recovery (or anonymous private-link signing),
repeat signature submission, unchanged signed ciphertext/hash, participant lists,
PDF access, copy recipients, and student notification outbox events. BFR represents
formal endorsements here; catalog and expiry tests cover individual FAA forms.

The related suites cover credentials, verification, correction/replacement,
locking, actual PostgreSQL signing/mutation races, transport retries, revision
updates, and email/push routing. Mobile transport tests cover encrypted account
isolation, lost-response recovery, and updates to all six received/issued lists.
These are service/API/component tests, not a claim of physical-device delivery.

Run with the existing isolated CI settings and a disposable PostgreSQL database:

```sh
python manage.py test \
  endorsement.test_relationship_grid endorsement.test_shared_training \
  endorsement.test_request_issue_workflow endorsement.test_training_release_checks \
  endorsement.test_lesson_custody endorsement.test_unsigned_edits \
  endorsement.test_replacement_workflow endorsement.test_signing_races \
  api.tests.test_training_updates api.tests.test_training_push \
  api.tests.test_mobile_endorsement_retries api.tests.test_mobile_instructor_signing \
  --settings=logbook.settings_ci --noinput
```

Set `DATABASE_URL` to the isolated test service, never production. Django creates
its test database; CI email is captured locally and push providers are mocked.
The normal master suite discovers the new module. Focused PR selection explicitly
includes it for signing, invitation, and endorsement-form changes. Mobile's normal
`npm test` discovers `trainingRelationshipTransport.test.mjs`.

## Human release checklist

Use synthetic test records and consenting test recipients. Do not use real signed
records for destructive/correction checks. These checks remain unperformed for
this test-only change.

- [ ] Walk all four relationships in the table. Check each applicable training
  type, correct student/instructor names, recipient emails, entry point, and list.
- [ ] On web, iOS, and Android, inspect light/dark mode, larger accessibility text,
  keyboard overlap, scrolling, and landscape signature capture.
- [ ] With two real test accounts on separate devices, verify a request appears
  without refreshing, the correct instructor can sign, and both lists update.
- [ ] Confirm real instructor email and opted-in training push delivery. Tap each
  from background and a closed app; check the correct record and account opens.
  With push disabled, verify email remains usable.
- [ ] Sign as a non-user through the private email link. Check required PDF copies
  arrive and can be opened without an account. Check no duplicate copies arrive.
- [ ] Disconnect after entering lesson details and after drawing a signature.
  Restart, reconnect, and verify the saved work survives and produces one signed
  record. Do not treat a queued offline signature as server-confirmed.
- [ ] Double-tap submit/sign and interrupt the response. Confirm recovery shows
  the existing request or receipt. Sign on another device and check stale screens.
- [ ] Confirm a signed flight lesson locks its flight, Delete remains available,
  and correction/replacement history and unsigned editing feel understandable.
- [ ] Review and print representative PDFs: exact wording, credentials, dates,
  signatures, long text/page breaks, and expired/invalid/solo-rescinded states.
- [ ] Check denial states using a different account, disabled instructor features,
  and an expired/replaced invitation. The app should explain the next action
  without exposing another account's private record.

Record device/OS, app build, server commit, scenario, and result for a release.
Real email and push delivery checks need authorized recipients and live provider
credentials; automated provider mocks cannot establish inbox/device delivery.
