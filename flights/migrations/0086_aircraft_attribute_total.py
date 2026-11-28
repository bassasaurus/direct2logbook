from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('flights', '0085_flight_training_program_and_more')]
    operations = [
        migrations.RenameModel(old_name='Endorsement', new_name='AircraftAttributeTotal'),
        migrations.RemoveConstraint(model_name='aircraftattributetotal', name='endorsement_user_kind_unique'),
        migrations.RenameField(model_name='aircraftattributetotal', old_name='endorsement', new_name='attribute'),
        migrations.AddConstraint(model_name='aircraftattributetotal', constraint=models.UniqueConstraint(fields=['user', 'attribute'], name='aircraft_attribute_user_kind_unique')),
    ]
