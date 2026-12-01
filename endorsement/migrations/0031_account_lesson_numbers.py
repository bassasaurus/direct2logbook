from django.db import migrations, models


def number_lessons(apps, schema_editor):
    alias = schema_editor.connection.alias
    Endorsement = apps.get_model('signature', 'Endorsement')
    Sequence = apps.get_model('flights', 'LogbookSequence')
    counts = {}
    batch = []
    for item in Endorsement.objects.using(alias).select_related('flight').order_by('user_id', 'created_at', 'pk').iterator(chunk_size=1000):
        if item.kind == 'LES':
            counts[item.user_id] = counts.get(item.user_id, 0) + 1
            item.lesson_number = counts[item.user_id]
        if item.flight_id:
            item.flight_number = item.flight.logbook_number
        batch.append(item)
        if len(batch) == 1000:
            Endorsement.objects.using(alias).bulk_update(batch, ['lesson_number', 'flight_number'])
            batch = []
    if batch:
        Endorsement.objects.using(alias).bulk_update(batch, ['lesson_number', 'flight_number'])
    for owner, count in counts.items():
        Sequence.objects.using(alias).update_or_create(user_id=owner, defaults={'last_lesson_number': count})


class Migration(migrations.Migration):
    dependencies = [('signature', '0030_instructortestresult_first_attempt_and_more'), ('flights', '0100_account_flight_numbers')]
    operations = [
        migrations.AddField(model_name='endorsement', name='lesson_number', field=models.PositiveBigIntegerField(null=True, blank=True, editable=False)),
        migrations.AddField(model_name='endorsement', name='flight_number', field=models.PositiveBigIntegerField(null=True, blank=True, editable=False)),
        # Metadata backfill only; encrypted signed payloads and hashes stay intact.
        # This atomic migration holds the table lock until protection is restored.
        migrations.RunSQL('ALTER TABLE signature_endorsement DISABLE TRIGGER protect_signed_endorsement', migrations.RunSQL.noop),
        migrations.RunPython(number_lessons, migrations.RunPython.noop),
        migrations.RunSQL('ALTER TABLE signature_endorsement ENABLE TRIGGER protect_signed_endorsement', migrations.RunSQL.noop),
        migrations.AddConstraint(model_name='endorsement', constraint=models.UniqueConstraint(fields=['user', 'lesson_number'], name='lesson_user_number_unique')),
        migrations.AddConstraint(model_name='endorsement', constraint=models.CheckConstraint(condition=models.Q(kind='LES', lesson_number__gte=1, lesson_number__isnull=False) | (~models.Q(kind='LES') & models.Q(lesson_number__isnull=True)), name='lesson_number_required')),
    ]
