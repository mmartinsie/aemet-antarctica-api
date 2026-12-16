"""The two Spanish Antarctic stations available in AEMET OpenData."""

from enum import StrEnum
from zoneinfo import ZoneInfo

# Both stations are in the South Shetland Islands. The local time used in the area is
# Chilean Antarctic time: UTC-03:00 all year, with no daylight saving time since 2016.
# IANA calls this zone "Antarctica/Palmer". It decides where a station's day and month
# start when we aggregate (requirement 5e).
SOUTH_SHETLANDS_TZ = ZoneInfo("Antarctica/Palmer")


class Station(StrEnum):
    """Stations the user can select (requirement 5d).

    The value is a readable slug for the API. `aemet_id` is the WMO id that AEMET uses,
    confirmed with real calls (89064 -> "JCI Estacion meteorologica",
    89070 -> "GdC Estacion meteorologica").
    """

    JUAN_CARLOS_I = "juan_carlos_i"
    GABRIEL_DE_CASTILLA = "gabriel_de_castilla"

    @property
    def aemet_id(self) -> str:
        return {Station.JUAN_CARLOS_I: "89064", Station.GABRIEL_DE_CASTILLA: "89070"}[self]

    @property
    def display_name(self) -> str:
        return {
            Station.JUAN_CARLOS_I: "Meteo Station Juan Carlos I",
            Station.GABRIEL_DE_CASTILLA: "Meteo Station Gabriel de Castilla",
        }[self]

    @property
    def timezone(self) -> ZoneInfo:
        return SOUTH_SHETLANDS_TZ
