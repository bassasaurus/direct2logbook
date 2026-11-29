import csv
import io
from django.test import SimpleTestCase
from csv_app.mapping import read_source, normalize_mapping, source_record_choices
from csv_app.forms import ColumnMappingForm
from csv_app.tests.test_mapping import choices

HEADERS = ['Actions', '', 'Master', 'Check-Out Date', 'Aircraft Type', 'Aircraft Tail Nr.',
           'User', 'From', 'To', 'Oth.1', 'CHIEF', 'Ground', 'Flight', 'SEL Time', 'MEL Time',
           'Rotorcraft Time', 'PIC', 'Turbine Time', 'Day', 'Night', 'X-Country', 'Act. Instr.',
           'Sim Instr.', 'Sim. Time', 'Land', 'Inst. Appr.', 'Remarks']

def report(device=False):
    row = ['Show', 'Edit', '123', '01/18/2016 1:01 pm', 'AATD' if device else 'C172',
           'RB-TCC1' if device else 'N12345', 'Student', 'AFW', 'AFW', 'MWL', 'Yes', '0',
           '' if device else '1.5', '1.5', '', '', '1.5', '', '1.5', '0', '1.5', '0.2', '0', '', '2', '1', 'Lesson']
    output=io.StringIO()
    csv.writer(output).writerows([['Table 1']+['']*26, HEADERS, row])
    return output.getvalue()

class CheckoutReportTests(SimpleTestCase):
    def test_header_date_and_intermediate_route_are_recognized(self):
        table=read_source(report())
        self.assertEqual(table.source_key,'checkout-report')
        self.assertEqual(table.row_count,1)
        match=table.suggestions()
        row=next(row for row in table.records if any(row))
        self.assertEqual(row[match['date']], '01/18/2016')
        self.assertEqual(row[match['route']], 'AFW-MWL-AFW')
        self.assertEqual(table.headers[match['registration']], 'Aircraft Tail Nr.')
        self.assertEqual(table.headers[match['instrument']], 'Act. Instr.')
        self.assertNotIn('day landing',match)
        self.assertNotIn('night landing',match)
        self.assertNotIn('dual',match)
        form=ColumnMappingForm({**choices(table),'ignore_unused':'on'},table=table)
        self.assertTrue(form.is_valid(),form.errors)
        content=normalize_mapping(table,form.cleaned_data['mapping'])
        self.assertNotIn('Table 1',content)
        self.assertNotIn('Check-Out Date',content)
        self.assertEqual(sum(bool(row) for row in csv.reader(io.StringIO(content))),2)

    def test_device_category_is_not_imported_as_an_aircraft_model(self):
        table=read_source(report(device=True))
        row=next(row for row in table.records if any(row)); match=table.suggestions()
        self.assertEqual(row[match['aircraft']], '')
        self.assertEqual(row[match['registration']], '')
        self.assertEqual(row[match['device type']], 'ATD')
        self.assertEqual(row[match['device id']], 'RB-TCC1')
        self.assertEqual(row[match['atd type']], 'AATD')
        self.assertIn('Enter Duration',str(table.source_errors))
        form=ColumnMappingForm({**choices(table),'ignore_unused':'on'},table=table)
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(source_record_choices(table,form.cleaned_data['mapping']), {'aircraft': [], 'tailnumbers': {}})

    def test_unknown_title_row_is_not_enough_to_classify_a_file(self):
        table=read_source('Table 1,Other\nhello,world\n')
        self.assertEqual(table.source_key,'')
