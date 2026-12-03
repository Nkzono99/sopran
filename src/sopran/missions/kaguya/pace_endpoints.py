"""PACE instruments (``kg.esa1``, ``kg.esa2``, ``kg.ima``, ``kg.iea``) and their endpoints.

Each sensor has one PBF file per day at DARTS
(``sln-l-pace-3-pbf1-v3.0/YYYYMMDD/data/IPACE_PBF1_yyMMDD_<SENSOR>_V003.dat.gz``) and
FOV/INFO calibration tables from the Kyoto University distribution point.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from difflib import get_close_matches
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from sopran.core.availability import MissingMode, validate_missing_mode
from sopran.core.config import DownloadMode
from sopran.core.errors import ConfigError, DownloadError
from sopran.core.pages import GuidePage, InfoPage
from sopran.core.pipeline import Pipeline, PipelineBackend
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.schema import InstrumentSchema
from sopran.core.time import TimeRange, day_windows
from sopran.missions.kaguya.archive import RetrievalUnit
from sopran.missions.kaguya.cache import CacheMode, validate_cache_mode
from sopran.missions.kaguya.data import (
    KaguyaPaceData,
    pace_calibration_fingerprint,
    pitch_angle_spectrum_cache_target,
    read_pitch_angle_spectrum_cache,
)
from sopran.missions.kaguya.endpoint import (
    KaguyaInstrument,
    VariableEndpoint,
    bound_time,
    endpoint_path,
    report_array,
)
from sopran.missions.kaguya.files import format_kaguya_template, pace_pbf_public_template
from sopran.missions.kaguya.guides import example_page, read_guide
from sopran.missions.kaguya.pace import (
    PACE_BACKEND_CONFIG_KEY,
    PaceBackend,
    PaceCalibration,
    pace_calibration_remote_files,
    read_pace_fov,
    read_pace_info,
)
from sopran.missions.kaguya.pitch import CountCorrection
from sopran.missions.kaguya.schema import kaguya_pace_schema
from sopran.missions.kaguya.sensors import normalize_sensor

if TYPE_CHECKING:
    import polars as pl

    from sopran.core.data import SopranArray
    from sopran.core.plotting import PlotItem
    from sopran.missions.kaguya.mission import Kaguya

CalibrationArgument = PaceCalibration | Literal["auto"] | None
# PACE variables whose values depend on the calibration tables.
_CALIBRATED_VARIABLES = frozenset({"energy_flux", "energy"})


class PaceVariableEndpoint(VariableEndpoint):
    """One PACE variable: ``kg.esa1.counts``, ``kg.esa1.energy_flux``, ..."""

    instrument: PaceInstrument

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
        calibration: CalibrationArgument = "auto",
    ) -> SopranArray:
        """Load the variable; ``energy_flux`` applies the PACE INFO calibration tables."""

        time = bound_time(self.instrument.mission, time, self.label)
        validate_missing_mode(missing)
        kwargs: dict[str, Any] = {"download": download, "missing": "empty"}
        if self.name == "energy_flux":
            kwargs["calibration"] = calibration
        data = self.instrument.load(time, **kwargs)
        array = data.to_energy_flux() if self.name == "energy_flux" else getattr(data, self.name)
        return report_array(array, missing, label=self.dataset_id)

    def _planned_files(self, time: TimeRange) -> tuple[PlannedFile, ...]:
        return (*self.instrument.planned_files(time), *self.instrument.planned_calibration())

    def _plan_parameters(self) -> dict[str, Any]:
        return {"sensor": self.instrument.sensor, "product_version": self.instrument.version}

    def coverage(
        self,
        time: TimeRange | None = None,
        *,
        freq: Literal["day", "month"] = "day",
        cache: CacheMode = "use",
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
        calibration: CalibrationArgument = "auto",
        dataset_id: str | None = None,
        layer: str = "features",
    ) -> pl.DataFrame:
        """Finite samples and available files per bin; keyed by the calibration tables too.

        ``energy_flux`` and ``energy`` depend on the calibration tables (content
        hash); only ``energy_flux`` takes the caller's ``calibration``.
        """

        settings = self._coverage_settings()
        effective: CalibrationArgument = calibration
        if self.name in _CALIBRATED_VARIABLES:
            effective = calibration if self.name == "energy_flux" else "auto"
            if effective == "auto":
                effective = self.instrument.load_calibration(download=download)
            settings["calibration"] = pace_calibration_fingerprint(
                effective, self.instrument.sensor
            )

        def load(period: TimeRange) -> SopranArray:
            kwargs: dict[str, Any] = {"download": download, "missing": "empty"}
            if self.name in _CALIBRATED_VARIABLES:
                kwargs["calibration"] = effective
            data = self.instrument.load(period, **kwargs)
            array = cast("SopranArray", getattr(data, self.name))
            return report_array(array, missing, label=self.dataset_id)

        return self._coverage(
            time,
            freq=freq,
            cache=cache,
            dataset_id=dataset_id,
            layer=layer,
            settings=settings,
            load=load,
        )

    def pitch_angle_spectrum(
        self,
        time: TimeRange | None = None,
        magnetic_field: Any | None = None,
        *,
        calibration: CalibrationArgument = "auto",
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
        pitch_bins: Any = "native",
        look_frame: str = "SELENE_M_SPACECRAFT",
        magnetic_frame: str | None = None,
        min_look_bins: int = 1,
        count_correction: CountCorrection = "none",
        frame_context: Any | None = None,
        cache: CacheMode = "use",
        variant_id: str | None = None,
        dataset_id: str | None = None,
        layer: str = "features",
    ) -> SopranArray:
        """Counts or energy flux binned by pitch angle, cached in the Store.

        The cache key holds the binning options, the magnetic-field values, the
        calibration tables and the content of the PBF files read, so a cache hit
        needs those files locally but never decodes them.
        """

        time = bound_time(self.instrument.mission, time, self.label)
        if magnetic_field is None:
            raise TypeError("pitch_angle_spectrum() requires magnetic_field=...")
        if self.name not in {"counts", "energy_flux"}:
            raise ValueError(f"{endpoint_path(self)} cannot be converted to pitch_angle_spectrum")
        validate_cache_mode(cache)
        validate_missing_mode(missing)
        # The calibration tables and the PBF files are part of the cache key.
        if calibration == "auto":
            calibration = self.instrument.load_calibration(download=download)
        options: dict[str, Any] = {
            "value": self.name,
            "magnetic_field": magnetic_field,
            "pitch_bins": pitch_bins,
            "look_frame": look_frame,
            "magnetic_frame": magnetic_frame,
            "min_look_bins": min_look_bins,
            "count_correction": count_correction,
        }
        if cache == "use":
            retrieval = self.instrument.retrieve(time, download=download)
            target = pitch_angle_spectrum_cache_target(
                self.instrument.sensor,
                calibration=calibration,
                product_version=self.instrument.version,
                source_files=retrieval.files,
                dataset_id=dataset_id,
                variant_id=variant_id,
                **options,
            )
            cached = read_pitch_angle_spectrum_cache(
                self.instrument.mission.store, target, layer=layer, time=time
            )
            if cached is not None:
                cached = replace(
                    cached, availability=retrieval.availability(cached.to_xarray()["time"].values)
                )
                return report_array(cached, missing, label=target.dataset_id)
        data = self.instrument.load(
            time, calibration=calibration, download=download, missing="empty"
        )
        # KaguyaPaceData resolves the same target from the same inputs.
        product = data.pitch_angle_spectrum(
            frame_context=frame_context,
            cache=cache,
            store=self.instrument.mission.store,
            variant_id=variant_id,
            dataset_id=dataset_id,
            layer=layer,
            **options,
        )
        return report_array(product, missing, label=f"{self.dataset_id}_pitch_angle_spectrum")

    def pitch_spectrogram(
        self,
        time: TimeRange | None = None,
        magnetic_field: Any | None = None,
        *,
        energy: Any | None = None,
        reduction: str = "sum",
        log_color: bool | None = None,
        name: str | None = None,
        **spectrum_options: Any,
    ) -> PlotItem:
        """Pitch-angle spectrogram; ``spectrum_options`` go to :meth:`pitch_angle_spectrum`."""

        spectrum = self.pitch_angle_spectrum(time, magnetic_field, **spectrum_options)
        return cast(
            "PlotItem",
            spectrum.pitch_spectrogram(
                energy=energy, reduction=reduction, log_color=log_color, name=name
            ),
        )


class PaceInstrument(KaguyaInstrument):
    """One PACE sensor: daily PBF files, calibration tables and four variables."""

    def __init__(self, mission: Kaguya, sensor: object, *, version: str = "003") -> None:
        self.sensor = normalize_sensor(sensor)
        self.version = version
        super().__init__(mission, self.sensor)
        self.energy_flux: PaceVariableEndpoint = self._variable("energy_flux")
        self.eflux: PaceVariableEndpoint = self.energy_flux
        self.counts: PaceVariableEndpoint = self._variable("counts")
        self.energy: PaceVariableEndpoint = self._variable("energy")
        self.quality: PaceVariableEndpoint = self._variable("quality")

    def _variable(self, name: str) -> PaceVariableEndpoint:
        return PaceVariableEndpoint(
            self,
            self.schema().variable(name),
            dataset_id=f"kaguya.{self.sensor.lower()}.{name}",
        )

    def endpoints(self) -> dict[str, PaceVariableEndpoint]:
        return {
            "energy_flux": self.energy_flux,
            "counts": self.counts,
            "energy": self.energy,
            "quality": self.quality,
        }

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        schema = self.schema()
        suggestion = _variable_suggestion(name, schema)
        available = "\n".join(f"  {variable.name}" for variable in schema.variables)
        raise AttributeError(
            f"Kaguya.{self.name} has no variable {name!r}.\n\n"
            f"Available variables:\n{available}\n\n"
            f"Did you mean:\n  {suggestion}?\n\n"
            f"Try:\n  kg.{self.sensor.lower()}.info()\n"
            f"  kg.{self.sensor.lower()}.{suggestion}.load(time)"
        )

    def retrieval_units(self, time: TimeRange) -> tuple[RetrievalUnit, ...]:
        template = pace_pbf_public_template(self.sensor, version=self.version)
        return tuple(
            RetrievalUnit(window, (format_kaguya_template(template, date.fromisoformat(label)),))
            for label, window in day_windows(time)
        )

    # Calibration tables.

    def calibration_remote_files(self) -> list[str]:
        """Provider paths of this sensor's FOV and INFO tables."""

        return pace_calibration_remote_files([self.sensor])

    def planned_calibration(self) -> tuple[PlannedFile, ...]:
        archive = self.mission.archive
        return tuple(
            archive.planned(path, role="calibration", calibration=True)
            for path in self.calibration_remote_files()
        )

    def calibration_files(self, *, download: DownloadMode | None = None) -> list[Path]:
        """Local calibration tables, retrieved per ``download``; absent ones are skipped
        under ``download="never"``."""

        policy = self.mission.download_mode(download)
        archive = self.mission.archive
        paths: list[Path] = []
        for provider_path in self.calibration_remote_files():
            result = archive.resolve(provider_path, download=policy, calibration=True)
            if result.path is not None:
                paths.append(result.path)
            elif result.reason == "not_in_archive":
                raise DownloadError(
                    f"KAGUYA PACE calibration table {provider_path} is not at {result.url} "
                    "(HTTP 404)."
                )
        return paths

    def load_calibration(self, *, download: DownloadMode | None = None) -> PaceCalibration:
        paths = self.calibration_files(download=download)
        fov_files = [path for path in paths if "FOV_ANGLE" in path.as_posix().upper()]
        info_files = [
            path for path in paths if "KAGUYA_MAP_PACE_INFORMATION" in path.as_posix().upper()
        ]
        return PaceCalibration(
            fov=read_pace_fov(fov_files) if fov_files else {},
            info=read_pace_info(info_files) if info_files else {},
        )

    # Exploration.

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"KAGUYA.{self.name}",
            lines=tuple(
                f"{variable.name}: {variable.description}" for variable in self.schema().variables
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        if self.sensor == "ESA1":
            page = read_guide("ESA1.md", title="PACE ESA1", language=language)
        else:
            page = read_guide(
                "README.md",
                title=f"KAGUYA {self.sensor}",
                language=language,
                doc_path="data/kaguya/pace/",
            )
        return page.with_schema(self.schema())

    def example(self) -> GuidePage:
        key = self.sensor.lower()
        return example_page(
            f"KAGUYA {self.sensor} Example",
            f"""
import sopran as spn

kg = spn.Kaguya()
time = spn.day("2008-01-01")

data = kg.{key}.load(time)
counts = kg.{key}.counts.load(time)

stack = spn.stack(
    counts.spectrogram(y="energy"),
    kg.{key}.quality.load(time).line(),
)
plot_result = stack.plot()
fig = plot_result.fig
""",
        )

    def schema(self) -> InstrumentSchema:
        return kaguya_pace_schema(self.sensor)

    def plan(self, time: TimeRange | None = None) -> LoadPlan:
        """PBF files and calibration tables a ``load()`` over ``time`` reads (local checks)."""

        time = bound_time(self.mission, time, f"Kaguya.{self.name}")
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=time,
            files=(*self.planned_files(time), *self.planned_calibration()),
            parameters={"sensor": self.sensor, "product_version": self.version},
            download=self.mission.download,
        )

    def pipeline(self, time: TimeRange | None = None) -> Pipeline:
        time = bound_time(self.mission, time, f"Kaguya.{self.name}")
        return Pipeline(source=self.dataset_id, time=time, backend=self.pipeline_backend())

    def pipeline_backend(self) -> PipelineBackend:
        from sopran.missions.kaguya.pipeline import PacePipelineBackend

        return PacePipelineBackend(self)

    def load(  # type: ignore[override]
        self,
        time: TimeRange | None = None,
        *,
        calibration: CalibrationArgument = "auto",
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> KaguyaPaceData:
        """PBF files of ``time`` with calibration; records are decoded on first access.

        ``missing`` reports days without a file (not downloaded, not in the archive,
        outside the mission). Variables of the result also report days whose file
        has no record in the interval.
        """

        time = bound_time(self.mission, time, f"Kaguya.{self.name}")
        validate_missing_mode(missing)
        policy = self.mission.download_mode(download)
        retrieval = self.retrieve(time, download=policy)
        if calibration == "auto":
            calibration = self.load_calibration(download=policy) if retrieval.files else None
        retrieval.availability().report(missing, label=self.dataset_id, stacklevel=3)
        return KaguyaPaceData(
            time=time,
            files=retrieval.files,
            instrument=self.sensor,
            calibration=calibration,
            store=self.mission.store,
            retrieval=retrieval,
            missing_reason=("; ".join(unit.label() for unit in retrieval.missing) or None),
            backend=_view_pace_backend(self.mission),
            product_version=self.version,
        )


def _view_pace_backend(mission: Kaguya) -> PaceBackend | None:
    """PACE decoder from the bound view's backends; ``None`` defers to ``spn.config``."""

    if mission.view is None:
        return None
    value = mission.view.context.backends.get(PACE_BACKEND_CONFIG_KEY)
    if value is None:
        return None
    if value not in {"auto", "python", "rust"}:
        raise ConfigError(
            f"backends.{PACE_BACKEND_CONFIG_KEY} must be 'auto', 'python', or 'rust', "
            f"not {value!r}"
        )
    return cast("PaceBackend", value)


def _variable_suggestion(name: str, schema: InstrumentSchema) -> str:
    aliases: dict[str, str] = {
        alias: variable.name for variable in schema.variables for alias in variable.aliases
    }
    aliases["flux"] = "energy_flux"
    canonical_names = tuple(variable.name for variable in schema.variables)
    matches = get_close_matches(name, (*canonical_names, *aliases), n=1, cutoff=0.4)
    if matches:
        return aliases.get(matches[0], matches[0])
    return canonical_names[0]


__all__ = ["PaceInstrument", "PaceVariableEndpoint"]
