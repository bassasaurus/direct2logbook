from importlib import import_module
from django.db import migrations


def install(apps, schema_editor):
    original = import_module('endorsement.migrations.0022_signed_lesson_flight_custody')
    fields = ','.join("'%s'" % name for name in original.LOGGED_FIELDS)
    schema_editor.execute('''
CREATE FUNCTION d2l_assert_flight_unlocked(flight_pk bigint) RETURNS void AS $$
BEGIN
    PERFORM id FROM flights_flight WHERE id=flight_pk FOR UPDATE;
    IF EXISTS (SELECT 1 FROM signature_endorsement e WHERE e.flight_id=flight_pk AND e.kind='LES'
      AND NOT EXISTS (SELECT 1 FROM signature_endorsementinvalidation i WHERE i.endorsement_id=e.id)
      AND NOT EXISTS (SELECT 1 FROM signature_endorsement r WHERE r.supersedes_id=e.id)) THEN
        RAISE EXCEPTION 'This flight has a signed lesson and cannot be edited.'
          USING ERRCODE='23514', CONSTRAINT='flight_signed_lesson_locked';
    END IF;
END; $$ LANGUAGE plpgsql;
CREATE OR REPLACE FUNCTION d2l_flight_lesson_custody() RETURNS trigger AS $$
BEGIN
    IF OLD.logbook_number IS DISTINCT FROM NEW.logbook_number OR OLD.user_id IS DISTINCT FROM NEW.user_id THEN
        RAISE EXCEPTION 'Flight indexes and owners cannot be changed.' USING ERRCODE='23514';
    END IF;
    IF (SELECT jsonb_object_agg(key,value) FROM jsonb_each(to_jsonb(OLD)) WHERE key=ANY(ARRAY[FIELDS]))
      IS DISTINCT FROM
       (SELECT jsonb_object_agg(key,value) FROM jsonb_each(to_jsonb(NEW)) WHERE key=ANY(ARRAY[FIELDS])) THEN
        PERFORM d2l_assert_flight_unlocked(NEW.id);
    END IF;
    RETURN NEW;
END; $$ LANGUAGE plpgsql;
'''.replace('FIELDS', fields))
    # Retain the existing related-row/no-op rules; replace auto-invalidation with refusal.
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('d2l_related_lesson_custody()'::regprocedure)")
        definition = cursor.fetchone()[0]
    schema_editor.execute(definition.replace('d2l_invalidate_flight_lessons(parent)', 'd2l_assert_flight_unlocked(parent)'))


def uninstall(apps, schema_editor):
    original = import_module('endorsement.migrations.0022_signed_lesson_flight_custody')
    original.uninstall(apps, schema_editor)
    original.install(apps, schema_editor)
    schema_editor.execute(import_module('endorsement.migrations.0026_lesson_records_without_email_delivery').FORWARD)
    schema_editor.execute('DROP FUNCTION d2l_assert_flight_unlocked(bigint)')


class Migration(migrations.Migration):
    dependencies = [('signature', '0031_account_lesson_numbers')]
    operations = [migrations.RunPython(install, uninstall)]
