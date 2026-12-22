from sopran.core.sources import register_source

from .mission import Mms

register_source("mms", "sopran.missions.mms.mission:Mms.from_view")

__all__ = ["Mms"]
