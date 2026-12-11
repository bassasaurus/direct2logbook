"""Device addenda preserve selected entries without inflating aircraft totals."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase
from pdf_output.training_rows import partition_sessions, simulator_addendum


class TrainingAddendaTests(SimpleTestCase):
    def test_partition_preserves_order_and_selected_records(self):
        aircraft = SimpleNamespace(simulator=False)
        device = SimpleNamespace(simulator=True)
        legacy_aircraft = SimpleNamespace(simulator=None)
        flights, devices = partition_sessions([aircraft, device, legacy_aircraft])
        self.assertEqual(flights, [aircraft, legacy_aircraft])
        self.assertEqual(devices, [device])

    def test_addendum_keeps_four_approaches_and_separate_totals(self):
        approaches = [SimpleNamespace(approach_type=kind, number=number)
                      for number, kind in enumerate(['ILS', 'LPV', 'VOR', 'LOC'], 1)]
        session = SimpleNamespace(date=date(2026, 12, 1), logbook_number=3,
            aircraft_type='B737', device_type='FFS', atd_type='', device_id='TEST<&>',
            registration=None, training_program='121', duration=Decimal('2.0'),
            simulated_instrument=Decimal('1.5'), hold=True,
            approach_set=SimpleNamespace(all=lambda: approaches),
            holding_set=SimpleNamespace(all=lambda: []))
        table = simulator_addendum([session], 730)
        self.assertEqual(table.repeatRows, 1)
        self.assertEqual(table._cellvalues[0][0],'Date')
        self.assertEqual(table._cellvalues[1][0].getPlainText(),'Dec 1, 2026')
        self.assertEqual(table._cellvalues[-1][4:6], ['2.0', '1.5'])
        self.assertEqual(table._cellvalues[1][2].getPlainText(), 'FFS TEST<&>')
        for kind in ['ILS', 'LPV', 'VOR', 'LOC']:
            self.assertIn(kind, table._cellvalues[1][6].getPlainText())
        table.wrap(730, 450)
        self.assertGreater(table._rowHeights[1], 40)


    def test_page_break_keeps_simulator_totals_with_final_session(self):
        from copy import copy
        session = SimpleNamespace(date=date(2026, 12, 1), logbook_number=1,
            aircraft_type='B737', device_type='FFS', atd_type='', device_id='TEST',
            registration=None, training_program='121', duration=Decimal('2.0'),
            simulated_instrument=Decimal('1.5'), hold=False,
            approach_set=SimpleNamespace(all=lambda: []),
            holding_set=SimpleNamespace(all=lambda: []))
        rows = [copy(session) for _ in range(3)]
        for number, row in enumerate(rows, 1): row.logbook_number = number
        table = simulator_addendum(rows, 730)
        table.wrap(730, 1000)
        # Enough space for every session, but not the totals: move the final
        # session with its total instead of creating a totals-only page.
        pieces = table.split(730, sum(table._rowHeights[:-1]) + .1)
        self.assertEqual(len(pieces), 2)
        self.assertEqual(len(pieces[-1]._cellvalues), 3)  # header, session, totals
        self.assertEqual(pieces[-1]._cellvalues[-1][4:6], ['6.0', '4.5'])


class AircraftTypeCellTests(SimpleTestCase):
    def test_classification_uses_shared_aircraft_codes_and_muted_style(self):
        from reportlab.lib.styles import ParagraphStyle
        from pdf_output.training_rows import aircraft_type_cell
        class Aircraft:
            def __str__(self): return 'TEST<&>'
        for category, aircraft_class, expected in [('A','SEL','ASEL'),('A','MEL','AMEL'),('R','HELO','HELO'),('GL','','GL'),('PL','','PL')]:
            aircraft=Aircraft();aircraft.aircraft_category=category;aircraft.aircraft_class=aircraft_class
            cell=aircraft_type_cell(aircraft,ParagraphStyle('Test'))
            self.assertIn(expected,cell.getPlainText())
            self.assertIn('TEST&lt;&amp;&gt;',cell.text)
            self.assertIn('color="#64748b"',cell.text)

    def test_classification_includes_cumulative_hours_when_supplied(self):
        from types import SimpleNamespace
        from decimal import Decimal
        from reportlab.lib.styles import ParagraphStyle
        from pdf_output.training_rows import aircraft_type_cell
        aircraft = SimpleNamespace(aircraft_category='A', aircraft_class='SEL')
        cell = aircraft_type_cell(aircraft, ParagraphStyle('Test'), Decimal('123.4'))
        self.assertIn('ASEL 123.4', cell.getPlainText())


class ApproachCellTests(SimpleTestCase):
    def test_four_approaches_print_airport_count_and_runway_in_two_columns(self):
        from types import SimpleNamespace
        from reportlab.lib.styles import ParagraphStyle
        from pdf_output.training_rows import approach_cell
        entries = [SimpleNamespace(airport='HOU', runway='13R', approach_type=kind, number=index+1)
                   for index, kind in enumerate(['ILS', 'LOC', 'LPV', 'VOR'])]
        cell = approach_cell(entries, ParagraphStyle('Test', fontSize=8.5, leading=10))
        self.assertEqual(len(cell._cellvalues), 2)
        for index, paragraph in enumerate(item for row in cell._cellvalues for item in row):
            self.assertIn('HOU', paragraph.getPlainText())
            self.assertIn(f'× {index+1}', paragraph.getPlainText())
            self.assertIn('RWY 13R', paragraph.getPlainText())
