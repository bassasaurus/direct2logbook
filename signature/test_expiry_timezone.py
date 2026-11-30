from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from django.test import SimpleTestCase, Client
from .expiry import expiration_instant, is_expired
from .test_async_custody import SigningFixtures
from .models import Endorsement


class LocalExpiryTests(SimpleTestCase):
    def test_local_midnight_includes_dst_and_non_whole_hour_zones(self):
        cases = [('2026-11-01', 'America/Chicago', '2026-11-02T06:00:00+00:00'),
                 ('2026-07-31', 'America/Chicago', '2026-08-01T05:00:00+00:00'),
                 ('2026-11-01', 'Asia/Kathmandu', '2026-11-01T18:15:00+00:00'),
                 ('2026-11-01', 'Pacific/Auckland', '2026-11-01T11:00:00+00:00')]
        for day, zone, expected in cases:
            with self.subTest(zone=zone, day=day):
                self.assertEqual(expiration_instant(day, zone).isoformat(), expected)
                payload = {'document': {'authorization_expires': day}, 'signing_audit': {'signing_timezone': zone}}
                instant = datetime.fromisoformat(expected)
                with patch('django.utils.timezone.now', return_value=instant-timedelta(microseconds=1)):
                    self.assertFalse(is_expired(payload))
                with patch('django.utils.timezone.now', return_value=instant):
                    self.assertTrue(is_expired(payload))

    def test_legacy_utc_and_nonexpiring_records(self):
        self.assertIsNone(expiration_instant(None, 'UTC'))
        self.assertFalse(is_expired({'document': {}}))
        payload = {'document': {'authorization_expires': '2026-11-29'}}
        with patch('django.utils.timezone.now', return_value=datetime(2026, 11, 30, tzinfo=timezone.utc)):
            self.assertTrue(is_expired(payload))


class SigningZoneTests(SigningFixtures):
    def test_signer_zone_is_saved_in_signed_audit_and_expiry_index(self):
        import json
        _, path, _ = self.invite(kind='A06', issuer_role='flight_instructor', authorization_days=90, weather_limitations='Test limitations')
        response = Client().post(path, {'strokes':json.dumps([[[.1,.2],[.7,.5]]]), 'stroke_aspect_ratio':3,
            'signed_at':datetime.now(timezone.utc).isoformat(), 'signing_timezone':'America/Chicago', 'consent':'on'})
        self.assertEqual(response.status_code, 302)
        item = Endorsement.objects.latest('pk')
        self.assertEqual(item.signed_data['signing_audit']['signing_timezone'], 'America/Chicago')
        self.assertEqual(item.lifecycle.signing_timezone, 'America/Chicago')
        self.assertEqual(item.lifecycle.expires_at, expiration_instant(item.lifecycle.expires_on, 'America/Chicago'))
        from django.core import mail
        from .tasks import check_endorsement_expiry
        mail.outbox.clear()
        with patch('django.utils.timezone.now', return_value=item.lifecycle.expires_at-timedelta(microseconds=1)):
            check_endorsement_expiry(item.pk)
        self.assertEqual(len(mail.outbox), 0)
        with patch('django.utils.timezone.now', return_value=item.lifecycle.expires_at):
            check_endorsement_expiry(item.pk)
            check_endorsement_expiry(item.pk)
        self.assertEqual(len(mail.outbox), 1)

    def test_invalid_zone_does_not_save_signature(self):
        import json
        _, path, _ = self.invite()
        response = Client().post(path, {'strokes':json.dumps([[[.1,.2],[.7,.5]]]), 'stroke_aspect_ratio':3,
            'signed_at':datetime.now(timezone.utc).isoformat(), 'signing_timezone':'Invented/Location', 'consent':'on'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Endorsement.objects.exists())
