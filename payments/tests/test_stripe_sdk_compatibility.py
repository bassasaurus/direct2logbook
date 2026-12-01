"""Current Stripe resources must retain the existing billing decisions."""
from datetime import timedelta
from unittest.mock import patch

import stripe
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from payments.models import BillingProvisioning
from payments.services import recover_stripe_trial_subscription
from payments.stripe_sdk import stripe_data
from payments.webhooks import stripe_id, subscription_state


class StripeResourceCompatibilityTests(SimpleTestCase):
    def test_nested_subscription_resources_become_plain_data(self):
        payload = {'id': 'sub_test', 'metadata': {'owner': '1'},
                   'items': {'data': [{'price': {'recurring': {'interval': 'month'}}}]}}
        resource = stripe.Subscription.construct_from(payload, 'sk_test_synthetic')
        self.assertEqual(stripe_data(resource), payload)
        self.assertIsInstance(stripe_data(resource)['metadata'], dict)
        self.assertIsInstance(stripe_data(resource)['items']['data'][0], dict)

    def test_expanded_customer_identity_is_preserved(self):
        customer = stripe.Customer.construct_from({'id': 'cus_test'}, 'sk_test_synthetic')
        self.assertEqual(stripe_id(customer), 'cus_test')
        self.assertEqual(stripe_id('cus_test'), 'cus_test')
        self.assertIsNone(stripe_id(None))

    def test_item_period_and_interval_are_read_from_sdk_subscription(self):
        resource = stripe.Subscription.construct_from({
            'status': 'active', 'items': {'data': [
                {'current_period_end': 1900000000, 'price': {'recurring': {'interval': 'year'}}},
            ]},
        }, 'sk_test_synthetic')
        self.assertEqual(subscription_state(resource), ('active', 1900000000, {'year'}))


class StripeTrialResourceTests(TestCase):
    def test_recovery_matches_nested_metadata_and_preserves_trial(self):
        user = get_user_model().objects.create_user('sdk-trial-recovery')
        profile = user.profile
        profile.customer_id = 'cus_recovery'
        profile.save(update_fields=['customer_id'])
        record = BillingProvisioning.objects.create(
            user=user, status=BillingProvisioning.Status.FAILED, outcome_uncertain=True)
        trial_end = int((timezone.now() + timedelta(days=7)).timestamp())
        subscriptions = stripe.ListObject.construct_from({
            'object': 'list', 'has_more': False, 'data': [{
                'object': 'subscription', 'id': 'sub_recovery', 'customer': 'cus_recovery',
                'status': 'trialing', 'trial_end': trial_end, 'metadata': {
                    'direct2logbook_user_id': str(user.pk), 'billing_provisioning_id': str(record.pk),
                },
            }],
        }, 'sk_test_synthetic')
        with patch('payments.services.stripe.Subscription.list', return_value=subscriptions):
            recovered = recover_stripe_trial_subscription(user)
        self.assertEqual(recovered.subscription_id, 'sub_recovery')
        self.assertTrue(recovered.trial)
        record.refresh_from_db()
        self.assertFalse(record.outcome_uncertain)
