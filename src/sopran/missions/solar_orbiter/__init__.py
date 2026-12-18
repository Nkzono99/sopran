from sopran.core.sources import register_source

from .mission import SolarOrbiter

register_source("solar_orbiter", "sopran.missions.solar_orbiter.mission:SolarOrbiter.from_view")

__all__ = ["SolarOrbiter"]
