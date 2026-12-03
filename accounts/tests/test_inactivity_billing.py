from types import SimpleNamespace
from unittest.mock import patch

import stripe
from django.test import SimpleTestCase, override_settings

from accounts.inactivity_billing import stripe_has_open_subscription


@override_settings(STRIPE_SECRET_KEY='sk_test_cleanup')
class InactivityBillingTests(SimpleTestCase):
    def test_each_nonterminal_status_protects_the_account(self):
        for status in ('active', 'trialing', 'past_due', 'unpaid', 'incomplete', 'paused', 'unknown', None):
            with self.subTest(status=status), patch('accounts.inactivity_billing.stripe.Subscription.retrieve', return_value={'status':status}), patch('accounts.inactivity_billing.stripe.Subscription.list') as listing:
                self.assertTrue(stripe_has_open_subscription({'cus'}, {'sub'}))
                listing.assert_not_called()

    def test_terminal_primary_subscription_still_checks_other_customer_subscriptions(self):
        with patch('accounts.inactivity_billing.stripe.Subscription.retrieve', return_value={'status':'canceled'}), patch('accounts.inactivity_billing.stripe.Subscription.list', return_value=SimpleNamespace(auto_paging_iter=lambda: iter([{'status':'active'}]))) as listing:
            self.assertTrue(stripe_has_open_subscription({'cus'}, {'sub'}))
            listing.assert_called_once_with(customer='cus', status='all', limit=100, api_key='sk_test_cleanup')

    def test_confirmed_missing_or_terminal_resources_allow_cleanup(self):
        missing=stripe.InvalidRequestError('Missing', 'id', code='resource_missing')
        with patch('accounts.inactivity_billing.stripe.Subscription.retrieve', side_effect=missing), patch('accounts.inactivity_billing.stripe.Subscription.list', return_value=SimpleNamespace(auto_paging_iter=lambda: iter([]))):
            self.assertFalse(stripe_has_open_subscription({'cus'}, {'old_sub'}))
        with patch('accounts.inactivity_billing.stripe.Subscription.retrieve', return_value={'status':'incomplete_expired'}), patch('accounts.inactivity_billing.stripe.Subscription.list', side_effect=missing):
            self.assertFalse(stripe_has_open_subscription({'deleted_cus'}, {'sub'}))

    def test_other_provider_errors_are_not_treated_as_no_subscription(self):
        error=stripe.InvalidRequestError('Invalid request', 'id', code='parameter_invalid')
        with patch('accounts.inactivity_billing.stripe.Subscription.retrieve', side_effect=error):
            with self.assertRaises(stripe.InvalidRequestError):
                stripe_has_open_subscription(set(), {'sub'})

    def test_missing_pagination_cursor_is_not_treated_as_missing_customer(self):
        def pages():
            yield {'status':'canceled'}
            raise stripe.InvalidRequestError('Missing cursor', 'starting_after', code='resource_missing')
        with patch('accounts.inactivity_billing.stripe.Subscription.list', return_value=SimpleNamespace(auto_paging_iter=pages)):
            with self.assertRaises(stripe.InvalidRequestError):
                stripe_has_open_subscription({'cus'}, set())
