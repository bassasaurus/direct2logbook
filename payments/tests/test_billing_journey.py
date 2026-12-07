"""Follow signed billing events through to the mobile-facing account snapshot."""
import copy
import hashlib
import hmac
import json
import time
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from payments.models import StripeWebhookEvent


@override_settings(SECURE_SSL_REDIRECT=False, ENDPOINT_SECRET_KEY='whsec_journey')
class BillingJourneyTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('billing-journey', email='journey@example.com')
        self.profile = self.user.profile
        self.profile.customer_id = 'cus_journey'
        self.profile.subscription_id = 'sub_journey'
        self.profile.end_date = timezone.now().date() + timedelta(days=30)
        self.profile.save()
        self.client.force_login(self.user)
        self.mobile = APIClient()
        self.mobile.force_authenticate(self.user)
        self.end = int(time.time()) + 30 * 86400
        self.state = {'id': 'sub_journey', 'customer': 'cus_journey', 'status': 'trialing',
            'trial_end': self.end, 'current_period_end': self.end, 'cancel_at_period_end': False,
            'items': {'data': [{'price': {'recurring': {'interval': 'month'}}}]}}
        self.retrieve = patch('payments.webhooks.stripe.Subscription.retrieve', side_effect=lambda *a, **k: copy.deepcopy(self.state))
        self.retrieve.start()
        self.addCleanup(self.retrieve.stop)

    def event(self, name, event_type='customer.subscription.updated'):
        event = {'id': f'evt_journey_{name}', 'type': event_type,
                 'data': {'object': copy.deepcopy(self.state)}}
        body = json.dumps(event).encode()
        stamp = str(int(time.time()))
        digest = hmac.new(b'whsec_journey', stamp.encode() + b'.' + body, hashlib.sha256).hexdigest()
        response = self.client.post(reverse('stripe_webhook'), body, content_type='application/json',
            HTTP_STRIPE_SIGNATURE=f't={stamp},v1={digest}')
        self.assertEqual(response.status_code, 200)
        response = self.mobile.get(reverse('mobile_profile'))
        self.assertEqual(response.status_code, 200)
        return response.json()['subscription']

    def test_trial_purchase_renewal_cancellation_and_mobile_state_for_both_plans(self):
        for interval, plan in [('month', 'Monthly'), ('year', 'Yearly')]:
            with self.subTest(plan=plan):
                self.state.update(status='trialing', cancel_at_period_end=False, current_period_end=self.end)
                self.state['items']['data'][0]['price']['recurring']['interval'] = interval
                trial = self.event(interval + '_trial')
                self.assertEqual(trial['status'], 'Free trial')
                self.assertIsNone(trial['plan'])
                self.state['status'] = 'active'
                paid = self.event(interval + '_purchase')
                self.assertEqual((paid['status'], paid['plan']), ('Active', plan))
                self.state['current_period_end'] += (31 if interval == 'month' else 366) * 86400
                renewed = self.event(interval + '_renewal')
                self.assertGreater(renewed['end_date'], paid['end_date'])
                self.state['cancel_at_period_end'] = True
                scheduled = self.event(interval + '_scheduled')
                self.assertEqual(scheduled['status'], 'Cancellation scheduled')
                self.assertEqual(scheduled['end_date'], renewed['end_date'])
                self.profile.refresh_from_db()
                self.assertTrue(self.profile.active)
                self.state['status'] = 'canceled'
                self.assertEqual(self.event(interval + '_ended', 'customer.subscription.deleted')['status'], 'Canceled')
                self.profile.refresh_from_db()
                self.assertFalse(self.profile.active)
                before = StripeWebhookEvent.objects.count()
                self.event(interval + '_ended', 'customer.subscription.deleted')
                self.assertEqual(StripeWebhookEvent.objects.count(), before)

    def test_failed_payment_cannot_look_active_and_recovery_updates_mobile(self):
        self.state['status'] = 'past_due'
        self.assertEqual(self.event('failed')['status'], 'Expired')
        self.profile.refresh_from_db()
        self.assertFalse(self.profile.active)
        self.assertTrue(self.profile.expired)
        self.state['status'] = 'active'
        self.assertEqual(self.event('recovered')['status'], 'Active')
