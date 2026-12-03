from datetime import timedelta

from dateutil.relativedelta import relativedelta
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from accounts.inactivity import deletion_deadline, eligible, recipient_digest
from accounts.models import AccountActivity
from accounts.automatic_deletion import deletion_blocker
from accounts.inactivity_mail import send_notice


class Command(BaseCommand):
    help = 'Warn empty unpaid accounts after six inactive months; allow 30 days to return. Preview unless --apply.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--limit', type=int, default=100)

    def handle(self, *args, **options):
        if options['limit'] < 1:
            raise CommandError('Use a positive limit.')
        now = timezone.now()
        states = AccountActivity.objects.filter(
            Q(last_seen_at__lte=now - relativedelta(months=6)) | Q(notice_sent_at__isnull=False)
        ).order_by('last_seen_at', 'pk')
        notices = reminders = finals = deleted = canceled = failed = actionable = held = paused = untracked = 0
        for user_id in states.values_list('user_id', flat=True).iterator(chunk_size=100):
            if actionable >= options['limit']:
                break
            try:
                with transaction.atomic():
                    user = get_user_model().objects.select_for_update().filter(pk=user_id).first()
                    if user is None:
                        continue
                    state = AccountActivity.objects.select_for_update().get(user=user)
                    if not eligible(user, state, now):
                        if state.notice_sent_at:
                            canceled += 1
                            if options['apply']:
                                state.notice_sent_at = state.delete_after = None
                                state.notice_email_digest = ''
                                state.reminder_sent_at = state.final_notice_sent_at = None
                                state.save(update_fields=['notice_sent_at', 'delete_after', 'notice_email_digest', 'reminder_sent_at', 'final_notice_sent_at'])
                        continue
                    digest = recipient_digest(user.email)
                    if not state.notice_sent_at or state.notice_email_digest != digest:
                        actionable += 1
                        notices += 1
                        if options['apply']:
                            deadline = deletion_deadline(now, state.timezone_name)
                            send_notice(user, state, 'initial', deadline)
                            state.reminder_sent_at = state.final_notice_sent_at = None
                            state.notice_sent_at = now
                            state.delete_after = deadline
                            state.notice_email_digest = digest
                            state.save(update_fields=['notice_sent_at', 'delete_after', 'notice_email_digest', 'reminder_sent_at', 'final_notice_sent_at'])
                    elif state.delete_after:
                        deadline = max(state.delete_after, state.notice_sent_at + timedelta(days=30))
                        if not state.final_notice_sent_at and now >= deadline - timedelta(days=1):
                            actionable += 1
                            finals += 1
                            # A missed run/mail failure must never turn a final
                            # notice into an immediate deletion. Give a full day.
                            if deadline < now + timedelta(days=1):
                                deadline = deletion_deadline(now, state.timezone_name, days=1)
                            if options['apply']:
                                send_notice(user, state, 'final', deadline)
                                state.final_notice_sent_at = now
                                state.delete_after = deadline
                                state.save(update_fields=['final_notice_sent_at', 'delete_after'])
                        elif not state.reminder_sent_at and not state.final_notice_sent_at and now >= deadline - timedelta(days=7):
                            actionable += 1
                            reminders += 1
                            if options['apply']:
                                send_notice(user, state, 'reminder', deadline)
                                state.reminder_sent_at = now
                                state.save(update_fields=['reminder_sent_at'])
                        elif state.final_notice_sent_at and now >= max(deadline, state.final_notice_sent_at + timedelta(days=1)):
                            blocker = deletion_blocker(user.pk, using=user._state.db or 'default')
                            if blocker:
                                held += blocker == 'held'
                                paused += blocker == 'paused'
                                untracked += blocker == 'untracked'
                                continue
                            actionable += 1
                            if options['apply']:
                                user.delete()  # existing transactional deletion hooks
                            deleted += 1
            except ProtectedError:
                continue
            except Exception:
                # An unreadable encrypted profile or failed delivery must never
                # cause deletion. The monitored command reports a failure without
                # logging addresses, private data, or mail-provider credentials.
                failed += 1
        mode = 'Applied' if options['apply'] else 'Preview only'
        self.stdout.write(f'{mode}: notices={notices}, reminders={reminders}, finals={finals}, deletions={deleted}, canceled={canceled}, failures={failed}, held={held}, paused={paused}, untracked={untracked}.')
        if failed:
            raise CommandError(f'{failed} account cleanup operation(s) failed safely; accounts preserved.')
