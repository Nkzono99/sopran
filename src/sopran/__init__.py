"""Satellite Observation Package for Retrieval, Analysis, and Navigation."""

from typing import TYPE_CHECKING, Any

from sopran.bodies import Moon
from sopran.core import (
    AlignmentResult,
    ArchiveFiles,
    Availability,
    BackendError,
    ConfigError,
    Database,
    DatasetNotFoundError,
    DecodeError,
    Documented,
    DownloadError,
    EventCatalog,
    FeatureMatrix,
    FrameTransformError,
    GuidePage,
    InfoPage,
    InstrumentSchema,
    LoadPlan,
    MatchResult,
    MissingUnit,
    PipelineError,
    PlannedFile,
    PlotArtifact,
    PlotItem,
    PlotOverlay,
    PlotPlan,
    PlotResult,
    PlotStack,
    Positions,
    ProductRef,
    QuicklookResult,
    ResampleLikeMethod,
    SampleSpec,
    SampleTable,
    SchemaError,
    SopranArray,
    SopranError,
    SopranTables,
    Store,
    TimeBins,
    TimeRange,
    VariableSchema,
    View,
    ViewContext,
    ViewSelection,
    align,
    day,
    histogram,
    line,
    lines,
    load,
    match,
    month,
    period,
    rebin,
    register_source,
    resample_like,
    spectrogram,
    stack,
    time_bins,
    validate_schema,
    view,
    year,
)
from sopran.core.project import Project
from sopran.core.sources import source_names
from sopran.frames import FrameContext, FrameTransformPlan, normalize_frame
from sopran.maps import RasterLayer, RasterSpec, Region
from sopran.missions.ace import Ace
from sopran.missions.apollo import Apollo
from sopran.missions.artemis import Artemis
from sopran.missions.blue_ghost import BlueGhost
from sopran.missions.chandrayaan1 import Chandrayaan1
from sopran.missions.chandrayaan3 import Chandrayaan3
from sopran.missions.dscovr import Dscovr
from sopran.missions.explorer35 import Explorer35
from sopran.missions.geotail import Geotail
from sopran.missions.im1 import Im1
from sopran.missions.imp8 import Imp8
from sopran.missions.kaguya import Kaguya
from sopran.missions.ladee import Ladee
from sopran.missions.lunar_prospector import LunarProspector
from sopran.missions.maven import Maven
from sopran.missions.mms import Mms
from sopran.missions.omni import Omni
from sopran.missions.psp import Psp
from sopran.missions.solar_orbiter import SolarOrbiter
from sopran.missions.themis import Themis
from sopran.missions.wind import Wind

from . import config as config

if TYPE_CHECKING:
    from . import experimental as experimental

    ace: Ace
    artemis: Artemis
    themis: Themis
    apollo: Apollo
    blue_ghost: BlueGhost
    chandrayaan1: Chandrayaan1
    chandrayaan3: Chandrayaan3
    dscovr: Dscovr
    explorer35: Explorer35
    geotail: Geotail
    imp8: Imp8
    im1: Im1
    kaguya: Kaguya
    ladee: Ladee
    lunar_prospector: LunarProspector
    maven: Maven
    mms: Mms
    moon: Moon
    omni: Omni
    psp: Psp
    solar_orbiter: SolarOrbiter
    wind: Wind

__version__ = "0.0.0"


def __getattr__(name: str) -> Any:
    if name == "experimental":
        from importlib import import_module

        return import_module("sopran.experimental")
    if name in {"builtin_schemas", "schema_reference_markdown"}:
        from importlib import import_module

        return getattr(import_module("sopran.schema_docs"), name)
    if name in source_names():
        # A fresh default view per access, so config changes apply immediately.
        return Project.default().view().source(name)
    raise AttributeError(f"module 'sopran' has no attribute {name!r}")


def __dir__() -> list[str]:
    public = {name for name in globals() if not name.startswith("_")} - {"Any", "TYPE_CHECKING"}
    return sorted({*public, *__all__, "experimental", *source_names()})


__all__ = [
    "ArchiveFiles",
    "Documented",
    "GuidePage",
    "InfoPage",
    "AlignmentResult",
    "Availability",
    "LoadPlan",
    "MatchResult",
    "MissingUnit",
    "PlannedFile",
    "Positions",
    "SopranTables",
    "match",
    "Ace",
    "ace",
    "BlueGhost",
    "Chandrayaan1",
    "Chandrayaan3",
    "Artemis",
    "Themis",
    "Apollo",
    "BackendError",
    "ConfigError",
    "config",
    "Database",
    "DatasetNotFoundError",
    "DecodeError",
    "DownloadError",
    "EventCatalog",
    "FrameTransformError",
    "FrameContext",
    "FrameTransformPlan",
    "FeatureMatrix",
    "InstrumentSchema",
    "Kaguya",
    "artemis",
    "themis",
    "apollo",
    "blue_ghost",
    "chandrayaan1",
    "chandrayaan3",
    "Im1",
    "im1",
    "kaguya",
    "Ladee",
    "ladee",
    "lunar_prospector",
    "LunarProspector",
    "Maven",
    "maven",
    "Mms",
    "mms",
    "moon",
    "Moon",
    "Omni",
    "Psp",
    "psp",
    "SolarOrbiter",
    "solar_orbiter",
    "omni",
    "Wind",
    "wind",
    "Dscovr",
    "dscovr",
    "Explorer35",
    "explorer35",
    "Geotail",
    "geotail",
    "Imp8",
    "imp8",
    "PlotArtifact",
    "PlotItem",
    "PlotOverlay",
    "PlotPlan",
    "PlotResult",
    "PlotStack",
    "Project",
    "PipelineError",
    "ProductRef",
    "QuicklookResult",
    "RasterLayer",
    "RasterSpec",
    "Region",
    "ResampleLikeMethod",
    "SampleSpec",
    "SampleTable",
    "SchemaError",
    "SopranArray",
    "SopranError",
    "Store",
    "TimeRange",
    "TimeBins",
    "VariableSchema",
    "View",
    "ViewContext",
    "ViewSelection",
    "__version__",
    "align",
    "builtin_schemas",
    "day",
    "histogram",
    "line",
    "lines",
    "load",
    "month",
    "normalize_frame",
    "period",
    "rebin",
    "register_source",
    "resample_like",
    "schema_reference_markdown",
    "spectrogram",
    "stack",
    "time_bins",
    "validate_schema",
    "view",
    "year",
]
