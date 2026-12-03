"""Blue Ghost Mission 1 data source."""

from sopran.core.sources import register_source

from .mission import BlueGhost

register_source("blue_ghost", "sopran.missions.blue_ghost:BlueGhost.from_view")

__all__ = ["BlueGhost"]
