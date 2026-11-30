"""Keep custody enforcement atomic across web, sync, Admin and bulk updates."""
from django.db import migrations

# Only logged information: map caches, generated warnings and summary updates
# must not invalidate a signature. Compare values, not the act of saving.
LOGGED_FIELDS = (
    'user_id', 'date', 'aircraft_type_id', 'registration_id', 'route', 'launch_method',
    'duration', 'landings_day', 'landings_night', 'night', 'instrument',
    'simulated_instrument', 'cross_country', 'pilot_in_command', 'second_in_command',
    'instructor', 'dual', 'solo', 'remarks', 'simulator', 'device_type',
    'training_program', 'device_id', 'atd_type', 'instrument_credit_eligible',
    'hold', 'intercepting_tracking', 'night_full_stop_count', 'night_landings_full_stop',
    'operating_rule', 'legacy_operating_rules', 'route_airport_choices',
)


def install(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        raise RuntimeError('Signed lesson custody requires PostgreSQL.')
    fields = ','.join("'%s'" % name for name in LOGGED_FIELDS)
    schema_editor.execute("""
        CREATE FUNCTION d2l_invalidate_flight_lessons(flight_pk bigint) RETURNS void AS $$
        BEGIN
            -- Signing locks the same parent, serializing related-record edits.
            PERFORM id FROM flights_flight WHERE id=flight_pk FOR UPDATE;
            IF NOT FOUND THEN RETURN; END IF;
            WITH events AS (
                INSERT INTO signature_endorsementinvalidation (endorsement_id, actor_id, source, reason, created_at)
                SELECT e.id, e.user_id, 'flight_change',
                    'Linked flight record changed. A new instructor signature is required.', NOW()
                FROM signature_endorsement e
                WHERE e.flight_id=flight_pk AND e.kind='LES'
                  AND NOT EXISTS (SELECT 1 FROM signature_endorsement r WHERE r.supersedes_id=e.id)
                ON CONFLICT (endorsement_id) DO NOTHING RETURNING id
            )
            INSERT INTO signature_endorsementinvalidationdelivery
                (invalidation_id, recipient, attempts, failed)
            SELECT events.id, roles.recipient, 0, false
            FROM events CROSS JOIN (VALUES ('pilot'), ('instructor')) roles(recipient);
        END;
        $$ LANGUAGE plpgsql;

        CREATE FUNCTION d2l_flight_lesson_custody() RETURNS trigger AS $$
        BEGIN
            IF (SELECT jsonb_object_agg(key,value) FROM jsonb_each(to_jsonb(OLD)) WHERE key=ANY(ARRAY[FIELDS]))
               IS DISTINCT FROM
               (SELECT jsonb_object_agg(key,value) FROM jsonb_each(to_jsonb(NEW)) WHERE key=ANY(ARRAY[FIELDS])) THEN
                PERFORM d2l_invalidate_flight_lessons(NEW.id);
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER flight_lesson_custody AFTER UPDATE ON flights_flight
            FOR EACH ROW EXECUTE FUNCTION d2l_flight_lesson_custody();

        CREATE FUNCTION d2l_related_lesson_custody() RETURNS trigger AS $$
        DECLARE old_parent bigint; new_parent bigint; parent bigint;
        BEGIN
            IF TG_OP <> 'INSERT' THEN old_parent := OLD.flight_object_id; END IF;
            IF TG_OP <> 'DELETE' THEN new_parent := NEW.flight_object_id; END IF;
            IF TG_OP='UPDATE' AND (to_jsonb(OLD) - 'id') IS NOT DISTINCT FROM (to_jsonb(NEW) - 'id') THEN
                RETURN NULL;
            END IF;
            -- Empty inline formset holding rows carry no logged experience.
            IF TG_TABLE_NAME='flights_holding' THEN
                IF TG_OP='INSERT' AND NOT NEW.hold THEN RETURN NULL; END IF;
                IF TG_OP='DELETE' AND NOT OLD.hold THEN RETURN NULL; END IF;
                IF TG_OP='UPDATE' AND NOT OLD.hold AND NOT NEW.hold THEN RETURN NULL; END IF;
            END IF;
            FOR parent IN SELECT DISTINCT x FROM unnest(ARRAY[old_parent,new_parent]) x WHERE x IS NOT NULL ORDER BY x LOOP
                PERFORM d2l_invalidate_flight_lessons(parent);
            END LOOP;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER approach_lesson_custody AFTER INSERT OR UPDATE OR DELETE ON flights_approach
            FOR EACH ROW EXECUTE FUNCTION d2l_related_lesson_custody();
        CREATE TRIGGER holding_lesson_custody AFTER INSERT OR UPDATE OR DELETE ON flights_holding
            FOR EACH ROW EXECUTE FUNCTION d2l_related_lesson_custody();
    """.replace('FIELDS', fields))


def uninstall(apps, schema_editor):
    schema_editor.execute('''
        DROP TRIGGER IF EXISTS holding_lesson_custody ON flights_holding;
        DROP TRIGGER IF EXISTS approach_lesson_custody ON flights_approach;
        DROP TRIGGER IF EXISTS flight_lesson_custody ON flights_flight;
        DROP FUNCTION IF EXISTS d2l_related_lesson_custody();
        DROP FUNCTION IF EXISTS d2l_flight_lesson_custody();
        DROP FUNCTION IF EXISTS d2l_invalidate_flight_lessons(bigint);
    ''')


class Migration(migrations.Migration):
    dependencies = [
        ('signature', '0021_endorsementinvalidationdelivery'),
        ('flights', '0091_flight_legacy_operating_rules_flight_operating_rule_and_more'),
    ]
    operations = [migrations.RunPython(install, uninstall)]
