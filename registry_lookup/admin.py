from django.contrib import admin
from operations.admin_utils import ReadOnlyRecordAdmin
from .models import AircraftRegistryEntry, AircraftTypeDesignator


@admin.register(AircraftRegistryEntry)
class AircraftRegistryEntryAdmin(ReadOnlyRecordAdmin):
    list_display = ('registration', 'icao_designator', 'manufacturer', 'model', 'status', 'source', 'source_updated_at', 'downloaded_at')
    search_fields = ('=registration', '=icao_designator', 'manufacturer', 'model', 'serial_number')
    list_filter = ('status', 'source')
    show_full_result_count = False


@admin.register(AircraftTypeDesignator)
class AircraftTypeDesignatorAdmin(ReadOnlyRecordAdmin):
    list_display = ('designator', 'source_order', 'source_effective_on', 'downloaded_at')
    search_fields = ('designator',)
