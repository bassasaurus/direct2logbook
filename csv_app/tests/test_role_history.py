"""Role history fills missing CSV roles without inventing source experience."""
import csv
import io
import json
from django.test import SimpleTestCase, TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse
from csv_app.role_history import apply_history
from csv_app.mapping import read_source, normalize_mapping, MAPPING_FIELDS
from csv_app.forms import ColumnMappingForm
from csv_app.models import CSVImportBatch
from csv_app.validation import HEADERS, OPTIONAL_HEADERS, CSVValidationError
from csv_app.tests.test_adapters import source


def canonical(entries):
    names = HEADERS + OPTIONAL_HEADERS
    return source(names, [[entry.get(name, '') for name in names] for entry in entries])


class RoleHistoryTests(SimpleTestCase):
    def test_transition_boundary_source_roles_flags_devices_and_retry(self):
        content = canonical([
            {'date': '2020-12-31', 'duration': '2'},
            {'date': '2021-01-01', 'duration': '3'},
            {'date': '2021-01-02', 'duration': '2', 'pilot in command': '.5', 'second in command': '1.5'},
            {'date': '2021-01-03', 'duration': '1', 'dual': '1'},
            {'date': '2021-01-04', 'duration': '1', 'pilot in command': 'bad'},
            {'date': '2021-01-05', 'duration': '1'},
            {'date': '2021-01-06', 'duration': '2', 'simulator': '2'},
        ])
        history = {'ranges': [{'role': 'pic', 'start': '2021-01-01'}, {'role': 'sic', 'start': ''}]}
        result, preview, _ = apply_history(content, history, {'7': 'Deadhead'})
        rows = list(csv.DictReader(io.StringIO(result)))
        self.assertEqual(rows[0]['second in command'], '2')
        self.assertEqual(rows[1]['pilot in command'], '3')
        for i in range(2, 7):
            self.assertEqual(rows[i]['pilot in command'], list(csv.DictReader(io.StringIO(content)))[i]['pilot in command'])
        self.assertEqual(preview[0]['assigned'], 1)
        self.assertEqual(preview[1]['flagged'], 1)
        self.assertEqual(preview[1]['preserved'], 4)
        self.assertEqual(apply_history(result, history, {'7': 'Deadhead'})[0], result)

    def test_four_explicit_periods_and_boundary_dates(self):
        content = canonical([{'date': f'{year}-01-01', 'duration': '1'} for year in range(2020, 2024)])
        ranges = [{'role': 'sic', 'start': '', 'end': '2021-01-01'},
                  {'role': 'pic', 'start': '2021-01-01', 'end': '2022-01-01'},
                  {'role': 'sic', 'start': '2022-01-01', 'end': '2023-01-01'},
                  {'role': 'pic', 'start': '2023-01-01', 'end': ''}]
        result, preview, _ = apply_history(content, {'ranges': ranges})
        rows = list(csv.DictReader(io.StringIO(result)))
        self.assertEqual([row['pilot in command'] for row in rows], ['', '1', '', '1'])
        self.assertEqual([item['flights'] for item in preview], [1, 1, 1, 1])
        for end in ('2020-06-01', '2021-06-01', ''):
            broken = [dict(item) for item in ranges]; broken[0]['end'] = end
            with self.subTest(end=end), self.assertRaises(CSVValidationError):
                apply_history(content, {'ranges': broken})

    def test_missing_roles_prompt_history_but_clear_roles_do_not(self):
        headers = ['Date', 'Aircraft Type', 'Aircraft Ident', 'Route', 'Duration', 'PIC']
        for pic, expected in [('', True), ('0', True), ('1', False), ('bad', False)]:
            table = read_source(source(headers, [['2020-01-01', 'C172', 'N12345', 'KIAH-KCLL', '1', pic]]))
            self.assertEqual(ColumnMappingForm(table=table)['use_role_history'].value(), expected)

    def test_unrecognized_export_uses_shared_role_route_and_duration_logic(self):
        table = read_source(source(['Flight Date', 'Aircraft Model', 'Registration', 'Dep Airport', 'Arr Airport', 'Block Time'],
            [['2020-01-01', 'C172', 'N12345', 'KIAH', 'KCLL', '2:35']]))
        self.assertEqual(table.source_key, '')
        initial = ColumnMappingForm(table=table, defer_registry=True)
        self.assertTrue(initial['use_role_history'].value())
        self.assertEqual(initial['map_3'].value(), 'airports')
        data = {name: initial[name].value() or '' for name in initial.fields}
        data.update(xc_mode='review', use_role_history='on', role_history=json.dumps([{'role': 'sic', 'start': '', 'end': ''}]), ignore_unused='on')
        form = ColumnMappingForm(data, table=table, defer_registry=True)
        self.assertTrue(form.is_valid(), form.errors)
        result = list(csv.DictReader(io.StringIO(normalize_mapping(table, form.cleaned_data['mapping']))))[0]
        self.assertEqual(result['route'], 'KIAH-KCLL')
        self.assertEqual(result['duration'], '2.6')
        self.assertEqual(result['second in command'], '2.6')
        self.assertEqual(result['cross country'], '')
        self.assertEqual(result['operating rules'], '')

    def test_invalid_duration_stays_for_row_review(self):
        for value in ('', '0', '-1', 'bad', 'NaN'):
            with self.subTest(value=value):
                content = canonical([{'date': '2020-01-01', 'duration': value}])
                result, preview, _ = apply_history(content, {'ranges': [{'role': 'pic', 'start': ''}]})
                self.assertEqual(list(csv.DictReader(io.StringIO(result)))[0]['pilot in command'], '')
                self.assertEqual(preview[0]['flagged'], 1)

    def test_coverage_duplicates_bad_roles_and_dates(self):
        content = canonical([{'date': '2020-01-01', 'duration': '1'}, {'date': '2022-01-01', 'duration': '1'}])
        cases = [[], [{'role': 'pic', 'start': '2021-01-01'}],
            [{'role': 'pic', 'start': ''}, {'role': 'sic', 'start': '2020-01-01'}],
            [{'role': 'pic', 'start': ''}, {'role': 'sic', 'start': '2023-01-01'}],
            [{'role': 'bad', 'start': ''}], [{'role': 'pic', 'start': '2021-02-30'}]]
        for periods in cases:
            with self.subTest(periods=periods), self.assertRaises(CSVValidationError):
                apply_history(content, {'ranges': periods})

    def test_ambiguous_dates_require_explicit_order(self):
        content = canonical([{'date': '01/02/2020', 'duration': '1'}])
        history = {'ranges': [{'role': 'sic', 'start': ''}]}
        with self.assertRaises(CSVValidationError):
            apply_history(content, history)
        result, preview, _ = apply_history(content, dict(history, date_order='dmy'))
        self.assertEqual(preview[0]['start'], '2020-02-01')
        self.assertIn('2020-02-01', result)

    def test_form_accepts_history_instead_of_shared_role_and_converts_minutes(self):
        table = read_source(source(['Date', 'Aircraft Type', 'Aircraft Ident', 'Route', 'Duration'],
                                  [['2020-01-01', 'C172', 'N12345', 'KIAH-KCLL', '90']]))
        data = {f'map_{i}': str(table.suggestions()[name]) if name in table.suggestions() else '' for i, name in enumerate(MAPPING_FIELDS)}
        data.update(xc_mode='full', time_units='minutes', ignore_unused='on', use_role_history='on',
                    role_history=json.dumps([{'role': 'pic', 'start': ''}]))
        form = ColumnMappingForm(data, table=table, defer_registry=True)
        self.assertTrue(form.is_valid(), form.errors)
        result = list(csv.DictReader(io.StringIO(normalize_mapping(table, form.cleaned_data['mapping'], 'minutes'))))
        self.assertEqual(result[0]['duration'], '1.5')
        self.assertEqual(result[0]['pilot in command'], '1.5')
        data['role_history'] = '{invalid'
        form = ColumnMappingForm(data, table=table, defer_registry=True)
        self.assertFalse(form.is_valid())
        self.assertIn('role_history', form.errors)
        data.pop('use_role_history')
        data['role_history'] = '[]'
        form = ColumnMappingForm(data, table=table, defer_registry=True)
        self.assertFalse(form.is_valid())
        self.assertIn('map_5', form.errors)


