from sopran.core.alignment import (
    AlignmentResult,
    FeatureMatrix,
    SampleSpec,
    SampleTable,
    TimeBins,
    align,
    time_bins,
)
from sopran.core.archive import ArchiveFiles
from sopran.core.availability import Availability, MissingUnit
from sopran.core.data import SopranArray, rebin
from sopran.core.database import Database, ProductRef
from sopran.core.errors import (
    BackendError,
    ConfigError,
    DatasetNotFoundError,
    DecodeError,
    DownloadError,
    FrameTransformError,
    PipelineError,
    SchemaError,
    SopranError,
)
from sopran.core.events import EventCatalog
from sopran.core.loaders import load
from sopran.core.matching import MatchResult, match
from sopran.core.pages import Documented, GuidePage, InfoPage
from sopran.core.pipeline import Pipeline, PipelinePlan, PipelineResult, PipelineStage
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.plotting import (
    PlotArtifact,
    PlotItem,
    PlotOverlay,
    PlotPlan,
    PlotResult,
    PlotStack,
    QuicklookResult,
    histogram,
    line,
    lines,
    spectrogram,
    stack,
)
from sopran.core.positions import Positions
from sopran.core.resampling import ResampleLikeMethod, resample_like
from sopran.core.schema import InstrumentSchema, VariableSchema, validate_schema
from sopran.core.sources import register_source
from sopran.core.store import Store
from sopran.core.tables import SopranTables
from sopran.core.time import TimeRange, day, month, period, year
from sopran.core.view import View, ViewContext, ViewSelection, view

__all__ = [
    "ArchiveFiles",
    "Documented",
    "GuidePage",
    "InfoPage",
    "AlignmentResult",
    "Availability",
    "BackendError",
    "ConfigError",
    "Database",
    "DatasetNotFoundError",
    "DecodeError",
    "DownloadError",
    "FrameTransformError",
    "FeatureMatrix",
    "EventCatalog",
    "InstrumentSchema",
    "LoadPlan",
    "MatchResult",
    "MissingUnit",
    "Pipeline",
    "PipelineError",
    "PipelinePlan",
    "PipelineResult",
    "PipelineStage",
    "PlannedFile",
    "PlotArtifact",
    "PlotItem",
    "PlotOverlay",
    "PlotPlan",
    "PlotResult",
    "PlotStack",
    "Positions",
    "QuicklookResult",
    "ResampleLikeMethod",
    "SampleSpec",
    "SampleTable",
    "SopranArray",
    "SopranTables",
    "Store",
    "ProductRef",
    "SchemaError",
    "SopranError",
    "TimeRange",
    "TimeBins",
    "VariableSchema",
    "View",
    "ViewContext",
    "ViewSelection",
    "align",
    "day",
    "load",
    "line",
    "match",
    "histogram",
    "lines",
    "month",
    "period",
    "rebin",
    "register_source",
    "resample_like",
    "spectrogram",
    "stack",
    "time_bins",
    "validate_schema",
    "view",
    "year",
]
