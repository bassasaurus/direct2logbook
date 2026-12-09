from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('profile', '0034_profile_setup_preferences')]
    operations = [migrations.AddField(model_name='profile', name='setup_defaults_status', field=models.CharField(blank=True, default='', max_length=7, choices=[('saved', 'Saved'), ('skipped', 'Skipped')]))]
