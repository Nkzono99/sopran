from sopran.core.sources import register_source

from .mission import Geotail

register_source("geotail", "sopran.missions.geotail.mission:Geotail.from_view")

__all__ = ["Geotail"]
