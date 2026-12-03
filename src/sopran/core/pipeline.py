from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from sopran.core.errors import ConfigError, PipelineError
from sopran.core.time import TimeRange

PipelineRunMode = Literal["create", "append", "replace"]
PipelineOnError = Literal["fail", "continue"]
PipelineDownloadMode = Literal["never", "missing", "always"]
PipelineStreamPartition = Literal["all", "day", "shard", "orbit"]
PipelineWritePartition = Literal["day"]


@dataclass(frozen=True)
class PipelineStage:
    name: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class PipelinePlan:
    source: str
    time: TimeRange
    stages: tuple[PipelineStage, ...]
    output_dataset: str | None = None
    output_layer: str | None = None

    @property
    def stage_names(self) -> tuple[str, ...]:
        return tuple(stage.name for stage in self.stages)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "start": self.time.start_iso,
            "stop": self.time.stop_iso,
            "output_dataset": self.output_dataset,
            "output_layer": self.output_layer,
            "stages": [
                {
                    "name": stage.name,
                    "parameters": _jsonable(stage.parameters),
                }
                for stage in self.stages
            ],
        }

    def to_text(self) -> str:
        lines = [
            "SOPRAN pipeline plan",
            f"source: {self.source}",
            f"time: {self.time.start_iso} .. {self.time.stop_iso}",
            f"output: {_format_output(self.output_dataset, self.output_layer)}",
            "stages:",
        ]
        lines.extend(
            f"- {stage.name}{_format_parameters(stage.parameters)}"
            for stage in self.stages
        )
        return "\n".join(lines)

    def __str__(self) -> str:
        return self.to_text()


@dataclass(frozen=True)
class PipelineResult:
    plan: PipelinePlan
    status: str
    message: str
    outputs: tuple[Any, ...] = ()
    run_id: str = ""
    log_path: Path | None = None
    run_parameters: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "message": self.message,
            "run_id": self.run_id,
            "log_path": _path_summary(self.log_path) if self.log_path is not None else None,
            "run_parameters": _jsonable(self.run_parameters),
            "outputs": [_output_summary(output) for output in self.outputs],
            "plan": self.plan.to_dict(),
        }

    def to_text(self) -> str:
        lines = [
            "SOPRAN pipeline result",
            f"status: {self.status}",
            f"run_id: {self.run_id}",
            f"message: {self.message}",
        ]
        if self.log_path is not None:
            lines.append(f"log: {self.log_path}")
        if self.run_parameters:
            lines.append(f"run: {_format_parameters(self.run_parameters).strip()}")
        lines.extend(("", self.plan.to_text()))
        return "\n".join(lines)

    def __str__(self) -> str:
        return self.to_text()


class PipelineBackend:
    """Executes the pipelines of one data source.

    A data endpoint's ``pipeline(time)`` attaches its backend. Subclasses override
    the operations their source supports; the rest raise :class:`PipelineError`.
    ``stream_pipeline`` falls back to splitting ``scan_pipeline`` by day.
    """

    def scan_pipeline(self, pipeline: Pipeline) -> Any:
        raise PipelineError(f"{pipeline.source} does not support Pipeline.scan()")

    def stream_pipeline(
        self, pipeline: Pipeline, *, partition: PipelineStreamPartition
    ) -> Iterator[Any]:
        if partition == "all":
            yield self.scan_pipeline(pipeline).collect()
            return
        if partition == "day":
            yield from _stream_frame_by_day(self.scan_pipeline(pipeline).collect())
            return
        raise PipelineError(
            f"{pipeline.source} does not support Pipeline.stream(partition={partition!r})"
        )

    def run_pipeline(
        self,
        pipeline: Pipeline,
        *,
        mode: PipelineRunMode,
        run_id: str,
        resume: bool,
        only_failed: bool,
        on_error: PipelineOnError,
        download: PipelineDownloadMode | None,
    ) -> PipelineResult:
        raise PipelineError(f"{pipeline.source} does not support Pipeline.run()")


