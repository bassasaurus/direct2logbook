from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('api', '0001_initial')]
    operations = [
        migrations.AlterField(model_name='mobilesyncreceipt', name='response', field=models.JSONField(null=True)),
        migrations.AlterField(model_name='mobilesyncreceipt', name='created_at', field=models.DateTimeField(auto_now_add=True, db_index=True)),
    ]
