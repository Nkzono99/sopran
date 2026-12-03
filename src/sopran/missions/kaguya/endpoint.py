"""Shared parts of the KAGUYA instruments and their variable endpoints.

An instrument (``kg.esa1``, ``kg.lmag``, ``kg.lrs``) lists the retrieval units of a
request (daily or two-hourly files), plans them without network access and
retrieves them through :class:`~sopran.missions.kaguya.archive.KaguyaArchive`. A
variable endpoint (``kg.esa1.counts``) loads one variable as a
:class:`~sopran.core.data.SopranArray` with its :class:`~sopran.core.availability.Availability`.
"""

from __future__ import annotations

from inspect import signature
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from sopran.core.availability import Availability, MissingMode, validate_missing_mode
from sopran.core.config import DownloadMode
from sopran.core.coverage import (
    coverage_bins,
    coverage_dataset_id,
    coverage_frame_from_xarray,
    coverage_schema,
    coverage_variant,
    coverage_variant_id,
    read_cached_coverage_frame,
    validate_coverage_freq,
)
from sopran.core.pages import GuidePage, InfoPage
from sopran.core.pipeline import Pipeline, PipelineBackend
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.schema import VariableSchema
from sopran.core.time import TimeRange
from sopran.missions.kaguya.archive import (
    Retrieval,
    RetrievalUnit,
    plan_units,
    retrieve,
)
from sopran.missions.kaguya.cache import CacheMode, validate_cache_mode
from sopran.missions.kaguya.guides import example_page

if TYPE_CHECKING:
    import polars as pl

    from sopran.core.data import SopranArray
    from sopran.core.plotting import PlotItem, PlotResult
    from sopran.missions.kaguya.mission import Kaguya


class KaguyaInstrument:
    """An instrument whose files are retrieved in units (one file per day or per 2 h)."""

    def __init__(self, mission: Kaguya, name: str) -> None:
        self.mission = mission
        self.name = name

    @property
    def dataset_id(self) -> str:
        return f"kaguya.{self.name.lower()}"

    def retrieval_units(self, time: TimeRange) -> tuple[RetrievalUnit, ...]:
        raise NotImplementedError

    def provider_paths(self, time: TimeRange) -> list[str]:
        """Archive paths of every candidate file of ``time``, as listed on DARTS."""

        return [path for unit in self.retrieval_units(time) for path in unit.candidates]

    def planned_files(self, time: TimeRange) -> tuple[PlannedFile, ...]:
        return plan_units(self.mission.archive, self.retrieval_units(time))

    def retrieve(self, time: TimeRange, *, download: DownloadMode | None = None) -> Retrieval:
        """Local files of ``time``, retrieved per ``download``, and the units without one."""

        return retrieve(
            self.mission.archive,
            time,
            self.retrieval_units(time),
            download=self.mission.download_mode(download),
        )

    def pipeline_backend(self) -> PipelineBackend | None:
        """Pipeline backend of this instrument; ``None`` when it has none."""

        return None

    def guide(self, *, language: str = "ja") -> GuidePage:
        raise NotImplementedError

    def help(self, *, language: str = "ja") -> GuidePage:
        return self.guide(language=language)

    def load(self, time: TimeRange | None = None, **kwargs: Any) -> Any:
        raise NotImplementedError


