"""Opt-in Stripe sandbox drill. No application records or live payments are changed."""
import time
import uuid

from payments.stripe_sdk import stripe_data


class RehearsalError(RuntimeError):
    pass


def rehearse_billing(sdk, key, prices, *, trial_price=None, sleep=time.sleep, now=time.time, report=lambda message: None):
    if not isinstance(key, str) or not key.startswith('sk_test_') or key == 'sk_test_ci_only':
        raise RehearsalError('A real Stripe test secret key is required; live keys are refused.')
    expected = {'monthly': (300, 'month'), 'yearly': (3300, 'year')}
    if set(prices) != set(expected):
        raise RehearsalError('Both test plan prices are required.')
    # Validate all configured prices before creating anything.
    for plan, price_id in prices.items():
        price = stripe_data(sdk.Price.retrieve(price_id, api_key=key))
        amount, interval = expected[plan]
        if (price.get('livemode') is not False or price.get('currency') != 'usd'
                or price.get('unit_amount') != amount
                or (price.get('recurring') or {}).get('interval') != interval
                or not price.get('active')):
            raise RehearsalError(f'{plan.title()} test price does not match the advertised offer.')
    if trial_price and stripe_data(sdk.Price.retrieve(trial_price, api_key=key)).get('livemode') is not False:
        raise RehearsalError('The trial plan must be a Stripe test price.')
    run = uuid.uuid4().hex
    results = []

    def wait_ready(clock_id):
        for _ in range(60):
            clock = stripe_data(sdk.test_helpers.TestClock.retrieve(clock_id, api_key=key))
            if clock.get('status') == 'ready':
                return
            if clock.get('status') != 'advancing':
                raise RehearsalError('Stripe test clock could not advance.')
            sleep(2)
        raise RehearsalError('Stripe test clock timed out.')

    def advance(clock_id, target):
        sdk.test_helpers.TestClock.advance(clock_id, frozen_time=target, api_key=key)
        wait_ready(clock_id)

    def subscription(subscription_id):
        return stripe_data(sdk.Subscription.retrieve(subscription_id, api_key=key))

    def period_end(sub):
        value = sub.get('current_period_end')
        if value is None:
            value = min(item['current_period_end'] for item in sub['items']['data'])
        return value

    for plan, price_id in prices.items():
        clock_id = None
        try:
            clock = stripe_data(sdk.test_helpers.TestClock.create(
                frozen_time=int(now()), name=f'D2L launch rehearsal {plan} {run}', api_key=key))
            if clock.get('livemode') is not False:
                raise RehearsalError('Expected a test clock.')
            clock_id = clock['id']
            customer = sdk.Customer.create(test_clock=clock_id, payment_method='pm_card_visa',
                invoice_settings={'default_payment_method': 'pm_card_visa'},
                metadata={'d2l_billing_rehearsal': run}, api_key=key)
            customer_id = stripe_data(customer)['id']
            sub = stripe_data(sdk.Subscription.create(customer=customer_id,
                items=[{'price': price_id}], metadata={'d2l_billing_rehearsal': run}, api_key=key))
            if sub.get('status') != 'active':
                raise RehearsalError('Initial test subscription is not active.')
            first_end = period_end(sub)
            advance(clock_id, first_end + 3600)
            renewed = subscription(sub['id'])
            if renewed.get('status') != 'active' or period_end(renewed) <= first_end:
                raise RehearsalError('Renewal did not extend the test subscription.')
            invoice = stripe_data(sdk.Invoice.retrieve(renewed['latest_invoice'], api_key=key))
            if invoice.get('status') != 'paid' or invoice.get('amount_paid') != expected[plan][0]:
                raise RehearsalError('Renewal test invoice was not paid for the expected amount.')
            scheduled = stripe_data(sdk.Subscription.modify(sub['id'], cancel_at_period_end=True, api_key=key))
            if scheduled.get('status') != 'active' or not scheduled.get('cancel_at_period_end'):
                raise RehearsalError('Cancellation did not retain access through the billing period.')
            advance(clock_id, period_end(scheduled) + 3600)
            if subscription(sub['id']).get('status') != 'canceled':
                raise RehearsalError('Subscription did not cancel at the period end.')
            results.append({'plan': plan, 'purchase': 'passed', 'renewal': 'passed',
                            'scheduled_cancellation': 'passed', 'end_of_period': 'passed'})
            report(f'{plan.title()}: purchase, renewal, and cancellation passed in Stripe test mode.')
        finally:
            if clock_id:
                # Deleting this run's clock also removes its synthetic customer/subscription.
                sdk.test_helpers.TestClock.delete(clock_id, api_key=key)
    trial_result = 'not run'
    if trial_price:
        clock_id = None
        try:
            start = int(now())
            clock = stripe_data(sdk.test_helpers.TestClock.create(
                frozen_time=start, name=f'D2L card-free trial {run}', api_key=key))
            clock_id = clock['id']
            customer = stripe_data(sdk.Customer.create(test_clock=clock_id, email='billing-rehearsal@example.invalid',
                metadata={'d2l_billing_rehearsal': run}, api_key=key))
            sub = stripe_data(sdk.Subscription.create(customer=customer['id'],
                collection_method='send_invoice', days_until_due=14, cancel_at_period_end=True,
                items=[{'price': trial_price}], trial_end=start + 30 * 86400, api_key=key))
            if sub.get('status') != 'trialing' or sub.get('trial_end') != start + 30 * 86400:
                raise RehearsalError('The card-free trial is not thirty days.')
            advance(clock_id, start + 29 * 86400)
            if subscription(sub['id']).get('status') != 'trialing':
                raise RehearsalError('The trial ended before thirty days.')
            advance(clock_id, start + 30 * 86400 + 3600)
            if subscription(sub['id']).get('status') != 'canceled':
                raise RehearsalError('The card-free trial did not end without a subscription renewal.')
            invoices = sdk.Invoice.list(customer=customer['id'], api_key=key)
            if any(stripe_data(invoice).get('amount_paid', 0) > 0 for invoice in invoices.auto_paging_iter()):
                raise RehearsalError('The card-free trial unexpectedly collected a payment.')
            trial_result = 'passed: thirty days, no payment method, no automatic renewal or payment'
            report('Thirty-day card-free trial and expiry passed in Stripe test mode.')
        finally:
            if clock_id:
                sdk.test_helpers.TestClock.delete(clock_id, api_key=key)
    return {'card_free_trial': trial_result, 'test_mode': True, 'application_database_changed': False, 'plans': results,
            'scope': 'Stripe lifecycle only; combine with signed-webhook and mobile-profile tests.'}
