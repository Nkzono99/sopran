"""Chandrayaan-1 data source."""

from sopran.core.sources import register_source

from .mission import Chandrayaan1

register_source("chandrayaan1", "sopran.missions.chandrayaan1:Chandrayaan1.from_view")

__all__ = ["Chandrayaan1"]
