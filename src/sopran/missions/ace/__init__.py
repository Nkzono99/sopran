from sopran.core.sources import register_source

from .mission import Ace

register_source("ace", "sopran.missions.ace.mission:Ace.from_view")

__all__ = ["Ace"]
