from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from api.beta_emails import confirm_publication
from api.models import AndroidBetaPublication


class Command(BaseCommand):
    help = 'Confirm an available Google Play beta and queue tester download emails once.'

    def add_arguments(self, parser):
        parser.add_argument('--track', choices=['internal', 'closed'], required=True)
        parser.add_argument('--app-version', dest='app_version', required=True)
        parser.add_argument('--build', type=int, required=True)
        parser.add_argument('--download-url', required=True)
        parser.add_argument('--confirmed-published', action='store_true')

    def handle(self, *args, **options):
        if not options['confirmed_published']:
            raise CommandError('Verify that Play shows this build available to testers, then pass --confirmed-published.')
        values = {key: options[key] for key in ('track', 'build', 'download_url')}
        values['version'] = options['app_version']
        candidate = AndroidBetaPublication(**values)
        try:
            candidate.clean()
            publication, _ = AndroidBetaPublication.objects.get_or_create(
                track=candidate.track, build=candidate.build,
                defaults={'version': candidate.version, 'download_url': candidate.download_url})
            if publication.version != candidate.version or publication.download_url != candidate.download_url:
                raise CommandError('This track/build already has different release details. Review it in Admin.')
            count = confirm_publication(publication.pk)
        except ValidationError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(self.style.SUCCESS(f'{publication}: {count} tester email(s) queued.'))
