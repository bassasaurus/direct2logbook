# Inactive Empty Account Cleanup

Only enabled, unpaid accounts without saved logbook/training records are eligible.
Send an email after one **calendar year** without authenticated web or mobile use.
A valid current email is required for delivery; verification status alone does
not block the one-year notice. The separate never-verified signup cleanup keeps
its existing seven-day, never-logged-in rules.
Set the deadline to the first calendar midnight at least 30 full days after the
email provider accepts the notice. Use the last timezone supplied by the user
through authenticated web/mobile use, falling back to UTC when unknown. Emails
identify midnight at the start of the stated date and name the timezone. The
nightly cleanup removes eligible accounts on its first run after that deadline.
Signing in or using an authenticated session cancels the notice. Support
impersonation does not count as the student's activity.

Existing users are seeded from their latest available signup/login, device-use,
or legacy-token creation timestamp. Existing empty, unpaid accounts already past
one year receive notices on the first scheduled run after deployment; they
still get a new full 30-day grace period. Historical persistent web-session
activity is not available, so returning with any real authenticated request
cancels their notice. New signups start immediately.
Activity writes are coalesced to five-minute intervals. Web sessions, legacy
mobile tokens, and device-specific mobile tokens all update the clock. A current
login/session timestamp also protects an account during the final eligibility
check.

## Protection

Preserve staff, superusers, disabled accounts, nonstandard permissions/groups,
active subscriptions/access, free access, reusable signatures, flights,
imported balances, nonzero
summaries, endorsements, lessons, invitations, progress confirmations, import
history, PDFs, and sync receipts. Unknown related models protect by default.
Profile preferences, medical/certificate prefills, zero summaries, and reviewed
identity/session metadata do not alone constitute a saved logbook. Historical
Stripe customer/subscription IDs, canceled or expired subscriptions/trials, and
completed/failed billing setup do not block notices. Current paid periods, active
access, and billing that is processing or has an uncertain outcome are protected. Inability to decrypt a profile preserves
the account and reports a job failure.

User identity defaults such as their name/email are retained until account
removal; those fields are not evidence of logbook use. Profile information is included in the account-information download; it is not
itself a saved flight record.

Cleanup locks each user and rechecks eligibility. It uses the existing deletion
hooks. It does not delete individual endorsements or lessons. The older
unverified-signup cleanup also explicitly protects all endorsement-app records.
A changed current email gets a new notice and a fresh 30-day period; mail failure
never starts a deletion deadline. Email acceptance is not a delivery/open receipt.

## Operations

`python manage.py cleanup_inactive_accounts` previews notices/deletions without
sending mail or changing accounts. Add `--apply` to act. Default limit is 100
notices/deletions per run. It reports counts without private account information.
Admin > Accounts > Account Activity exposes activity, notice timestamps, and the
deletion deadline read-only to superusers. Only Hold Deletion and its optional
reason can be edited. The user Admin record also shows the read-only deletion status:
Notified 30, Reminder 7, or Final <date>. These reflect successfully sent notices.
Ordinary users have no access to these Admin views.

Reminders send seven days before the deadline, then a final notice one day
before. Missed/failed final notices postpone deletion until at least a full day
after successful sending. Notice processing is idempotent on routine retries.
The final notice links to an authenticated, uncached JSON download of the empty
account's identity, profile, historical billing identifiers/status, linked identity/session metadata,
activity, and zero totals. It excludes credentials and internal administrative audit records. If
records have since been added, the account is protected and the download points
the user to existing logbook/training exports rather than claiming to export them.
There is no manually editable deletion deadline in Admin.

The reviewed monitored crontab catalog installs this job at **03:55 UTC daily**
on deployment via the existing installer. Its failures/recovery use existing
app-managed job monitoring and alerts; no new worker, Beat, or service is added.
Do not run `--apply` against a restored or production database for testing.


## Superuser Deletion Controls

- **Per account:** Admin > Accounts > Account Activity > select the account >
  Hold Deletion. An optional reason explains the hold. The User admin's Account
  Deletion Status links directly to these controls and indicates when held.
- **Global:** Admin > Accounts > Automatic Account Deletion Controls > Pause
  Automatic Deletions. There is exactly one controls row. The migration creates
  it with deletion unpaused, preserving the existing policy.

Both controls protect the account from **both** automatic cleanup commands:
never-verified signup cleanup and one-year inactive-account cleanup. They do
not change manual account deletion or processing of external-resource cleanup
for accounts already deleted. Notices/reminders/final notices continue normally.

Holds survive web/mobile sign-ins even when the pending notice is canceled.
Activity, notice timestamps, and deadlines cannot be forged through the hold form.
Django's Admin change log records the operator and changed control fields. Staff
without superuser status cannot view or change these controls, even with explicit
model permissions. Individual activity/policy deletion through Admin is blocked.

Deletion checks run under a transaction immediately before removal, using the
same user/activity lock order as Admin holds. The global controls are reread and
locked for each removal, so changing the pause also affects the remainder of an
ongoing batch. Missing controls or activity rows prevent automatic deletion.
Controls cannot undo an account deletion that has already committed.

Pausing/holding does not reset existing notice deadlines. Releasing a control
allows a subsequent cleanup run to delete accounts whose full notice periods
have already elapsed, provided eligibility is still satisfied. No cron or worker
service changes are needed. Neither control is exposed to mobile or ordinary
user settings/API forms.


## Legacy Accounts and Provider Verification

Unused aircraft and registration definitions alone do not block the one-year
notice. Actual flights, imported balances, signed/pending training records,
nonzero summaries, previously used logbook sequences, and reusable signatures
remain protected. Definitions and zero summary records are included in the
account-information download.

For old billing records, read Stripe subscription and customer subscription
status without updating Profile or Stripe. Only confirmed canceled,
incomplete-expired, or missing resources permit cleanup. Active, trialing,
past-due, unpaid, paused, incomplete, and unrecognized statuses protect the
account. A provider/network error preserves the account and fails the monitored
job. Recorded future paid periods remain protected without a provider lookup.
Old Profile Active flags can therefore be superseded by confirmed ended/missing
Stripe subscriptions. An active flag without provider identifiers remains a
manual-review case. Recheck billing before every notice/removal, including after
the 30-day grace period.

A legacy account missing Profile can still log in: the User-save receiver repairs
the missing default row without provisioning Stripe. A returning account cancels
its notice. The download also handles a missing Profile safely. Account export
includes existing profile settings and billing history, excluding credentials and
internal operational details.
