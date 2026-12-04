from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('signature', '0041_participant_link_history'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(
        name='TrainingParticipantReconciliation',
        fields=[
            ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True, serialize=False, to=settings.AUTH_USER_MODEL)),
            ('requested_at', models.DateTimeField()),
            ('completed_at', models.DateTimeField(blank=True, null=True)),
            ('last_attempt', models.DateTimeField(blank=True, null=True)),
            ('attempts', models.PositiveIntegerField(default=0)),
        ],
    )]
