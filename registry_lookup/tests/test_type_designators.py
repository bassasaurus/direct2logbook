from django.test import SimpleTestCase

from registry_lookup.type_designators import CatalogIndex


class TypeDesignatorTests(SimpleTestCase):
    def setUp(self):
        pairs = [('LJ35', 'GATES LEARJET', '35'), ('LJ45', 'LEARJET', '45'),
            ('JS32', 'BRITISH AEROSPACE', 'BAe-3200 Jetstream Super 31'),
            ('JS31', 'BRITISH AEROSPACE', 'BAe-3100 Jetstream 31'),
            ('BE55', 'BEECH', '55 Baron'), ('BE35', 'BEECH', '35 Bonanza'),
            ('C172', 'CESSNA', '172'), ('C500', 'CESSNA', '500'),
            ('R44', 'ROBINSON', 'R-44 Raven'), ('SR22', 'CIRRUS', 'SR-22'),
            ('AT5T', 'AIR TRACTOR', 'AT-502')]
        self.rows = [{'designator': code, 'references': [{'manufacturer': maker, 'model': model}]} for code, maker, model in pairs]
        self.index = CatalogIndex(self.rows)

    def test_reviewed_registry_model_aliases_use_published_designators(self):
        cases = [
            ('GATES LEARJET CORP.', '35A', 'LJ35'),
            ('LEARJET INC', '45', 'LJ45'),
            ('BRITISH AEROSPACE', 'BAE JETSTREAM 3201', 'JS32'),
            ('BRITISH AEROSPACE', 'BAE JETSTREAM 3101', 'JS31'),
            ('BEECH', '95-B55 (T42A)', 'BE55'),
            ('BEECH', 'V35', 'BE35'),
            ('CESSNA', '172S', 'C172'),
            ('CESSNA', '500', 'C500'),
            ('ROBINSON HELICOPTER COMPANY', 'R44 II', 'R44'),
            ('CIRRUS DESIGN CORP', 'SR22', 'SR22'),
            ('AIR TRACTOR INC', 'AT-502B', 'AT5T'),
        ]
        for manufacturer, model, expected in cases:
            with self.subTest(manufacturer=manufacturer, model=model):
                self.assertEqual(self.index.resolve(manufacturer, model), expected)

    def test_unknown_or_ambiguous_models_are_not_guessed(self):
        for manufacturer, model in [('OTHER', '35A'), ('LEARJET INC', '450'),
                ('CESSNA', '172S TURBINE CONVERSION'), ('', 'C172'),
                ('BRITISH AEROSPACE', '310'), ('SCHLEICHER', 'ASW-20')]:
            self.assertEqual(self.index.resolve(manufacturer, model), '')

    def test_codes_come_only_from_the_downloaded_catalog_and_ambiguity_is_not_guessed(self):
        self.assertEqual(CatalogIndex([]).resolve('CESSNA', '172S'), '')
        index = CatalogIndex(self.rows + [{'designator': 'TEST', 'references': [{'manufacturer': 'CESSNA', 'model': '172'}]}])
        self.assertEqual(index.resolve('CESSNA', '172S'), '')

    def test_model_number_can_omit_marketing_name_but_cannot_choose_between_variants(self):
        index = CatalogIndex([
            {'designator': 'C500', 'references': [{'manufacturer': 'CESSNA', 'model': '500 Citation'}]},
            {'designator': 'ONE', 'references': [{'manufacturer': 'TEST', 'model': '100 Standard'}]},
            {'designator': 'TWO', 'references': [{'manufacturer': 'TEST', 'model': '100 (turbine)'}]},
        ])
        self.assertEqual(index.resolve('CESSNA', '500'), 'C500')
        self.assertEqual(index.resolve('TEST', '100'), '')
        self.assertEqual(index.resolve('TEST', '100 Standard'), 'ONE')
        self.assertEqual(index.resolve('OTHER', '500'), '')
