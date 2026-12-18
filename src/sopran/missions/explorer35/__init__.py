from sopran.core.sources import register_source

from .mission import Explorer35

register_source("explorer35", "sopran.missions.explorer35.mission:Explorer35.from_view")

__all__ = ["Explorer35"]