@dataclass(frozen=True)
class Pipeline:
    source: str
    time: TimeRange
    stages: tuple[PipelineStage, ...] = ()
    output_dataset: str | None = None
    output_layer: str | None = None
    output_target: Any = None
    backend: PipelineBackend | None = None
    default_variable: str | None = None

    def download(self) -> Pipeline:
        return self._with_stage("download")

    def decode(self) -> Pipeline:
        return self._with_stage("decode")

    def normalize(self) -> Pipeline:
        return self._with_stage("normalize")

    def from_normalized(self) -> Pipeline:
        return self._with_stage("from_normalized")

    def select_variables(self, *names: str) -> Pipeline:
        return self._with_stage("select_variables", names=names)

    def calibrate(self, name: str | None = None, **parameters: Any) -> Pipeline:
        resolved = name or self.default_variable
        if resolved is None:
            raise TypeError("Pipeline.calibrate() requires name=... for instrument pipelines")
        return self._with_stage("calibrate", name=resolved, **parameters)

    def derive(self, name: str, **parameters: Any) -> Pipeline:
        return self._with_stage("derive", name=name, **parameters)

    def quicklook(
        self,
        name: str,
        *,
        formats: tuple[str, ...] = ("png",),
        root: str | None = None,
        y: str = "energy",
        backend: str = "matplotlib",
        frame: str | None = None,
        aggregation: dict[str, Any] | None = None,
    ) -> Pipeline:
        parameters: dict[str, Any] = {
            "quicklook_name": name,
            "formats": tuple(formats),
            "y": y,
            "backend": backend,
        }
        if root is not None:
            parameters["root"] = root
        if frame is not None:
            parameters["frame"] = frame
        if aggregation is not None:
            parameters["aggregation"] = dict(aggregation)
        return self._with_stage("quicklook", **parameters)

    def write(
        self,
        dataset: str | Any,
        *,
        layer: str | None = None,
        partition: PipelineWritePartition | None = None,
    ) -> Pipeline:
        if partition not in (None, "day"):
            raise ValueError("partition must be 'day' when provided")
        dataset_id, output_layer = _write_target(dataset, layer)
        parameters = {"dataset": dataset_id, "layer": output_layer}
        if partition is not None:
            parameters["partition"] = partition
        return Pipeline(
            source=self.source,
            time=self.time,
            stages=(
                *self.stages,
                PipelineStage("write", parameters),
            ),
            output_dataset=dataset_id,
            output_layer=output_layer,
            output_target=None if isinstance(dataset, str) else dataset,
            backend=self.backend,
            default_variable=self.default_variable,
        )

    def plan(self) -> PipelinePlan:
        return PipelinePlan(
            source=self.source,
            time=self.time,
            stages=self.stages,
            output_dataset=self.output_dataset,
            output_layer=self.output_layer,
        )

    def scan(self) -> Any:
        return self._backend().scan_pipeline(self)

    def collect(self) -> Any:
        return self.scan().collect()

    def stream(self, *, partition: PipelineStreamPartition = "all") -> Iterator[Any]:
        return self._backend().stream_pipeline(self, partition=partition)

    def run(
        self,
        *,
        dry_run: bool = False,
        mode: PipelineRunMode = "create",
        resume: bool = False,
        only_failed: bool = False,
        on_error: PipelineOnError = "fail",
        download: PipelineDownloadMode | None = None,
    ) -> PipelineResult:
        if mode not in ("create", "append", "replace"):
            raise ValueError("mode must be 'create', 'append', or 'replace'")
        if on_error not in ("fail", "continue"):
            raise ValueError("on_error must be 'fail' or 'continue'")
        if download not in (None, "never", "missing", "always"):
            raise ConfigError(f"download must be 'never', 'missing', or 'always'; got {download!r}")
        if resume and mode != "create":
            raise ValueError("resume=True requires mode='create'")
        if only_failed and mode != "create":
            raise ValueError("only_failed=True requires mode='create'")
        if resume and only_failed:
            raise ValueError("resume=True and only_failed=True cannot be combined")
        plan = self.plan()
        run_id = _new_pipeline_run_id()
        run_parameters = _run_parameters(
            dry_run=dry_run,
            mode=mode,
            resume=resume,
            only_failed=only_failed,
            on_error=on_error,
            download=download,
        )
        if dry_run:
            return PipelineResult(
                plan=plan,
                status="planned",
                message="Dry run only; no pipeline stages were executed.",
                run_id=run_id,
                run_parameters=run_parameters,
            )
        result = self._backend().run_pipeline(
            self,
            mode=mode,
            run_id=run_id,
            resume=resume,
            only_failed=only_failed,
            on_error=on_error,
            download=download,
        )
        if isinstance(result, PipelineResult) and not result.run_parameters:
            return replace(result, run_parameters=run_parameters)
        return result

    def _backend(self) -> PipelineBackend:
        if self.backend is None:
            raise PipelineError(
                f"Pipeline for {self.source} has no execution backend; "
                "build it from a data endpoint with endpoint.pipeline(time)"
            )
        return self.backend

    def _with_stage(self, stage_name: str, **parameters: Any) -> Pipeline:
        return Pipeline(
            source=self.source,
            time=self.time,
            stages=(*self.stages, PipelineStage(stage_name, parameters)),
            output_dataset=self.output_dataset,
            output_layer=self.output_layer,
            output_target=self.output_target,
            backend=self.backend,
            default_variable=self.default_variable,
        )


