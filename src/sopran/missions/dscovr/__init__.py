from sopran.core.sources import register_source

from .mission import Dscovr

register_source("dscovr", "sopran.missions.dscovr.mission:Dscovr.from_view")

__all__ = ["Dscovr"]