class RoleHistoryWizardTests(TestCase):
    def test_unresolved_identity_rows_survive_aircraft_first_workflow(self):
        from csv_app.tests.record_fixtures import seed_records
        from csv_app.views.workflow import resolve_preview
        user = get_user_model().objects.create_user(username='unknown-identities')
        seed_records(user)
        missing = {'date': '2020-01-02', 'duration': '1', 'route': 'KIAH-KCLL', 'pilot in command': '1', 'operating rules': '91'}
        known = {**missing, 'date': '2020-01-01', 'aircraft': 'C172', 'registration': 'N12345'}
        for entries in ([missing], [known, missing]):
            with self.subTest(entries=len(entries)):
                result = resolve_preview(user, canonical(entries), source_metadata={'references_first': True})
                self.assertTrue(result.get('row_choice'), result.keys())
                batch = result['batch']
                self.assertEqual(len(batch.row_data['rows']), len(entries))
                self.assertEqual(batch.row_data['rows'][-1]['values'][0], '2020-01-02')
                self.assertEqual(batch.row_data['rows'][-1]['values'][1], '')

    def test_preview_is_read_only_and_pending_aircraft_step_preserves_history(self):
        user = get_user_model().objects.create_user(username='history-test', password='test')
        self.client.force_login(user)
        content = source(['Date', 'Tail Number', 'Total Flight Time'], [['2020-01-01', 'N12345', '1:30']])
        batch = CSVImportBatch.objects.create(user=user, content=content, row_count=1, mapping_complete=False)
        table = read_source(content)
        data = {f'map_{i}': str(table.suggestions()[name]) if name in table.suggestions() else '' for i, name in enumerate(MAPPING_FIELDS)}
        data.update(xc_mode='full', map_1='registry', map_3='constant', value_3='KIAH-KCLL', use_role_history='on', role_history=json.dumps([{'role': 'sic', 'start': ''}]), ignore_unused='on')
        url = reverse('csv_mapping', args=[batch.pk])
        response = self.client.post(url, dict(data, validate_only='1'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['valid'], response.json())
        self.assertEqual(response.json()['role_history_preview'][0]['assigned'], 1)
        batch.refresh_from_db()
        self.assertEqual(batch.column_mapping, {})
        response = self.client.post(url, data)
        self.assertRedirects(response, reverse('csv_aircraft_lookup', args=[batch.pk]))
        batch.refresh_from_db()
        self.assertEqual(json.loads(batch.column_mapping['_pending_columns']['role_history'])[0]['role'], 'sic')
        batch.column_mapping['_registry_progress'] = {'by_registration': {'N12345': 'C172'}}
        batch.save(update_fields=['column_mapping'])
        self.client.post(url, data)
        batch.refresh_from_db()
        self.assertEqual(batch.column_mapping['_registry_progress']['by_registration'], {'N12345': 'C172'})
        returned = self.client.get(url)
        self.assertEqual(json.loads(returned.context['mapping_form']['role_history'].value())[0]['role'], 'sic')
