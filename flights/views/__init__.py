"""Stable public view imports; implementations are grouped by responsibility."""
from accounts.views import LoginRequiredMixin
from django.db.models import CharField
from django.db.models.functions import Length
from .common import (
    OwnObjectMixin,
    UserOwnedFormViewMixin,
    RelatedRecordModalMixin,
    ProtectedReferenceDeleteView,
)
from .lookups import (
    geoJSON_airports_view,
    geoJSON_routes_view,
    AircraftAutocomplete,
    TailNumberAutocomplete,
    RouteAirportCheck,
)
from .routes import (
    FlightArchive,
    FlightArchiveYear,
    FlightArchiveMonth,
    FlightArchiveDay,
)
from .logbook import RemarksList, FlightList
from .records import (
    FlightCreate,
    FlightUpdate,
    FlightDetail,
    ConfirmFlightAirports,
    FlightDelete,
)
from .aircraft import (
    AircraftCreate,
    AircraftUpdate,
    AircraftDetail,
    AircraftDelete,
)
from .tailnumbers import (
    TailNumberList,
    TailNumberCreate,
    TailNumberUpdate,
    TailNumberDetail,
    TailNumberDelete,
)
from .previous_totals import (
    ImportedListView,
    PreviousAircraftTotalsWriteMixin,
    ImportedCreateView,
    ImportedUpdateView,
    ImportedDetailView,
    ImportedDeleteView,
)

CharField.register_lookup(Length, 'length')

__all__ = [
    'OwnObjectMixin',
    'geoJSON_airports_view',
    'geoJSON_routes_view',
    'AircraftAutocomplete',
    'TailNumberAutocomplete',
    'RouteAirportCheck',
    'FlightArchive',
    'FlightArchiveYear',
    'FlightArchiveMonth',
    'FlightArchiveDay',
    'RemarksList',
    'FlightList',
    'UserOwnedFormViewMixin',
    'FlightCreate',
    'FlightUpdate',
    'FlightDetail',
    'ConfirmFlightAirports',
    'FlightDelete',
    'RelatedRecordModalMixin',
    'AircraftCreate',
    'AircraftUpdate',
    'AircraftDetail',
    'ProtectedReferenceDeleteView',
    'AircraftDelete',
    'TailNumberList',
    'TailNumberCreate',
    'TailNumberUpdate',
    'TailNumberDetail',
    'TailNumberDelete',
    'ImportedListView',
    'PreviousAircraftTotalsWriteMixin',
    'ImportedCreateView',
    'ImportedUpdateView',
    'ImportedDetailView',
    'ImportedDeleteView',
    'LoginRequiredMixin',
]
