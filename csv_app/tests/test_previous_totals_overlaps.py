from datetime import date
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from csv_app.models import CSVImportBatch
from csv_app.overlaps import possible_overlaps, validate_overlap_review, OverlapReviewRequired
from csv_app.tests.test_atomic_import import content, row
from csv_app.tests.record_fixtures import seed_records
from csv_app.tests.airport_fixtures import seed_airports
from flights.models import Imported
from flights.tests.factories import with_part_91_default


@override_settings(SECURE_SSL_REDIRECT=False)
class PreviousTotalsOverlapTests(TestCase):
    def setUp(self):
        seed_airports()
        self.user=with_part_91_default(get_user_model().objects.create_user('balance-overlap'))
        self.aircraft,_=seed_records(self.user)
        self.balance=Imported.objects.create(user=self.user,aircraft_type=self.aircraft,is_91=True,
            total_time='100',balance_through=date(2026,10,20))
        self.batch=SimpleNamespace(content=content(),overlap_review={})

    def test_cutoff_is_inclusive_and_requires_review_even_without_matching_flights(self):
        issue=possible_overlaps(self.batch,self.user)[0]
        self.assertEqual(issue['balances'][0]['pk'],self.balance.pk)
        self.assertEqual(issue['matches'],[])
        with self.assertRaises(OverlapReviewRequired): validate_overlap_review(self.batch,self.user)
        self.batch.overlap_review[str(issue['line'])]={'action':'include','token':issue['token']}
        validate_overlap_review(self.batch,self.user)
        self.balance.total_time='101';self.balance.save()
        with self.assertRaises(OverlapReviewRequired): validate_overlap_review(self.batch,self.user)

    def test_later_flights_other_accounts_and_legacy_unknown_cutoffs_do_not_match(self):
        self.batch.content=content([row(**{'0':'2026-10-21'})])
        self.assertEqual(possible_overlaps(self.batch,self.user),[])
        self.batch.content=content()
        self.balance.balance_through=None;self.balance.save()
        self.assertEqual(possible_overlaps(self.batch,self.user),[])
        other=with_part_91_default(get_user_model().objects.create_user('other-balance'))
        aircraft,_=seed_records(other)
        Imported.objects.create(user=other,aircraft_type=aircraft,is_91=True,total_time='200',balance_through=date(2026,10,20))
        self.assertEqual(possible_overlaps(self.batch,self.user),[])

    def test_different_operating_rule_does_not_match(self):
        self.balance.is_91=False;self.balance.is_121=True;self.balance.save()
        self.assertEqual(possible_overlaps(self.batch,self.user),[])
