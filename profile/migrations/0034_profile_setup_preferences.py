from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('profile', '0033_encrypt_private_profile_fields')]
    operations = [
        migrations.AddField(model_name='profile', name='setup_path', field=models.CharField(blank=True, default='', max_length=12, choices=[('import', 'Import a Logbook'), ('balances', 'Enter Previous Aircraft Totals'), ('fresh', 'Start Fresh'), ('instructor', 'Use Instructor Tools')])),
        migrations.AddField(model_name='profile', name='setup_dismissed', field=models.BooleanField(default=False)),
    ]
