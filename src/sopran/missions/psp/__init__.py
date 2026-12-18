from sopran.core.sources import register_source

from .mission import Psp

register_source("psp", "sopran.missions.psp.mission:Psp.from_view")

__all__ = ["Psp"]
