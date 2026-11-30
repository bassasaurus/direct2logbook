from django.apps import AppConfig


class EndorsementConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'endorsement'
    label = 'signature'  # Preserve deployed migrations, table names, and permissions.
    verbose_name = 'Endorsements'
