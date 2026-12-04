from decimal import Decimal

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class SummaryModelRenameTests(TransactionTestCase):
    """The rename preserves balances, row IDs, permission grants and rollback."""

    def test_rows_permissions_and_reverse_migration(self):
        before = ('flights', '0102_rolling_summary_freshness')
        after = ('flights', '0103_rename_summary_models')
        executor = MigrationExecutor(connection)
        executor.migrate([before])
        try:
            apps = executor.loader.project_state([before, ('auth', '0012_alter_user_first_name_max_length'),
                ('contenttypes', '0002_remove_content_type_name')]).apps
            user = apps.get_model('auth', 'User').objects.create(username='rename-summary-owner')
            group = apps.get_model('auth', 'Group').objects.create(name='Summary readers')
            old_rows = {}
            grants = {}
            for old_name, new_name, field, key in (
                ('Stat', 'AircraftTotal', 'aircraft_type', 'B737'),
                ('Total', 'AllTotal', 'total', 'All'),
            ):
                row = apps.get_model('flights', old_name).objects.create(
                    user_id=user.pk, **{field: key}, total_time=Decimal('123.4'),
                    second_in_command=Decimal('100.2'), rolling_as_of='2026-12-04')
                old_rows[new_name] = (row.pk, dict(total_time=row.total_time,
                    second_in_command=row.second_in_command, user_id=user.pk, **{field: key}))
                content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
                    app_label='flights', model=old_name.lower())
                permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
                    content_type_id=content_type.pk, codename=f'view_{old_name.lower()}',
                    defaults={'name': f'Can view {old_name.lower()}'})
                group.permissions.add(permission)
                user.user_permissions.add(permission)
                grants[new_name] = (permission.pk, content_type.pk)
            executor = MigrationExecutor(connection)
            executor.migrate([after])
            apps = executor.loader.project_state([after]).apps
            for new_name, (pk, values) in old_rows.items():
                row = apps.get_model('flights', new_name).objects.get(pk=pk)
                for field, value in values.items():
                    self.assertEqual(getattr(row, field), value)
                self.assertEqual(str(row.rolling_as_of), '2026-12-04')
                permission_id, type_id = grants[new_name]
                permission = apps.get_model('auth', 'Permission').objects.get(pk=permission_id)
                self.assertEqual(permission.codename, f'view_{new_name.lower()}')
                self.assertEqual(permission.content_type_id, type_id)
                self.assertEqual(permission.content_type.model, new_name.lower())
                self.assertTrue(permission.group_set.filter(pk=group.pk).exists())
                self.assertTrue(permission.user_set.filter(pk=user.pk).exists())
            executor = MigrationExecutor(connection)
            executor.migrate([before])
            apps = executor.loader.project_state([before, ('auth', '0012_alter_user_first_name_max_length'),
                ('contenttypes', '0002_remove_content_type_name')]).apps
            for old_name, new_name in (('Stat', 'AircraftTotal'), ('Total', 'AllTotal')):
                pk, _ = old_rows[new_name]
                self.assertEqual(apps.get_model('flights', old_name).objects.get(pk=pk).total_time, Decimal('123.4'))
                permission = apps.get_model('auth', 'Permission').objects.get(pk=grants[new_name][0])
                self.assertEqual(permission.codename, f'view_{old_name.lower()}')
                self.assertEqual(permission.content_type.model, old_name.lower())
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
