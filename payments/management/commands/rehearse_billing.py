import json
import stripe
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from payments.billing_rehearsal import RehearsalError, rehearse_billing


class Command(BaseCommand):
    help = 'Opt-in Stripe TEST-mode purchase, renewal, and cancellation drill; removes only its synthetic test-clock records.'
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--run', action='store_true', help='Create and clean up synthetic Stripe test subscriptions.')

    def handle(self, *args, **options):
        if not options['run']:
            raise CommandError('Use --run with Stripe test credentials. No live payments or application records are changed.')
        try:
            result = rehearse_billing(stripe, settings.STRIPE_SECRET_KEY,
                {'monthly': settings.PLAN_MONTHLY, 'yearly': settings.PLAN_YEARLY}, trial_price=settings.STRIPE_TRIAL_PLAN, report=self.stderr.write)
        except RehearsalError as exc:
            raise CommandError(str(exc)) from None
        except stripe.StripeError as exc:
            # Provider exceptions can contain private billing values; do not print them.
            raise CommandError(f'Stripe rejected the test rehearsal ({type(exc).__name__}; code={getattr(exc, "code", None)}; parameter={getattr(exc, "param", None)}). Check test credentials and configured test prices.') from None
        self.stdout.write(json.dumps(result, indent=2))
