from sopran.core.sources import register_source

from .mission import Imp8

register_source("imp8", "sopran.missions.imp8.mission:Imp8.from_view")

__all__ = ["Imp8"]
