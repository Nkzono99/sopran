from sopran.core.sources import register_source

from .mission import Wind

register_source("wind", "sopran.missions.wind.mission:Wind.from_view")

__all__ = ["Wind"]
