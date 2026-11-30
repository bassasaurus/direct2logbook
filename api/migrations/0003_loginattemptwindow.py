from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('api', '0002_sync_receipt_retention')]
    operations = [migrations.CreateModel(
        name='LoginAttemptWindow',
        fields=[
            ('key', models.CharField(max_length=64, primary_key=True, serialize=False)),
            ('started_at', models.DateTimeField(db_index=True)),
            ('attempts', models.PositiveIntegerField(default=0)),
        ],
    )]
