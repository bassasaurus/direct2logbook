"""Compatibility imports for the public CSV task and confirmation API."""
from .orchestration.execution import csv_import, confirm_csv_import, _save_flights
from .orchestration.notifications import email_confirmation, _notify_import_complete

def save_route_data(user, route):
    from flights.airport_resolution import resolve_route, map_values
    return map_values(resolve_route(route))['route_data']


__all__ = ['csv_import', 'confirm_csv_import', 'save_route_data', 'email_confirmation']
