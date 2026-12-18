from sopran.core.sources import register_source

from .mission import Maven

register_source("maven", "sopran.missions.maven.mission:Maven.from_view")

__all__ = ["Maven"]
