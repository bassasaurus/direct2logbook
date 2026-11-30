from django.db import migrations

class Migration(migrations.Migration):
    dependencies = [('signature', '0007_signedendorsement_endorsementdelivery_and_more'), ('flights', '0086_aircraft_attribute_total')]
    operations = [migrations.RenameModel(old_name='SignedEndorsement', new_name='Endorsement')]
