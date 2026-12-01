from django.apps import AppConfig


class FlightsConfig(AppConfig):
    name = 'flights'

    def ready(self):

        import flights.lesson_lock
        import profile.signal_profile

        import flights.signal_stat
        import flights.signal_total
        import flights.signal_extra

        import flights.signal_error_flight

        import flights.signal_route_data

        import flights.signal_make_json_field
