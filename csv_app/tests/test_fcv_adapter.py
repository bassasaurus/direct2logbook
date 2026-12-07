"""Synthetic FCV exports; no customer flight data is committed."""
from django.test import SimpleTestCase
from csv_app.mapping import read_source, normalize_mapping, MAPPING_FIELDS
from csv_app.forms import ColumnMappingForm
from csv_app.tests.test_adapters import source

HEADERS = ['flight_number', 'deadhead', 'dep_airport', 'arr_airport',
           'dep_datetime_local', 'dep_datetime_utc', 'block', 'tail_number',
           'fcv_tail_number', 'fcv_aircraft_type']


class FCVAdapterTests(SimpleTestCase):
    def table(self, marker=''):
        return read_source(source(HEADERS, [['927', marker, 'ORD', 'MCO',
            '2017-12-18 10:50:00', '2017-12-18 16:50:00', '2:35', '/319', 'N12345', 'A319']]))

    def test_native_semantics_and_dependency_tracking(self):
        table = self.table()
        self.assertEqual(table.source_key, 'fcv')
        selected = table.suggestions()
        self.assertEqual({name: table.records[0][selected[name]] for name in
            ('date', 'route', 'duration', 'registration', 'aircraft')},
            {'date': '2017-12-18', 'route': 'ORD-MCO', 'duration': '2:35',
             'registration': 'N12345', 'aircraft': 'A319'})
        self.assertNotIn('pilot in command', selected)
        self.assertNotIn('second in command', selected)
        self.assertNotIn('operating rules', selected)
        self.assertEqual(table.candidates()['registration'], [8])
        consumed = table.consumed_columns(selected.values())
        self.assertTrue({'2', '3', '4'}.issubset(consumed))
        self.assertNotIn('7', consumed)
        self.assertFalse(table.source_errors)

    def test_wizard_builds_each_route_from_original_endpoints(self):
        import csv, io
        table = self.table()
        form = ColumnMappingForm(table=table)
        self.assertEqual(form['map_3'].value(), 'airports')
        self.assertEqual(form[f'map_{MAPPING_FIELDS.index("departure")}'].value(), '2')
        self.assertEqual(form[f'map_{MAPPING_FIELDS.index("destination")}'].value(), '3')
        self.assertNotIn('Complete Route', [item['name'] for item in form.unused_columns()])
        data = {name: form[name].value() or '' for name in form.fields}
        data.update(xc_mode='full', use_role_history='', map_5='constant', value_5='yes', ignore_unused='on')
        checked = ColumnMappingForm(data, table=table)
        self.assertTrue(checked.is_valid(), checked.errors)
        result = list(csv.DictReader(io.StringIO(normalize_mapping(table, checked.cleaned_data['mapping']))))
        self.assertEqual(result[0]['route'], 'ORD-MCO')
        self.assertEqual(result[0]['duration'], '2.6')
        self.assertEqual(result[0]['pilot in command'], '2.6')
        self.assertEqual(result[0]['cross country'], '2.6')

    def test_partial_aircraft_column_defaults_to_aircraft_resolution(self):
        table = self.table()
        table.records[0][9] = ''
        form = ColumnMappingForm(table=table, defer_registry=True)
        self.assertEqual(form['map_1'].value(), 'registry')

    def test_prepared_multistop_route_keeps_intermediate_airports(self):
        table = read_source(source(['Date','Tail Number','Model','From','To','Route','Total Flight Time','PIC'],
            [['2020-01-01','N12345','C172','KIAH','KDFW','KAUS','2','2']]))
        form = ColumnMappingForm(table=table)
        self.assertNotEqual(form['map_3'].value(), 'airports')
        selected = int(form['map_3'].value())
        self.assertEqual(table.records[0][selected], 'KIAH-KAUS-KDFW')

    def test_deadhead_and_unknown_markers_require_review(self):
        for marker in ('DH', 'DH/RLS/', 'N'):
            with self.subTest(marker=marker):
                self.assertIn('2', self.table(marker).source_errors)

    def test_similar_generic_columns_do_not_claim_fcv(self):
        table = read_source(source(['dep_airport', 'arr_airport', 'block'], [['ORD', 'MCO', '2:35']]))
        self.assertEqual(table.source_key, '')
