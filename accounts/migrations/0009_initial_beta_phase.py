from django.db import migrations


def set_initial_phase(apps, schema_editor):
    apps.get_model('accounts', 'ReleasePhase').objects.using(schema_editor.connection.alias).get_or_create(pk=1, defaults={'phase':'beta'})


class Migration(migrations.Migration):
    dependencies = [('accounts', '0008_earlyaccessenrollment_releasephase')]
    operations = [migrations.RunPython(set_initial_phase, migrations.RunPython.noop)]
