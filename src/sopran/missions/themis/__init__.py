from sopran.core.sources import register_source
from sopran.missions.themis.mission import Themis

register_source("themis", "sopran.missions.themis.mission:Themis.from_view")

__all__ = ["Themis"]