def _write_target(dataset: str | Any, layer: str | None) -> tuple[str, str]:
    if isinstance(dataset, str):
        if layer is None:
            raise TypeError("Pipeline.write() requires layer=... for string dataset IDs")
        return dataset, layer

    dataset_id = getattr(dataset, "dataset_id", None)
    output_layer = layer or getattr(dataset, "layer", None)
    if dataset_id is None or output_layer is None:
        raise TypeError("Pipeline.write() expects a dataset ID string or ProductRef")
    return str(dataset_id), str(output_layer)


def _new_pipeline_run_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    return f"run_{stamp}_{uuid4().hex[:8]}"


def _run_parameters(
    *,
    dry_run: bool,
    mode: PipelineRunMode,
    resume: bool,
    only_failed: bool,
    on_error: PipelineOnError,
    download: PipelineDownloadMode | None,
) -> dict[str, Any]:
    return {
        "dry_run": dry_run,
        "mode": mode,
        "download": download,
        "on_error": on_error,
        "only_failed": only_failed,
        "resume": resume,
    }


def _jsonable(value: object) -> object:
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    if isinstance(value, Path):
        return value.as_posix()
    return value


def _output_summary(output: Any) -> dict[str, Any]:
    summary: dict[str, Any] = {"type": type(output).__name__}
    root = getattr(output, "root", None)
    if root is not None:
        summary["root"] = _path_summary(root)
    manifest_path = getattr(output, "manifest_path", None)
    if manifest_path is not None:
        summary["manifest_path"] = _path_summary(manifest_path)
    metadata_path = getattr(output, "metadata_path", None)
    if metadata_path is not None:
        summary["metadata_path"] = _path_summary(metadata_path)
    artifacts = getattr(output, "artifacts", None)
    if artifacts is not None:
        summary["artifacts"] = [_artifact_summary(artifact) for artifact in artifacts]
    manifest = getattr(output, "manifest", None)
    if callable(manifest):
        summary["manifest"] = _jsonable(manifest())
    metadata = getattr(output, "metadata", None)
    if metadata is not None:
        summary["metadata"] = _jsonable(metadata)
    return summary


def _artifact_summary(artifact: Any) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    path = getattr(artifact, "path", None)
    if path is not None:
        summary["path"] = _path_summary(path)
    format_name = getattr(artifact, "format", None)
    if format_name is not None:
        summary["format"] = str(format_name)
    return summary


def _path_summary(path: Any) -> str:
    if isinstance(path, Path):
        return path.as_posix()
    return str(path)


def _format_output(dataset: str | None, layer: str | None) -> str:
    if dataset is None:
        return "(not set)"
    if layer is None:
        return dataset
    return f"{dataset} ({layer})"


def _format_parameters(parameters: dict[str, Any]) -> str:
    if not parameters:
        return ""
    normalized = _jsonable(parameters)
    if not isinstance(normalized, dict):
        return f" {normalized!r}"
    return " " + " ".join(f"{key}={value!r}" for key, value in normalized.items())


def _stream_frame_by_day(frame: Any) -> Any:
    import polars as pl

    if "time" not in frame.columns:
        raise ValueError("Pipeline.stream(partition='day') requires a 'time' column")
    day_column = "__sopran_stream_day"
    indexed = frame.with_columns(
        pl.col("time").cast(pl.Utf8).str.slice(0, 10).alias(day_column)
    )
    days = indexed.select(day_column).unique(maintain_order=True).to_series().to_list()
    for day in days:
        yield indexed.filter(pl.col(day_column) == day).drop(day_column)
