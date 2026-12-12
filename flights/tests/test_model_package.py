"""Public model imports remain compatible with the app registry and migrations."""
from importlib import import_module
import pickle

from django.apps import apps
from django.test import SimpleTestCase

from flights import models


class ModelPackageTests(SimpleTestCase):
    def test_public_models_keep_registry_identity_and_database_tables(self):
        groups = {
            'airports': ['MapData'],
            'aircraft': ['Aircraft', 'TailNumber'],
            'flight': ['Flight', 'LogbookSequence'],
            'training': ['Approach', 'Holding'],
            'previous_totals': ['Imported'],
            'totals': ['AircraftTotal', 'AllTotal', 'Power', 'Regs', 'Weight', 'AircraftAttributeTotal'],
        }
        registered = set(apps.get_app_config('flights').get_models())
        expected = set()
        for module_name, names in groups.items():
            module = import_module(f'flights.models.{module_name}')
            for name in names:
                with self.subTest(model=name):
                    model = getattr(models, name)
                    expected.add(model)
                    self.assertIs(model, getattr(module, name))
                    self.assertIs(model, apps.get_model('flights', name))
                    self.assertEqual(model._meta.db_table, f'flights_{name.lower()}')
        self.assertEqual(registered, expected)

    def test_historical_upload_callback_and_queryset_still_resolve(self):
        from flights.models.fields import user_directory_path
        from flights.models.flight import FlightQuerySet

        self.assertIs(models.user_directory_path, user_directory_path)
        self.assertEqual(user_directory_path.__module__, 'flights.models')
        self.assertIs(pickle.loads(pickle.dumps(user_directory_path)), user_directory_path)
        self.assertIs(models.FlightQuerySet, FlightQuerySet)
        initial = import_module('flights.migrations.0001_initial')
        self.assertIs(initial.flights.models.user_directory_path, user_directory_path)
