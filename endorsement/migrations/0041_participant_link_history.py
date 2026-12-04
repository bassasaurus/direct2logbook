from django.db import migrations,models
from importlib import import_module


def guard(apps,schema_editor):
    if schema_editor.connection.vendor=='postgresql':
        schema_editor.execute("""
        CREATE OR REPLACE FUNCTION d2l_protect_signed_endorsement() RETURNS trigger AS $$
        BEGIN
          IF (to_jsonb(NEW) - ARRAY['flight_id','user_id','student_user_id','instructor_user_id','student_linked','instructor_linked']) IS DISTINCT FROM
             (to_jsonb(OLD) - ARRAY['flight_id','user_id','student_user_id','instructor_user_id','student_linked','instructor_linked'])
             OR (NEW.flight_id IS DISTINCT FROM OLD.flight_id AND NEW.flight_id IS NOT NULL)
             OR (NEW.user_id IS DISTINCT FROM OLD.user_id AND NEW.user_id IS NOT NULL)
             OR (NEW.student_user_id IS DISTINCT FROM OLD.student_user_id AND NEW.student_user_id IS NOT NULL AND (OLD.student_user_id IS NOT NULL OR OLD.student_linked))
             OR (NEW.instructor_user_id IS DISTINCT FROM OLD.instructor_user_id AND NEW.instructor_user_id IS NOT NULL AND (OLD.instructor_user_id IS NOT NULL OR OLD.instructor_linked))
             OR (OLD.student_linked AND NOT NEW.student_linked) OR (OLD.instructor_linked AND NOT NEW.instructor_linked) THEN
              RAISE EXCEPTION 'Signed endorsements cannot be updated; create a correction';
          END IF;
          RETURN NEW;
        END; $$ LANGUAGE plpgsql;
        """)


def backfill(apps,schema_editor):
    for name in ('Endorsement','EndorsementInvitation'):
        model=apps.get_model('signature',name)
        model.objects.filter(student_user__isnull=False).update(student_linked=True)
        model.objects.filter(instructor_user__isnull=False).update(instructor_linked=True)


def old_guard(apps,schema_editor):
    import_module('endorsement.migrations.0038_training_participants').shared_guard(apps,schema_editor)


class Migration(migrations.Migration):
    dependencies=[('signature','0040_training_notifications')]
    operations=[
        *[migrations.AddField(model_name=model,name=role+'_linked',field=models.BooleanField(default=False,editable=False))
          for model in ('endorsement','endorsementinvitation') for role in ('student','instructor')],
        migrations.RunPython(guard,old_guard),migrations.RunPython(backfill,migrations.RunPython.noop),
    ]
