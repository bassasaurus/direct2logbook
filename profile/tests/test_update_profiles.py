from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from payments.models import BillingProvisioning
from payments.services import BillingProvisioningError
from profile.models import Profile
from profile.update_profiles import update_profiles


@override_settings(STRIPE_SECRET_KEY='sk_test_profile_utility', STRIPE_TRIAL_PLAN='plan_profile_utility')
class UpdateProfilesTests(TestCase):
    def setUp(self):
        customer = patch('payments.services.stripe.Customer.create')
        subscription = patch('payments.services.stripe.Subscription.create')
        self.customer = customer.start()
        self.subscription = subscription.start()
        self.addCleanup(customer.stop)
        self.addCleanup(subscription.stop)
        self.customer.return_value = SimpleNamespace(id='cus_utility')
        self.trial_end = int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp())
        self.subscription.return_value = SimpleNamespace(id='sub_utility', trial_end=self.trial_end)

    def user(self, name, verified=True, **profile_values):
        user = get_user_model().objects.create_user(name, email=name+'@example.com')
        EmailAddress.objects.create(user=user, email=user.email, verified=verified, primary=True)
        profile = user.profile
        for field, value in profile_values.items():
            setattr(profile, field, value)
        profile.save()
        return user

    def test_eligible_account_uses_configured_plan_and_idempotent_service(self):
        user = self.user('eligible')
        self.assertEqual(update_profiles(), 1)
        self.assertEqual(update_profiles(), 0)
        self.customer.assert_called_once()
        self.subscription.assert_called_once()
        self.assertEqual(self.customer.call_args.kwargs['email'], user.email)
        self.assertEqual(self.customer.call_args.kwargs['idempotency_key'], f'd2l-customer-{user.pk}')
        args = self.subscription.call_args.kwargs
        self.assertEqual(args['customer'], 'cus_utility')
        self.assertEqual(args['items'], [{'plan': 'plan_profile_utility'}])
        self.assertEqual(args['idempotency_key'], f'd2l-trial-{user.pk}')
        self.assertAlmostEqual(args['trial_end'], self.trial_end, delta=5)
        user.profile.refresh_from_db()
        self.assertEqual(user.profile.customer_id, 'cus_utility')
        self.assertEqual(user.profile.subscription_id, 'sub_utility')
        self.assertEqual(user.profile.end_date, datetime.fromtimestamp(self.trial_end, timezone.utc).date())
        self.assertTrue(user.profile.trial)
        self.assertFalse(user.profile.free_access)
        self.assertEqual(user.billing_provisioning.status, BillingProvisioning.Status.COMPLETED)

    def test_each_account_uses_its_own_customer(self):
        first = self.user('first_customer')
        second = self.user('second_customer')
        self.customer.side_effect = [SimpleNamespace(id='cus_first'), SimpleNamespace(id='cus_second')]
        self.subscription.side_effect = [
            SimpleNamespace(id='sub_first', trial_end=self.trial_end),
            SimpleNamespace(id='sub_second', trial_end=self.trial_end),
        ]
        self.assertEqual(update_profiles(), 2)
        self.assertEqual([call.kwargs['customer'] for call in self.subscription.call_args_list],
                         ['cus_first', 'cus_second'])
        first.profile.refresh_from_db()
        second.profile.refresh_from_db()
        self.assertEqual((first.profile.customer_id, first.profile.subscription_id), ('cus_first', 'sub_first'))
        self.assertEqual((second.profile.customer_id, second.profile.subscription_id), ('cus_second', 'sub_second'))

    def test_free_existing_partial_unverified_and_inactive_accounts_are_unchanged(self):
        users = [self.user('free', free_access=True),
                 self.user('paid', customer_id='cus_existing', subscription_id='sub_existing', active=True),
                 self.user('partial_customer', customer_id='cus_partial'),
                 self.user('partial_subscription', subscription_id='sub_partial'),
                 self.user('unverified', verified=False), self.user('inactive')]
        get_user_model().objects.filter(pk=users[-1].pk).update(is_active=False)
        before = {user.pk: Profile.objects.values().get(user=user) for user in users}
        self.assertEqual(update_profiles(), 0)
        self.customer.assert_not_called()
        self.subscription.assert_not_called()
        after = {user.pk: Profile.objects.values().get(user=user) for user in users}
        self.assertEqual(after, before)
        self.assertFalse(BillingProvisioning.objects.exists())

    def test_an_unrelated_verified_email_does_not_authorize_billing_the_account_email(self):
        user = self.user('not_verified', verified=False)
        EmailAddress.objects.create(user=user, email='other@example.com', verified=True)
        self.assertEqual(update_profiles(), 0)
        self.customer.assert_not_called()
        self.subscription.assert_not_called()

    def test_multiple_matching_verified_addresses_only_provision_once(self):
        user = self.user('case_match')
        EmailAddress.objects.create(user=user, email=user.email.upper(), verified=True)
        self.assertEqual(update_profiles(), 1)
        self.customer.assert_called_once()
        self.subscription.assert_called_once()

    def test_uncertain_attempt_is_not_retried(self):
        user = self.user('uncertain')
        BillingProvisioning.objects.create(user=user, outcome_uncertain=True)
        with self.assertRaises(BillingProvisioningError):
            update_profiles()
        self.customer.assert_not_called()
        self.subscription.assert_not_called()

    def test_subscription_failure_preserves_customer_and_stops_the_batch(self):
        first = self.user('first')
        second = self.user('second')
        self.subscription.side_effect = RuntimeError('Synthetic Stripe failure')
        with self.assertRaises(BillingProvisioningError):
            update_profiles()
        first.profile.refresh_from_db()
        second.profile.refresh_from_db()
        self.assertEqual(first.profile.customer_id, 'cus_utility')
        self.assertEqual(first.profile.subscription_id, '')
        self.assertTrue(first.billing_provisioning.outcome_uncertain)
        self.assertEqual(second.profile.customer_id, '')
        self.assertFalse(BillingProvisioning.objects.filter(user=second).exists())
        self.customer.assert_called_once()
        self.subscription.assert_called_once()

    def test_alpha_beta_enrollments_are_not_counted_or_provisioned_by_batch(self):
        from accounts.models import EarlyAccessEnrollment
        for phase in ('alpha', 'beta'):
            user = self.user('early-'+phase)
            EarlyAccessEnrollment.objects.create(user=user, phase=phase)
        self.assertEqual(update_profiles(), 0)
        self.customer.assert_not_called()
        self.subscription.assert_not_called()
