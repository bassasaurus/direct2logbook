"""Keep lesson custody events without scheduling signatory email copies."""
from django.db import migrations

PREFIX = '''
CREATE OR REPLACE FUNCTION d2l_invalidate_flight_lessons(flight_pk bigint) RETURNS void AS $$
BEGIN
    PERFORM id FROM flights_flight WHERE id=flight_pk FOR UPDATE;
    IF NOT FOUND THEN RETURN; END IF;
'''
INSERT = '''
    INSERT INTO signature_endorsementinvalidation (endorsement_id, actor_id, source, reason, created_at)
    SELECT e.id, e.user_id, 'flight_change',
        'Linked flight record changed. A new instructor signature is required.', NOW()
    FROM signature_endorsement e
    WHERE e.flight_id=flight_pk AND e.kind='LES'
      AND NOT EXISTS (SELECT 1 FROM signature_endorsement r WHERE r.supersedes_id=e.id)
    ON CONFLICT (endorsement_id) DO NOTHING
'''
SUFFIX = 'END; $$ LANGUAGE plpgsql;'
FORWARD = PREFIX + INSERT + ';\n' + SUFFIX
REVERSE = PREFIX + 'WITH events AS (' + INSERT + ''' RETURNING id)
    INSERT INTO signature_endorsementinvalidationdelivery (invalidation_id, recipient, attempts, failed)
    SELECT events.id, roles.recipient, 0, false
    FROM events CROSS JOIN (VALUES ('pilot'), ('instructor')) roles(recipient);
''' + SUFFIX


def cancel_pending_lesson_emails(apps, schema_editor):
    alias = schema_editor.connection.alias
    apps.get_model('signature', 'EndorsementDelivery').objects.using(alias).filter(
        endorsement__kind='LES', sent_at__isnull=True).delete()
    apps.get_model('signature', 'EndorsementInvalidationDelivery').objects.using(alias).filter(
        invalidation__endorsement__kind='LES', sent_at__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [('signature', '0025_endorsementlifecycle_expires_at_and_more')]
    operations = [migrations.RunSQL(FORWARD, REVERSE),
                  migrations.RunPython(cancel_pending_lesson_emails, migrations.RunPython.noop)]
