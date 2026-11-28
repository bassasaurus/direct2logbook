from django.db import migrations


def protect(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute('''
            CREATE FUNCTION d2l_protect_signed_endorsement() RETURNS trigger AS $$
            BEGIN
                IF (to_jsonb(NEW) - 'flight_id') IS DISTINCT FROM (to_jsonb(OLD) - 'flight_id')
                   OR (NEW.flight_id IS DISTINCT FROM OLD.flight_id AND NEW.flight_id IS NOT NULL) THEN
                    RAISE EXCEPTION 'Signed endorsements cannot be updated; create a correction';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER protect_signed_endorsement BEFORE UPDATE ON signature_endorsement
                FOR EACH ROW EXECUTE FUNCTION d2l_protect_signed_endorsement();
        ''')


def unprotect(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute('DROP TRIGGER IF EXISTS protect_signed_endorsement ON signature_endorsement; DROP FUNCTION IF EXISTS d2l_protect_signed_endorsement();')


class Migration(migrations.Migration):
    dependencies = [('signature', '0011_endorsementinvitation')]
    operations = [migrations.RunPython(protect, unprotect)]
