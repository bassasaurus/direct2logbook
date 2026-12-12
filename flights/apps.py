from django.apps import AppConfig


class FlightsConfig(AppConfig):
    name = 'flights'

    def ready(self):

        import flights.change_coordinator
        import flights.lesson_lock
        import profile.signal_profile
