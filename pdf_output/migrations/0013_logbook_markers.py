from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('pdf_output', '0012_pdfrequest_layout_and_more'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.AddField(model_name='pdfrequest', name='markers', field=models.JSONField(null=True, blank=True)),
        migrations.CreateModel(name='LogbookMarkerPreferences', fields=[
            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('config', models.JSONField(default=dict, blank=True)),
            ('user', models.OneToOneField(on_delete=models.CASCADE, to=settings.AUTH_USER_MODEL)),
        ]),
    ]
