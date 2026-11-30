from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('signature', '0027_delete_signature')]
    operations = [
        migrations.AddField(model_name='endorsement', name='issuing_instructor', field=models.BooleanField(default=False, editable=False)),
        migrations.AddField(model_name='endorsementinvitation', name='issuing_instructor', field=models.BooleanField(default=False, editable=False)),
    ]
