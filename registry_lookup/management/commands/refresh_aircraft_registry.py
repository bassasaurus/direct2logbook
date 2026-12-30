import logging
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from registry_lookup.models import AircraftRegistryEntry
from registry_lookup.services import RegistrySourcesUnavailable, last_checked, record_checked, refresh_lock, refresh_registry, report_registry_warning, scheduled_due


class Command(BaseCommand):
    help = 'Refresh the FAA aircraft reference cache, retaining the last complete snapshot on failure.'

    def add_arguments(self, parser):
        parser.add_argument('--file', type=Path, help='Import an official, manually downloaded FAA ZIP.')
        parser.add_argument('--types-file', type=Path, help='Use a locally downloaded FAA type-designator order PDF.')
        parser.add_argument('--scheduled', action='store_true', help='Run at 01:30 America/Chicago, with half-hour retries until 05:30.')

    def handle(self, *args, **options):
        now = timezone.now()
        with refresh_lock() as acquired:
            if not acquired:
                self.stdout.write('Another registry refresh is running.')
                return ''
            latest = AircraftRegistryEntry.objects.order_by('-downloaded_at').first()
            if options['scheduled'] and not scheduled_due(now, last_checked(latest)):
                return ''
            try:
                counts = refresh_registry(options['file'], now, type_file=options['types_file'])
            except Exception as error:
                logger = logging.getLogger('django.operations.registry')
                if isinstance(error, RegistrySourcesUnavailable):
                    report_registry_warning(error.__cause__)
                    # ERROR logs also create Sentry events. Keep the traceback local.
                    logger.warning('Both registry sources failed; previous snapshot retained.', exc_info=True)
                else:
                    logger.exception('Registry refresh failed; previous snapshot retained.')
                raise CommandError(f'Registry refresh failed; previous snapshot retained: {error}') from error
            try:
                record_checked(now, catalog_checked=counts.get('catalog_checked', False))
            except OSError:
                logging.getLogger('django.operations.registry').warning('Registry data is ready, but the last-check file could not be saved.')
            self.stdout.write(self.style.SUCCESS('Registry snapshot unchanged; checked successfully.' if counts.get('unchanged') else
                f'Registry refreshed: {counts["current"]:,} current; {counts["deregistered"]:,} deregistered.'))