class VariableEndpoint:
    """One variable of an instrument: ``kg.lmag.magnetic_field``, ``kg.esa1.counts``."""

    def __init__(
        self,
        instrument: KaguyaInstrument,
        schema: VariableSchema,
        *,
        dataset_id: str,
    ) -> None:
        self.instrument = instrument
        self._schema = schema
        self.dataset_id = dataset_id
        self.name = schema.name

    @property
    def label(self) -> str:
        return f"Kaguya.{self.instrument.name}.{self.name}"

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"KAGUYA.{self.instrument.name}.{self.name}",
            lines=(
                f"description: {self._schema.description}",
                f"dims: {self._schema.dims}",
                f"units: {self._schema.units}",
                f"aliases: {', '.join(self._schema.aliases) or 'none'}",
                f"example: {endpoint_path(self)}.load(time)",
            ),
        )

    def schema(self) -> VariableSchema:
        return self._schema

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.instrument.guide(language=language)

    def help(self, *, language: str = "ja") -> GuidePage:
        return self.guide(language=language)

    def example(self) -> GuidePage:
        path = endpoint_path(self)
        return example_page(
            f"KAGUYA {self.instrument.name} {self.name} Example",
            f"""
import sopran as spn

kg = spn.Kaguya()
time = spn.day("2008-01-01")

{self.name} = {path}.load(time)

{_endpoint_plot_example(self)}
stack = spn.stack(item)
plot_result = stack.plot()
fig = plot_result.fig
""",
        )

    def provider_paths(self, time: TimeRange) -> list[str]:
        return self.instrument.provider_paths(time)

    def plan(self, time: TimeRange | None = None) -> LoadPlan:
        """Files a ``load()`` over ``time`` reads; checks the local filesystem only."""

        time = bound_time(self.instrument.mission, time, self.label)
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=time,
            files=self._planned_files(time),
            parameters=self._plan_parameters(),
            download=self.instrument.mission.download,
        )

    def _planned_files(self, time: TimeRange) -> tuple[PlannedFile, ...]:
        return self.instrument.planned_files(time)

    def _plan_parameters(self) -> dict[str, Any]:
        version = getattr(self.instrument, "version", None)
        return {} if version is None else {"product_version": str(version)}

    def pipeline(self, time: TimeRange | None = None) -> Pipeline:
        time = bound_time(self.instrument.mission, time, self.label)
        return Pipeline(
            source=self.dataset_id,
            time=time,
            backend=self.instrument.pipeline_backend(),
            default_variable=self.name,
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranArray:
        """Load the variable over ``time``; ``missing`` says what to do about absent files."""

        time = bound_time(self.instrument.mission, time, self.label)
        validate_missing_mode(missing)
        data = self.instrument.load(time, download=download, missing="empty")
        return report_array(getattr(data, self.name), missing, label=self.dataset_id)

    def coverage(
        self,
        time: TimeRange | None = None,
        *,
        freq: Literal["day", "month"] = "day",
        cache: CacheMode = "use",
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
        dataset_id: str | None = None,
        layer: str = "features",
    ) -> pl.DataFrame:
        """Finite samples and available files per day or month, cached in the Store."""

        return self._coverage(
            time,
            freq=freq,
            cache=cache,
            dataset_id=dataset_id,
            layer=layer,
            settings=self._coverage_settings(),
            load=lambda period: self.load(period, download=download, missing=missing),
        )

    def _coverage_settings(self) -> dict[str, Any]:
        """Settings that change the coverage counts: source product and its version."""

        settings: dict[str, Any] = {
            "source_dataset": self.dataset_id,
            "metric": "finite_sample_count",
        }
        version = getattr(self.instrument, "version", None)
        if version is not None:
            settings["product_version"] = str(version)
        return settings

    def _coverage(
        self,
        time: TimeRange | None,
        *,
        freq: Literal["day", "month"],
        cache: CacheMode,
        dataset_id: str | None,
        layer: str,
        settings: dict[str, Any],
        load: Any,
    ) -> pl.DataFrame:
        time = bound_time(self.instrument.mission, time, self.label)
        validate_coverage_freq(freq)
        validate_cache_mode(cache)
        store = self.instrument.mission.store
        resolved_dataset_id = dataset_id or coverage_dataset_id(self.dataset_id)
        variant = coverage_variant(freq, settings)
        variant_id = coverage_variant_id(freq, settings)
        bins = coverage_bins(time, freq=freq)
        if cache == "use":
            cached = read_cached_coverage_frame(
                store,
                dataset_id=resolved_dataset_id,
                layer=layer,
                variant_id=variant_id,
                time=time,
                expected_variant=variant,
            )
            if cached is not None and not self._coverage_has_new_local_files(cached, bins):
                return cached

        loaded = load(time)
        frame = coverage_frame_from_xarray(
            loaded.to_xarray(),
            time=time,
            freq=freq,
            source_dataset_id=self.dataset_id,
            mission="kaguya",
            instrument=self.instrument.name.lower(),
            product=self.name,
            expected_remote_files={
                item.start_iso: len(self.provider_paths(TimeRange(item.start, item.stop)))
                for item in bins
            },
            available_source_files=self._available_file_counts(loaded.files, bins),
        )
        if cache != "never":
            store.write_parquet_dataset(
                dataset_id=resolved_dataset_id,
                layer=layer,
                variant_id=variant_id,
                variant=variant,
                mission="kaguya",
                instrument=self.instrument.name.lower(),
                product="coverage",
                schema=coverage_schema(mission="kaguya", instrument=self.instrument.name.lower()),
                time_coverage=time,
                frame=frame,
                source_files=tuple(str(path) for path in loaded.files),
                source_datasets=(self.dataset_id,),
                overwrite=True,
                producer="sopran.kaguya.coverage",
                managed=True,
                parameters={
                    "coverage": {
                        "freq": freq,
                        "source_dataset": self.dataset_id,
                        "metric": "finite_sample_count",
                    },
                },
            )
        return frame

    def _coverage_has_new_local_files(self, cached: Any, bins: tuple[Any, ...]) -> bool:
        """Whether raw files appeared locally after the cached coverage was computed."""

        archive = self.instrument.mission.archive
        counted = {
            str(row["bin_start"]): int(row["available_source_files"] or 0)
            for row in cached.select("bin_start", "available_source_files").iter_rows(named=True)
        }
        for item in bins:
            paths = self.provider_paths(TimeRange(item.start, item.stop))
            local = sum(1 for path in paths if archive.is_local(path))
            if local > counted.get(item.start_iso, 0):
                return True
        return False

    def _available_file_counts(
        self, files: tuple[Path, ...], bins: tuple[Any, ...]
    ) -> dict[str, int]:
        sources = tuple(path.as_posix() for path in files)
        counts: dict[str, int] = {}
        for item in bins:
            paths = self.provider_paths(TimeRange(item.start, item.stop))
            counts[item.start_iso] = sum(
                1 for path in paths if any(source.endswith(path) for source in sources)
            )
        return counts

    def plot(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode | None = None,
        cache: CacheMode | None = None,
        calibration: Any = "auto",
        **kwargs: Any,
    ) -> PlotResult | object | None:
        """Load and plot; ``calibration`` applies to PACE and ``cache`` to cached products."""

        loaded = self._load_for_plot(
            time, download=download, missing=missing, cache=cache, calibration=calibration
        )
        kwargs.setdefault("dataset_id", self.dataset_id)
        kwargs.setdefault("time_range", loaded.time)
        kwargs.setdefault("frame", self._schema.frame)
        metadata = self._plot_metadata(loaded, download=download, missing=missing, cache=cache)
        extra = kwargs.pop("metadata", None)
        if extra:
            metadata.update(extra)
        kwargs["metadata"] = metadata
        return loaded.plot(**kwargs)

    def line(
        self,
        time: TimeRange | None = None,
        *,
        x: str = "time",
        name: str | None = None,
        download: DownloadMode | None = None,
        missing: MissingMode | None = None,
        cache: CacheMode | None = None,
        calibration: Any = "auto",
    ) -> PlotItem:
        from sopran.core.plotting import line

        time = bound_time(self.instrument.mission, time, self.label)
        return line(
            lambda: self._load_for_plot(
                time, download=download, missing=missing, cache=cache, calibration=calibration
            ).to_xarray(),
            x=x,
            name=name or self.name,
        )

    def lines(
        self,
        time: TimeRange | None = None,
        *,
        x: str = "time",
        components: str | tuple[str, ...] | list[str] | None = None,
        component_dim: str = "component",
        name: str | None = None,
        download: DownloadMode | None = None,
        missing: MissingMode | None = None,
        cache: CacheMode | None = None,
        calibration: Any = "auto",
    ) -> PlotItem:
        from sopran.core.plotting import lines

        time = bound_time(self.instrument.mission, time, self.label)
        return lines(
            lambda: self._load_for_plot(
                time, download=download, missing=missing, cache=cache, calibration=calibration
            ).to_xarray(),
            x=x,
            components=components,
            component_dim=component_dim,
            name=name or self.name,
        )

    def spectrogram(
        self,
        time: TimeRange | None = None,
        *,
        y: str,
        x: str = "time",
        name: str | None = None,
        download: DownloadMode | None = None,
        reduce_dims: tuple[str, ...] | None = None,
        reduction: str = "sum",
        log_color: bool | None = None,
        yscale: str | None = None,
        ylim: tuple[float, float] | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        missing: MissingMode | None = None,
        cache: CacheMode | None = None,
        calibration: Any = "auto",
    ) -> PlotItem:
        from sopran.core.plotting import spectrogram

        time = bound_time(self.instrument.mission, time, self.label)

        def array() -> Any:
            data = self._load_for_plot(
                time, download=download, missing=missing, cache=cache, calibration=calibration
            ).to_xarray()
            dims = reduce_dims
            if dims is None:
                dims = tuple(dim for dim in getattr(data, "dims", ()) if dim not in {x, y})
            return getattr(data, reduction)(dims) if dims else data

        return spectrogram(
            array,
            x=x,
            y=y,
            name=name or self.name,
            log_color=self._schema.log_scale if log_color is None else bool(log_color),
            yscale=yscale or self._schema.default_yscale(y),
            ylim=ylim,
            vmin=vmin,
            vmax=vmax,
        )

    def _load_for_plot(
        self,
        time: TimeRange | None,
        *,
        download: DownloadMode | None,
        missing: MissingMode | None,
        cache: CacheMode | None,
        calibration: Any,
    ) -> SopranArray:
        parameters = signature(self.load).parameters
        kwargs: dict[str, Any] = {"download": download, "missing": missing or "empty"}
        if "calibration" in parameters:
            kwargs["calibration"] = calibration
        if cache is not None:
            if "cache" not in parameters:
                raise TypeError(f"{endpoint_path(self)} does not support cache")
            kwargs["cache"] = validate_cache_mode(cache)
        result: SopranArray = self.load(time, **kwargs)
        return result

    def _plot_metadata(
        self,
        loaded: SopranArray,
        *,
        download: DownloadMode | None,
        missing: MissingMode | None,
        cache: CacheMode | None,
    ) -> dict[str, Any]:
        plan = self.plan(loaded.time)
        metadata: dict[str, Any] = {
            "mission": "kaguya",
            "instrument": self.instrument.name,
            "variable": self.name,
            "endpoint": endpoint_path(self),
            "download": self.instrument.mission.download_mode(download),
            "missing": missing or "empty",
            "source": "darts-pds3",
            "source_files": [str(path) for path in loaded.files],
            "provider_paths": [item.provider_path for item in plan.files if item.role == "data"],
            "schema": self._schema.to_metadata(),
        }
        if loaded.availability is not None:
            metadata["availability"] = loaded.availability.to_metadata()
        if cache is not None:
            metadata["cache"] = cache
        return metadata


def report_array(array: SopranArray, missing: MissingMode, *, label: str) -> SopranArray:
    """Report ``array``'s missing units per ``missing`` and return it."""

    availability = array.availability or Availability(array.time)
    availability.report(missing, label=label, stacklevel=4)
    return array


def bound_time(mission: Kaguya, time: TimeRange | None, endpoint: str) -> TimeRange:
    """Return ``time``, else the time of the view the mission is bound to."""

    if time is not None:
        return time
    if mission.view is not None and mission.view.time is not None:
        return mission.view.time
    example = _kaguya_endpoint_example(endpoint)
    raise ValueError(
        f"Time range is required for {endpoint}.\n\n"
        'Examples:\n  time = spn.period("2008-02-01", "2008-02-02")\n'
        f"  {example}.load(time)\n\n"
        f"Or use a Project case:\n  case.kaguya.{example.removeprefix('kg.')}.load()"
    )


def endpoint_path(endpoint: VariableEndpoint) -> str:
    return f"kg.{endpoint.instrument.name.lower()}.{endpoint.name}"


def _kaguya_endpoint_example(endpoint: str) -> str:
    parts = endpoint.split(".")
    if len(parts) >= 2 and parts[0] == "Kaguya":
        return ".".join(("kg", *(part.lower() for part in parts[1:])))
    return "kg.esa1.energy_flux"


def _endpoint_plot_example(endpoint: VariableEndpoint) -> str:
    dims = endpoint.schema().dims
    path = endpoint_path(endpoint)
    if "energy" in dims and "time" in dims:
        return f'item = {path}.spectrogram(time, y="energy")'
    if "frequency" in dims and "time" in dims:
        return f'item = {path}.spectrogram(time, y="frequency")'
    if "component" in dims and "time" in dims:
        return f'item = {path}.lines(time, components="xyz")'
    x = "time" if "time" in dims else dims[0]
    return f'item = {path}.line(time, x="{x}")'


__all__ = [
    "KaguyaInstrument",
    "VariableEndpoint",
    "bound_time",
    "endpoint_path",
    "report_array",
]
