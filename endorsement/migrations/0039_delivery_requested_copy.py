from django.db import migrations,models


class Migration(migrations.Migration):
    dependencies=[('signature','0038_training_participants')]
    operations=[migrations.AddField(model_name='endorsementdelivery',name='requested_copy',field=models.BooleanField(default=False,editable=False))]
