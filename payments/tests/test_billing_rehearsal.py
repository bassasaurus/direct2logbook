from unittest.mock import Mock
from django.test import SimpleTestCase
from payments.billing_rehearsal import RehearsalError, rehearse_billing


class BillingRehearsalTests(SimpleTestCase):
    def sdk(self):
        sdk = Mock()
        sdk.Price.retrieve.side_effect = lambda price, **kw: {'livemode': False, 'currency': 'usd',
            'unit_amount': 300 if price == 'monthly' else 3300, 'active': True,
            'recurring': {'interval': 'month' if price == 'monthly' else 'year'}}
        sdk.test_helpers.TestClock.create.side_effect = [{'id': 'clock_month', 'livemode': False}, {'id': 'clock_year', 'livemode': False}]
        sdk.test_helpers.TestClock.retrieve.return_value = {'status': 'ready'}
        sdk.Customer.create.return_value = {'id': 'cus_test'}
        sdk.Subscription.create.return_value = {'id': 'sub_test', 'status': 'active', 'current_period_end': 200}
        sdk.Subscription.retrieve.side_effect = [
            {'status': 'active', 'current_period_end': 400, 'latest_invoice': 'invoice_month'}, {'status': 'canceled'},
            {'status': 'active', 'current_period_end': 400, 'latest_invoice': 'invoice_year'}, {'status': 'canceled'}]
        sdk.Invoice.retrieve.side_effect = [{'status': 'paid', 'amount_paid': 300}, {'status': 'paid', 'amount_paid': 3300}]
        sdk.Subscription.modify.return_value = {'status': 'active', 'cancel_at_period_end': True, 'current_period_end': 400}
        return sdk

    def test_refuses_live_or_synthetic_ci_key_before_network_calls(self):
        for key in ['sk_live_secret', '', None, 'sk_test_ci_only']:
            sdk = self.sdk()
            with self.assertRaises(RehearsalError):
                rehearse_billing(sdk, key, {'monthly': 'monthly', 'yearly': 'yearly'})
            sdk.Price.retrieve.assert_not_called()

    def test_all_prices_are_checked_before_creating_customers(self):
        sdk = self.sdk()
        sdk.Price.retrieve.side_effect = None
        sdk.Price.retrieve.return_value = {'livemode': True}
        with self.assertRaises(RehearsalError):
            rehearse_billing(sdk, 'sk_test_example', {'monthly': 'monthly', 'yearly': 'yearly'})
        sdk.Customer.create.assert_not_called()
        sdk.test_helpers.TestClock.create.assert_not_called()

    def test_real_lifecycle_is_checked_and_only_created_clocks_are_removed(self):
        sdk = self.sdk()
        result = rehearse_billing(sdk, 'sk_test_example', {'monthly': 'monthly', 'yearly': 'yearly'})
        self.assertEqual(len(result['plans']), 2)
        self.assertFalse(result['application_database_changed'])
        self.assertEqual([call.args[0] for call in sdk.test_helpers.TestClock.delete.call_args_list], ['clock_month', 'clock_year'])
        for call in sdk.Customer.create.call_args_list:
            self.assertNotIn('email', call.kwargs)

    def test_failure_and_timeout_still_clean_up_this_run(self):
        for timeout in (False, True):
            sdk = self.sdk()
            if timeout:
                sdk.test_helpers.TestClock.retrieve.return_value = {'status': 'advancing'}
            else:
                sdk.Subscription.create.side_effect = RuntimeError('provider failed')
            with self.assertRaises((RehearsalError, RuntimeError)):
                rehearse_billing(sdk, 'sk_test_example', {'monthly': 'monthly', 'yearly': 'yearly'}, sleep=lambda _: None)
            sdk.test_helpers.TestClock.delete.assert_called_once_with('clock_month', api_key='sk_test_example')

    def test_card_free_trial_ends_after_thirty_days_without_payment(self):
        sdk = self.sdk()
        prices = sdk.Price.retrieve.side_effect
        sdk.Price.retrieve.side_effect = lambda price, **kw: {'livemode': False} if price == 'trial' else prices(price, **kw)
        sdk.test_helpers.TestClock.create.side_effect = [
            {'id': value, 'livemode': False} for value in ['clock_month', 'clock_year', 'clock_trial']]
        sdk.Subscription.create.side_effect = [
            {'id': 'sub_test', 'status': 'active', 'current_period_end': 200},
            {'id': 'sub_test', 'status': 'active', 'current_period_end': 200},
            {'id': 'sub_trial', 'status': 'trialing', 'trial_end': 100 + 30 * 86400}]
        sdk.Subscription.retrieve.side_effect = [
            {'status': 'active', 'current_period_end': 400, 'latest_invoice': 'invoice_month'}, {'status': 'canceled'},
            {'status': 'active', 'current_period_end': 400, 'latest_invoice': 'invoice_year'}, {'status': 'canceled'},
            {'status': 'trialing'}, {'status': 'canceled'}]
        sdk.Invoice.list.return_value.auto_paging_iter.return_value = iter([{'amount_paid': 0}])
        result = rehearse_billing(sdk, 'sk_test_example', {'monthly': 'monthly', 'yearly': 'yearly'}, trial_price='trial', now=lambda: 100)
        self.assertTrue(result['card_free_trial'].startswith('passed'))
        self.assertNotIn('payment_method', sdk.Customer.create.call_args_list[-1].kwargs)
        self.assertEqual(sdk.Customer.create.call_args_list[-1].kwargs['email'], 'billing-rehearsal@example.invalid')
        self.assertEqual(sdk.test_helpers.TestClock.delete.call_count, 3)
