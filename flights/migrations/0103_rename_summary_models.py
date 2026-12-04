from django.db import migrations


RENAMES = (('stat', 'aircrafttotal', 'Aircraft Total'), ('total', 'alltotal', 'All Total'))


def rename_permissions(apps, schema_editor, backwards=False):
    ContentType = apps.get_model('contenttypes', 'ContentType')
    Permission = apps.get_model('auth', 'Permission')
    alias = schema_editor.connection.alias
    for old, new, label in RENAMES:
        if backwards:
            old, new, label = new, old, {'stat': 'stat', 'total': 'total'}[old]
        # migrate may already have renamed the content type via its built-in
        # RenameContentType operation. MigrationExecutor callers need it here.
        content_type = ContentType.objects.using(alias).filter(app_label='flights', model=new).first()
        previous = ContentType.objects.using(alias).filter(app_label='flights', model=old).first()
        if content_type is not None and previous is not None and content_type.pk != previous.pk:
            raise RuntimeError(f'Conflicting flights content types for {old} and {new}; no permissions were discarded.')
        if content_type is None:
            content_type = previous
            if content_type is not None:
                content_type.model = new
                content_type.save(using=alias, update_fields=['model'])
        if content_type is None:
            continue  # Fresh databases create permissions after migrations.
        for action in ('add', 'change', 'delete', 'view'):
            Permission.objects.using(alias).filter(content_type_id=content_type.pk, codename=f'{action}_{old}').update(
                codename=f'{action}_{new}', name=f'Can {action} {label}')


def forwards(apps, schema_editor):
    rename_permissions(apps, schema_editor)


def backwards(apps, schema_editor):
    rename_permissions(apps, schema_editor, backwards=True)


class Migration(migrations.Migration):
    dependencies = [
        ('flights', '0102_rolling_summary_freshness'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]
    operations = [
        migrations.RenameModel(old_name='Stat', new_name='AircraftTotal'),
        migrations.RenameModel(old_name='Total', new_name='AllTotal'),
        migrations.AlterModelOptions(name='aircrafttotal', options={
            'ordering': ['user', '-last_flown'], 'verbose_name': 'Aircraft Total', 'verbose_name_plural': 'Aircraft Totals'}),
        migrations.AlterModelOptions(name='alltotal', options={
            'ordering': ['user', '-total_time'], 'verbose_name': 'All Total', 'verbose_name_plural': 'All Totals'}),
        migrations.RunPython(forwards, backwards),
    ]
