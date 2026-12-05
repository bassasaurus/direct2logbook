from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('flights', '0103_rename_summary_models')]
    operations = [
        migrations.AddField(model_name='approach', name='airport', field=models.CharField(max_length=10, blank=True, default='')),
        migrations.AddField(model_name='approach', name='runway', field=models.CharField(max_length=3, blank=True, default='')),
    ]
