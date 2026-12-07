"""XC is an explicit import decision, never inferred from an unfamiliar file."""
import csv
import io
from django.test import SimpleTestCase, TestCase
from django.contrib.auth import get_user_model
from csv_app.mapping import read_source, normalize_mapping
from csv_app.forms import ColumnMappingForm, RowCorrectionForm
from csv_app.tests.test_mapping import choices
from csv_app.tests.test_adapters import source
from csv_app.tests.record_fixtures import seed_records
from csv_app.tests.airport_fixtures import seed_airports
from csv_app.views.workflow import resolve_preview
from csv_app.rows import validate_rows


def table(xc=''):
    return read_source(source(['Flight Date','Aircraft Model','Tail Number','Route','Duration','PIC','Cross Country'],
        [['2020-01-01','C172','N12345','KIAH-KCLL','2.6','2.6',xc]]))


class XCChoiceTests(SimpleTestCase):
    def test_missing_xc_requires_choice_and_default_only_fills_missing_values(self):
        missing = table()
        data = dict(choices(missing), xc_mode='', time_units='hours', ignore_unused='on')
        form = ColumnMappingForm(data, table=missing)
        self.assertFalse(form.is_valid())
        self.assertIn('xc_mode', form.errors)
        for mode, expected in [('full', '2.6'), ('review', '')]:
            form = ColumnMappingForm(dict(data, xc_mode=mode), table=missing)
            self.assertTrue(form.is_valid(), form.errors)
            row = list(csv.DictReader(io.StringIO(normalize_mapping(missing, form.cleaned_data['mapping']))))[0]
            self.assertEqual(row['cross country'], expected)
        for supplied in ('0', '1.2', '2.6'):
            known = table(supplied)
            form = ColumnMappingForm(dict(choices(known), xc_mode='full', time_units='hours'), table=known)
            self.assertTrue(form.is_valid(), form.errors)
            row = list(csv.DictReader(io.StringIO(normalize_mapping(known, form.cleaned_data['mapping']))))[0]
            self.assertEqual(row['cross country'], supplied)


class XCManualReviewTests(TestCase):
    def test_manual_xc_requires_yes_or_no_and_excluded_rows_need_no_decision(self):
        user = get_user_model().objects.create_user(username='xc-review')
        seed_records(user); seed_airports()
        t = table()
        form = ColumnMappingForm(dict(choices(t), xc_mode='review', time_units='hours', ignore_unused='on'), table=t)
        self.assertTrue(form.is_valid(), form.errors)
        mapping = form.cleaned_data['mapping']; mapping['operating rules'] = {'value': '91'}
        from csv_app.models import CSVImportBatch
        batch = CSVImportBatch(user=user, column_mapping=mapping, row_count=1)
        context = resolve_preview(user, normalize_mapping(t, mapping), batch=batch)
        self.assertTrue(context['row_choice'])
        data_rows = context['batch'].row_data
        self.assertIn('cross country', validate_rows(user, data_rows)[2])
        row = data_rows['rows'][0]
        data = {f'row_2_{index}':value for index,value in enumerate(row['values'])}
        missing = RowCorrectionForm(data, data_rows=data_rows)
        self.assertFalse(missing.is_valid())
        self.assertIn('xc_decision_2', missing.errors)
        for decision, expected in [('yes', '2.6'), ('no', '0')]:
            picked = RowCorrectionForm(dict(data, xc_decision_2=decision), data_rows=data_rows)
            self.assertTrue(picked.is_valid(), picked.errors)
            corrected = picked.corrected()
            self.assertFalse(corrected['rows'][0]['needs_xc_review'])
            self.assertEqual(corrected['rows'][0]['values'][7], expected)
            self.assertEqual(validate_rows(user, corrected), {})
        excluded = RowCorrectionForm(dict(data, exclude_2='on'), data_rows=data_rows)
        self.assertTrue(excluded.is_valid(), excluded.errors)
        self.assertEqual(validate_rows(user, excluded.corrected()), {})
