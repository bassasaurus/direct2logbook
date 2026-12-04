from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def backfill(apps,schema_editor):
    for name in ('Endorsement','EndorsementInvitation'):
        model=apps.get_model('signature',name)
        model.objects.filter(issuing_instructor=False).update(student_user_id=models.F('user_id'))
        model.objects.filter(issuing_instructor=True).update(instructor_user_id=models.F('user_id'))
        if name=='Endorsement': model.objects.update(encryption_owner_id=models.F('user_id'))


def pause_guard(apps,schema_editor):
    if schema_editor.connection.vendor=='postgresql':
        schema_editor.execute('ALTER TABLE signature_endorsement DISABLE TRIGGER protect_signed_endorsement')


def shared_guard(apps,schema_editor):
    if schema_editor.connection.vendor=='postgresql':
        # Backfilling participant FKs queues deferred checks on existing signed rows.
        # Flush them before ALTER TABLE re-enables the immutable-record trigger.
        schema_editor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        schema_editor.execute("""
        CREATE OR REPLACE FUNCTION d2l_protect_signed_endorsement() RETURNS trigger AS $$
        BEGIN
            IF (to_jsonb(NEW) - ARRAY['flight_id','user_id','student_user_id','instructor_user_id']) IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY['flight_id','user_id','student_user_id','instructor_user_id'])
               OR (NEW.flight_id IS DISTINCT FROM OLD.flight_id AND NEW.flight_id IS NOT NULL)
               OR (NEW.user_id IS DISTINCT FROM OLD.user_id AND NEW.user_id IS NOT NULL)
               OR (NEW.student_user_id IS DISTINCT FROM OLD.student_user_id AND NEW.student_user_id IS NOT NULL AND OLD.student_user_id IS NOT NULL)
               OR (NEW.instructor_user_id IS DISTINCT FROM OLD.instructor_user_id AND NEW.instructor_user_id IS NOT NULL AND OLD.instructor_user_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Signed endorsements cannot be updated; create a correction';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        ALTER TABLE signature_endorsement ENABLE TRIGGER protect_signed_endorsement;
        """)


def old_guard(apps,schema_editor):
    if schema_editor.connection.vendor=='postgresql':
        schema_editor.execute("""
        CREATE OR REPLACE FUNCTION d2l_protect_signed_endorsement() RETURNS trigger AS $$
        BEGIN
            IF (to_jsonb(NEW) - 'flight_id') IS DISTINCT FROM (to_jsonb(OLD) - 'flight_id')
               OR (NEW.flight_id IS DISTINCT FROM OLD.flight_id AND NEW.flight_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Signed endorsements cannot be updated; create a correction';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """)


class Migration(migrations.Migration):
    dependencies=[('signature','0037_ground_training'),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[
        migrations.AddField(model_name='endorsement',name='encryption_owner_id',field=models.PositiveBigIntegerField(null=True,editable=False)),
        migrations.AddField(model_name='endorsement',name='student_user',field=models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=django.db.models.deletion.SET_NULL,null=True,blank=True,editable=False,related_name='received_training_records')),
        migrations.AddField(model_name='endorsement',name='instructor_user',field=models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=django.db.models.deletion.SET_NULL,null=True,blank=True,editable=False,related_name='issued_training_records')),
        migrations.AddField(model_name='endorsementinvitation',name='student_user',field=models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=django.db.models.deletion.SET_NULL,null=True,blank=True,editable=False,related_name='received_training_invitations')),
        migrations.AddField(model_name='endorsementinvitation',name='instructor_user',field=models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=django.db.models.deletion.SET_NULL,null=True,blank=True,editable=False,related_name='issued_training_invitations')),
        migrations.RunPython(pause_guard,migrations.RunPython.noop),
        migrations.RunPython(backfill,migrations.RunPython.noop),
        migrations.RunPython(shared_guard,old_guard),
        migrations.AlterField(model_name='endorsement',name='encryption_owner_id',field=models.PositiveBigIntegerField(editable=False)),
        migrations.AlterField(model_name='endorsement',name='user',field=models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=django.db.models.deletion.SET_NULL,null=True,blank=True)),
    ]
