"""Dropping unused reference tables must not rewrite aircraft classifications."""
from datetime import date
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from flights.aircraft_classification import CLASSES_BY_CATEGORY


class RemoveLegacyAircraftLookupsTests(TransactionTestCase):
    def tearDown(self):
        executor=MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_removes_only_legacy_tables_and_preserves_aircraft_and_flight_references(self):
        before=[('flights','0087_night_full_stop_count')]
        after=[('flights','0088_remove_legacy_aircraft_lookups')]
        executor=MigrationExecutor(connection)
        executor.migrate(before)
        old=executor.loader.project_state(before).apps
        User=old.get_model('auth','User')
        Aircraft=old.get_model('flights','Aircraft')
        Tail=old.get_model('flights','TailNumber')
        Flight=old.get_model('flights','Flight')
        old.get_model('flights','AircraftCategory').objects.create(aircraft_category='Legacy Airplane')
        old.get_model('flights','AircraftClass').objects.create(aircraft_class='Legacy Class')
        user=User.objects.create(username='legacy-lookup-migration')
        records=[]
        for category,classes in CLASSES_BY_CATEGORY.items():
            for klass in classes or ('',):
                item=Aircraft.objects.create(user_id=user.pk,aircraft_type=f'TEST-{len(records)}',
                    aircraft_category=category,aircraft_class=klass)
                records.append((item.pk,item.aircraft_type,category,klass))
        aircraft_id=records[0][0]
        tail=Tail.objects.create(user_id=user.pk,aircraft_id=aircraft_id,registration='N12345',is_91=True)
        flight=Flight.objects.create(user_id=user.pk,aircraft_type_id=aircraft_id,registration_id=tail.pk,
            date=date(2026,11,28),route='IAH-IAH',duration='1.5',pilot_in_command=True)
        references=(flight.pk,flight.aircraft_type_id,flight.registration_id,tail.aircraft_id)
        executor=MigrationExecutor(connection)
        executor.migrate(after)
        new=executor.loader.project_state(after).apps
        tables=connection.introspection.table_names()
        self.assertNotIn('flights_aircraftcategory',tables)
        self.assertNotIn('flights_aircraftclass',tables)
        with self.assertRaises(LookupError):new.get_model('flights','AircraftCategory')
        with self.assertRaises(LookupError):new.get_model('flights','AircraftClass')
        self.assertEqual(list(new.get_model('flights','Aircraft').objects.order_by('pk').values_list(
            'pk','aircraft_type','aircraft_category','aircraft_class')),records)
        updated=new.get_model('flights','Flight').objects.get(pk=flight.pk)
        updated_tail=new.get_model('flights','TailNumber').objects.get(pk=tail.pk)
        self.assertEqual((updated.pk,updated.aircraft_type_id,updated.registration_id,updated_tail.aircraft_id),references)
        self.assertEqual(str(updated.duration),'1.5')
        self.assertTrue(updated.pilot_in_command)
