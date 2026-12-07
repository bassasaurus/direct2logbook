"""The single-model migration preserves identifiers, references, and saved maps."""
from base64 import b64decode
from datetime import date
from unittest.mock import patch
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from picklefield.fields import dbsafe_encode


class MapIdentifierMigrationTests(TransactionTestCase):
    before = [('flights','0088_remove_legacy_aircraft_lookups')]
    after = [('flights','0089_consolidate_map_identifiers')]

    def tearDown(self):
        executor=MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_all_code_types_and_saved_route_snapshots_survive_and_can_be_reversed(self):
        executor=MigrationExecutor(connection);executor.migrate(self.before)
        old=executor.loader.project_state(self.before).apps
        Airport=old.get_model('flights','MapData');Code=old.get_model('flights','AirportCode')
        User=old.get_model('auth','User');Aircraft=old.get_model('flights','Aircraft')
        Tail=old.get_model('flights','TailNumber');Flight=old.get_model('flights','Flight')
        airport=Airport.objects.create(name='Legacy field',icao='KLEG',iata='OLD',country='United States',
            latitude=29.5,longitude=-95.5,ourairports_id=100)
        empty=Airport.objects.create(name='No aliases',icao='KNON',iata='NON')
        pairs=[('KOLD','icao'),('NEW','iata'),('OLD','faa'),('KLEG','gps'),('OLD','local'),('\\N','legacy')]
        for code,kind in pairs:Code.objects.create(airport=airport,code=code,kind=kind)
        user=User.objects.create(username='identifier-migration')
        aircraft=Aircraft.objects.create(user_id=user.pk,aircraft_type='C172',aircraft_category='A',aircraft_class='SEL')
        tail=Tail.objects.create(user_id=user.pk,aircraft_id=aircraft.pk,registration='N12345',is_91=True)
        choice={'route':'KLEG-KOLD','airports':{'0':airport.pk,'1':airport.pk}}
        flight=Flight.objects.create(user_id=user.pk,aircraft_type_id=aircraft.pk,registration_id=tail.pk,
            date=date(2026,11,28),duration='1.5',route='KLEG-KOLD',route_airport_choices=choice)
        # Reproduce the old prefetched reverse relation, including a QuerySet's
        # direct reference to the retired runtime class. All values are synthetic.
        import flights.models
        airport._prefetched_objects_cache={'codes':Code.objects.filter(airport=airport)}
        with patch.object(flights.models,'AirportCode',Code,create=True),patch.object(Code,'__module__','flights.models'):
            encoded=str(dbsafe_encode([airport,airport],copy=False))
        self.assertIn(b'AirportCode',b64decode(encoded))
        with connection.cursor() as cursor:
            cursor.execute('UPDATE flights_flight SET route_data=%s WHERE id=%s',[encoded,flight.pk])
        canonical=Airport.objects.order_by('pk').values_list('pk','name','icao','iata','latitude','longitude','ourairports_id')
        expected=list(canonical)
        executor=MigrationExecutor(connection);executor.migrate(self.after)
        new=executor.loader.project_state(self.after).apps
        self.assertNotIn('flights_airportcode',connection.introspection.table_names())
        self.assertEqual(list(new.get_model('flights','MapData').objects.order_by('pk').values_list(
            'pk','name','icao','iata','latitude','longitude','ourairports_id')),expected)
        # Runtime models and route resolution require the current schema.
        executor=MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        from flights.models import MapData,Flight as CurrentFlight
        from flights.airport_identifiers import identifier_pairs
        updated=MapData.objects.get(pk=airport.pk)
        self.assertEqual(identifier_pairs(updated.identifiers),set(pairs))
        self.assertEqual(MapData.objects.get(pk=empty.pk).identifiers,{})
        saved=CurrentFlight.objects.only('pk','route_airport_choices','registration','route_data').get(pk=flight.pk)
        self.assertEqual(saved.route_airport_choices,choice)
        self.assertEqual(saved.registration_id,tail.pk)
        self.assertEqual([item.pk for item in saved.route_data],[airport.pk,airport.pk])
        self.assertEqual([(item.latitude,item.longitude) for item in saved.route_data],[(29.5,-95.5)]*2)
        self.assertTrue(all(not item._prefetched_objects_cache for item in saved.route_data))
        with connection.cursor() as cursor:
            cursor.execute('SELECT route_data FROM flights_flight WHERE id=%s',[flight.pk])
            self.assertNotIn(b'airportcode',b64decode(cursor.fetchone()[0]).lower())
        from flights.airport_resolution import resolve_route
        for code in ('KLEG','KOLD','NEW','OLD'):
            self.assertEqual(resolve_route(code)[0]['airport'].pk,airport.pk)
        executor=MigrationExecutor(connection);executor.migrate(self.before)
        restored=executor.loader.project_state(self.before).apps
        self.assertEqual(set(restored.get_model('flights','AirportCode').objects.values_list('code','kind')),set(pairs))
        self.assertEqual(list(restored.get_model('flights','MapData').objects.order_by('pk').values_list(
            'pk','name','icao','iata','latitude','longitude','ourairports_id')),expected)
