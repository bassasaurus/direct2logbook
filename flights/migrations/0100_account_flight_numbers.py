from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def number_flights(apps, schema_editor):
    alias = schema_editor.connection.alias
    Flight = apps.get_model('flights', 'Flight')
    Sequence = apps.get_model('flights', 'LogbookSequence')
    owner = None
    number = 0
    batch = []
    for flight in Flight.objects.using(alias).order_by('user_id', 'date', 'pk').iterator(chunk_size=1000):
        if owner != flight.user_id:
            if owner is not None:
                Sequence.objects.using(alias).create(user_id=owner, last_flight_number=number)
            owner, number = flight.user_id, 0
        number += 1
        flight.logbook_number = number
        batch.append(flight)
        if len(batch) == 1000:
            Flight.objects.using(alias).bulk_update(batch, ['logbook_number'])
            batch = []
    if batch:
        Flight.objects.using(alias).bulk_update(batch, ['logbook_number'])
    if owner is not None:
        Sequence.objects.using(alias).create(user_id=owner, last_flight_number=number)


class Migration(migrations.Migration):
    dependencies = [('flights', '0099_remove_legacy_crew_error'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(name='LogbookSequence', fields=[
            ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True, serialize=False, to=settings.AUTH_USER_MODEL)),
            ('last_flight_number', models.PositiveBigIntegerField(default=0)),
            ('last_lesson_number', models.PositiveBigIntegerField(default=0)),
        ]),
        migrations.AddField(model_name='flight', name='logbook_number', field=models.PositiveBigIntegerField(null=True, editable=False)),
        migrations.RunPython(number_flights, migrations.RunPython.noop),
        migrations.AlterField(model_name='flight', name='logbook_number', field=models.PositiveBigIntegerField(editable=False)),
        migrations.AddConstraint(model_name='flight', constraint=models.UniqueConstraint(fields=['user', 'logbook_number'], name='flight_user_number_unique')),
        migrations.AddConstraint(model_name='flight', constraint=models.CheckConstraint(condition=models.Q(logbook_number__gte=1), name='flight_number_positive')),
    ]
