from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from sopran.core.availability import Availability, MissingUnit
from sopran.core.errors import BackendError
from sopran.core.pages import InfoPage
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.time import TimeRange

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.plotting import PlotItem, PlotResult, QuicklookResult

DEFAULT_MAX_POLARS_ROWS = 10_000_000
PolarsLayout = Literal["auto", "array", "long"]
PlotMode = Literal["auto", "line", "spectrogram", "pitch", "energy", "raw"]
RebinReduction = Literal["sum", "mean", "median", "min", "max", "count"]


@dataclass(frozen=True)
class SopranArray:
    """Thin variable object for loaded SOPRAN data.

    ``availability`` lists the retrieval units of the requested interval that have
    no data and why (not downloaded, not in the archive, outside coverage, ...).
    """

    name: str
    time: TimeRange
    schema: VariableSchema
    files: tuple[Path, ...] = ()
    operations: tuple[dict[str, Any], ...] = ()
    xr: Any = None
    availability: Availability | None = None

    @property
    def missing(self) -> tuple[MissingUnit, ...]:
        """Missing retrieval units with reasons (empty when complete or unknown)."""

        return () if self.availability is None else self.availability.missing

    @property
    def trange(self) -> TimeRange:
        return self.time

    @property
    def metadata(self) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            "type": type(self).__name__,
            "name": self.name,
            "time_range": {
                "start": self.time.start_iso,
                "stop": self.time.stop_iso,
            },
            "schema": self.schema.to_metadata(),
            "source_files": [str(path) for path in self.files],
        }
        if self.operations:
            metadata["operations"] = [dict(operation) for operation in self.operations]
        if self.availability is not None:
            metadata["availability"] = self.availability.to_metadata()
        return metadata

    def info(self) -> InfoPage:
        lines = [
            f"dims: {', '.join(self.schema.dims)}",
            f"time: {self.time.start_iso} to {self.time.stop_iso}",
        ]
        if self.schema.units is not None:
            lines.append(f"units: {self.schema.units}")
        if self.schema.description:
            lines.append(self.schema.description)
        if self.files:
            lines.append(f"files: {len(self.files)}")
        if self.availability is not None and not self.availability.complete:
            lines.append(f"availability: {self.availability.summary()}")
        return InfoPage(title=self.name, lines=tuple(lines))

    def to_xarray(self) -> Any:
        if self.xr is None:
            raise ValueError(f"{self.name} is not loaded as an xarray DataArray")
        return self.xr

    def to_polars(
        self,
        *,
        layout: PolarsLayout = "auto",
        max_rows: int | None = DEFAULT_MAX_POLARS_ROWS,
        allow_large: bool = False,
    ) -> Any:
        try:
            import numpy as np
            import polars as pl
        except ImportError as exc:
            raise BackendError(
                "polars is required for SopranArray.to_polars(). "
                'Install it with: pip install "sopran[kaguya]"'
            ) from exc

        array = self.to_xarray()
        values = np.asarray(array.values)
        resolved_layout = _resolve_polars_layout(values, layout)
        if resolved_layout == "array":
            return _data_array_to_array_polars(array, self.name, np, pl)

        ensure_polars_row_limit(
            values.size,
            name=self.name,
            max_rows=max_rows,
            allow_large=allow_large,
        )
        return _data_array_to_long_polars(array, self.name, np, pl)

    def to_pandas(
        self,
        *,
        layout: PolarsLayout = "auto",
        max_rows: int | None = DEFAULT_MAX_POLARS_ROWS,
        allow_large: bool = False,
    ) -> Any:
        return self.to_polars(
            layout=layout,
            max_rows=max_rows,
            allow_large=allow_large,
        ).to_pandas()

    def sel(self, *args: Any, **kwargs: Any) -> SopranArray:
        return self._with_xarray(self.to_xarray().sel(*args, **kwargs))

    def isel(self, *args: Any, **kwargs: Any) -> SopranArray:
        return self._with_xarray(self.to_xarray().isel(*args, **kwargs))

    def where(self, *args: Any, **kwargs: Any) -> SopranArray:
        return self._with_xarray(self.to_xarray().where(*args, **kwargs))

    def transform(
        self,
        frame: str,
        *,
        context: Any | None = None,
        source_frame: str | None = None,
        backend: str | None = None,
    ) -> SopranArray:
        if context is None:
            from sopran.frames import FrameContext

            context = FrameContext()
        transform_array = getattr(context, "transform_array", None)
        if not callable(transform_array):
            raise TypeError("context must expose transform_array(array, target_frame, ...)")
        return cast(
            SopranArray,
            transform_array(
                self,
                frame,
                source_frame=source_frame,
                backend=backend,
            ),
        )

    def mean(self, *args: Any, **kwargs: Any) -> SopranArray:
        return self._with_xarray(self.to_xarray().mean(*args, **kwargs))

    def vector_magnitude(self) -> SopranArray:
        """Euclidean magnitude per time record, retaining missing vectors and source files."""
        from sopran.core.vectors import vector_magnitude

        return vector_magnitude(self)

    def minimum_variance(self) -> xr.Dataset:
        """Find the maximum, intermediate and minimum variance axes of this interval.

        At least three complete vectors are required. Rows of ``basis`` are unit
        directions in the source frame. ``rotated`` projects the uncentered input
        onto them. Axes with numerically tied eigenvalues have NaN directions
        and projections and are marked by ``axis_resolved=False``.
        """
        from sopran.core.vectors import minimum_variance

        return minimum_variance(self)

    def resample(self, *args: Any, **kwargs: Any) -> SopranArrayResampler:
        return SopranArrayResampler(
            parent=self,
            resampler=self.to_xarray().resample(*args, **kwargs),
            parameters={str(key): value for key, value in kwargs.items()},
        )

    def rebin(
        self,
        axis: str | None = None,
        bins: Any | None = None,
        *,
        reduction: RebinReduction = "sum",
    ) -> SopranArray:
        if axis is None and isinstance(bins, Mapping):
            result = self
            for mapped_axis, mapped_bins in bins.items():
                result = result.rebin(str(mapped_axis), mapped_bins, reduction=reduction)
            return result
        if axis is None:
            raise TypeError("rebin() requires axis=... unless bins is an axis-to-bins mapping")
        return self._with_xarray(
            _rebin_xarray(
                self.to_xarray(),
                axis=axis,
                bins=bins,
                reduction=reduction,
            ),
            operation={
                "operation": "rebin",
                "parameters": {
                    "axis": str(axis),
                    "bins": _bin_edges_list(bins),
                    "reduction": reduction,
                },
            },
        )

    def resample_like(
        self,
        target: Any,
        *,
        method: str = "nearest",
        tolerance: str | timedelta | None = None,
        time: str = "time",
    ) -> SopranArray:
        from sopran.core.resampling import resample_like

        return cast(
            SopranArray,
            resample_like(
                self,
                target,
                method=method,  # type: ignore[arg-type]
                tolerance=tolerance,
                time=time,
            ),
        )

    def peak_trace(
        self,
        *,
        axis: str,
        time: str = "time",
        method: Literal["max", "prominence"] = "max",
        max_peaks: int = 1,
        min_value: float | None = None,
        min_prominence: float | None = None,
        reduction: str = "sum",
        name: str | None = None,
    ) -> SopranArray:
        if max_peaks < 1:
            raise ValueError("max_peaks must be at least 1")
        if method not in ("max", "prominence"):
            raise ValueError("method must be 'max' or 'prominence'")

        import numpy as np
        import xarray as xr

        array = self.to_xarray()
        _require_dims(array, (time, axis), "peak_trace")
        reduce_dims = tuple(dim for dim in _dims(array) if dim not in {time, axis})
        if reduce_dims:
            array = _reduce_xarray(array, reduce_dims, reduction)
        array = array.transpose(time, axis)
        values = np.asarray(array.values, dtype=float)
        if values.ndim != 2:
            raise ValueError(f"peak_trace expects 2D reduced data, got shape {values.shape}")

        axis_values = _numeric_coord_values(array, axis, np)
        peak_values = np.full((values.shape[0], max_peaks), np.nan, dtype=float)
        for index, row in enumerate(values):
            selected = _peak_indices(
                row,
                np,
                method=method,
                max_peaks=max_peaks,
                min_value=min_value,
                min_prominence=min_prominence,
            )
            peak_values[index, : len(selected)] = axis_values[selected]

        output_name = name or (
            f"{self.name}_{axis}_peak" if max_peaks == 1 else f"{self.name}_{axis}_peaks"
        )
        time_coord = array.coords[time] if hasattr(array, "coords") and time in array.coords else (
            time,
            np.arange(values.shape[0]),
        )
        dims: tuple[str, ...]
        if max_peaks == 1:
            xr_array = xr.DataArray(
                peak_values[:, 0],
                dims=(time,),
                coords={time: time_coord},
                name=output_name,
            )
            dims = (time,)
        else:
            xr_array = xr.DataArray(
                peak_values,
                dims=(time, "peak"),
                coords={time: time_coord, "peak": np.arange(max_peaks)},
                name=output_name,
            )
            dims = (time, "peak")
        schema = VariableSchema(
            name=output_name,
            dims=dims,
            units=_coord_units(array, axis),
            frame=self.schema.frame,
            description=f"{self.name} {axis} peak coordinate trace.",
        )
        return SopranArray(
            name=output_name,
            time=self.time,
            schema=schema,
            files=self.files,
            operations=(
                *self.operations,
                {
                    "operation": "peak_trace",
                    "parameters": {
                        "axis": axis,
                        "time": time,
                        "method": method,
                        "max_peaks": max_peaks,
                        "min_value": min_value,
                        "min_prominence": min_prominence,
                        "reduction": reduction,
                    },
                },
            ),
            xr=xr_array,
        )

    def write_parquet(
        self,
        store: Any,
        *,
        dataset_id: str | None = None,
        layer: str = "normalized",
        mission: str = "analysis",
        instrument: str = "loaded_array",
        product: str | None = None,
        shard_path: str = "shards/part-000.parquet",
        compression: str = "zstd",
        overwrite: bool = False,
        append: bool = False,
        source_datasets: tuple[str, ...] = (),
        producer: str = "sopran",
        provenance: dict[str, Any] | None = None,
        parameters: dict[str, Any] | None = None,
        context: Any | None = None,
        status: str = "candidate",
        dataset_version: str = "1",
        partitioning: tuple[str, ...] = (),
    ) -> Any:
        product_name = product or self.name
        schema = InstrumentSchema(
            mission=mission,
            instrument=instrument,
            variables=(self.schema,),
        )
        return store.write_parquet_dataset(
            dataset_id=dataset_id or f"{mission}.{instrument}.{product_name}",
            layer=layer,
            mission=mission,
            instrument=instrument,
            product=product_name,
            schema=schema,
            time_coverage=self.time,
            frame=self.to_polars(),
            source_files=tuple(str(path) for path in self.files),
            source_datasets=source_datasets,
            shard_path=shard_path,
            compression=compression,
            overwrite=overwrite,
            append=append,
            producer=producer,
            provenance=provenance,
            parameters=_metadata_with_operations(parameters, self.operations),
            context=context,
            status=status,
            dataset_version=dataset_version,
            partitioning=partitioning,
        )

    def plot(
        self,
        *args: Any,
        mode: PlotMode = "auto",
        backend: str = "matplotlib",
        dataset_id: str | None = None,
        time_range: Any | None = None,
        frame: str | None = None,
        aggregation: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        context: Any | None = None,
        figsize: tuple[float, float] | None = None,
        configure: Any | None = None,
        x: str = "time",
        y: str | None = None,
        pitch: Any | None = None,
        energy: Any | None = None,
        log_color: bool | None = None,
        yscale: str | None = None,
        ylim: tuple[float, float] | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        reduction: str = "sum",
        **kwargs: Any,
    ) -> PlotResult | object | None:
        self._raise_if_placeholder_visualization()
        if mode == "raw":
            if self.xr is not None and hasattr(self.xr, "plot"):
                return cast(object, self.xr.plot(*args, **kwargs))
            return None
        if args or kwargs:
            raise TypeError(
                "SopranArray.plot(mode='auto') does not accept raw xarray plot "
                "arguments. Use mode='raw' for direct xarray plotting."
            )

        from sopran.core.plotting import stack

        return stack(
            *self.plot_items(
                mode=mode,
                x=x,
                y=y,
                pitch=pitch,
                energy=energy,
                log_color=log_color,
                yscale=yscale,
                ylim=ylim,
                vmin=vmin,
                vmax=vmax,
                reduction=reduction,
            )
        ).plot(
            backend=backend,  # type: ignore[arg-type]
            dataset_id=dataset_id or self.name,
            time_range=time_range or self.time,
            frame=frame or self.schema.frame,
            aggregation=aggregation,
            metadata=_metadata_with_operations(metadata, self.operations),
            context=context,
            figsize=figsize,
            configure=configure,
        )

    def plot_items(
        self,
        *,
        mode: PlotMode = "auto",
        x: str = "time",
        y: str | None = None,
        pitch: Any | None = None,
        energy: Any | None = None,
        log_color: bool | None = None,
        yscale: str | None = None,
        ylim: tuple[float, float] | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        reduction: str = "sum",
        name: str | None = None,
    ) -> tuple[PlotItem, ...]:
        self._raise_if_placeholder_visualization()
        if mode == "raw":
            raise ValueError("mode='raw' is only supported by SopranArray.plot()")
        if mode == "line":
            return (self.line(x=_line_x(self.to_xarray(), x), name=name),)
        if mode == "spectrogram":
            array = self.to_xarray()
            resolved_x = _plot_x(array, x)
            return (
                self.spectrogram(
                    x=resolved_x,
                    y=y or _infer_spectrogram_y(array, x=resolved_x),
                    name=name,
                    reduction=reduction,
                    log_color=log_color,
                    yscale=yscale,
                    ylim=ylim,
                    vmin=vmin,
                    vmax=vmax,
                ),
            )
        if mode == "pitch":
            return (
                self.pitch_spectrogram(
                    x=x,
                    energy=energy,
                    reduction=reduction,
                    log_color=log_color,
                    yscale=yscale,
                    ylim=ylim,
                    vmin=vmin,
                    vmax=vmax,
                    name=name,
                ),
            )
        if mode == "energy":
            return (
                self.energy_spectrogram(
                    x=x,
                    pitch=pitch,
                    reduction=reduction,
                    log_color=log_color,
                    yscale=yscale,
                    ylim=ylim,
                    vmin=vmin,
                    vmax=vmax,
                    name=name,
                ),
            )
        if mode != "auto":
            raise ValueError(
                "mode must be 'auto', 'line', 'spectrogram', 'pitch', 'energy', or 'raw'"
            )

        array = self.to_xarray()
        dims = _dims(array)
        if {"time", "energy", "pitch_angle"}.issubset(dims):
            return (
                self.pitch_spectrogram(
                    x=x,
                    energy=energy,
                    reduction=reduction,
                    log_color=log_color,
                    yscale=yscale,
                    ylim=ylim,
                    vmin=vmin,
                    vmax=vmax,
                    name=name or f"{self.name}_pitch",
                ),
                self.energy_spectrogram(
                    x=x,
                    pitch=pitch,
                    reduction=reduction,
                    log_color=log_color,
                    yscale=yscale,
                    ylim=ylim,
                    vmin=vmin,
                    vmax=vmax,
                    name=name or f"{self.name}_energy",
                ),
            )
        if len(dims) <= 1:
            return (self.line(x=_line_x(array, x), name=name),)
        return (
            self.spectrogram(
                x=_plot_x(array, x),
                y=y or _infer_spectrogram_y(array, x=_plot_x(array, x)),
                name=name,
                reduction=reduction,
                log_color=log_color,
                yscale=yscale,
                ylim=ylim,
                vmin=vmin,
                vmax=vmax,
            ),
        )

    def line(self, *, x: str = "time", name: str | None = None) -> PlotItem:
        from sopran.core.plotting import line

        self._raise_if_placeholder_visualization()
        return line(self.to_xarray(), x=x, name=name or self.name)

    def lines(
        self,
        *,
        x: str = "time",
        components: str | tuple[str, ...] | list[str] | None = None,
        component_dim: str = "component",
        name: str | None = None,
    ) -> PlotItem:
        from sopran.core.plotting import lines

        self._raise_if_placeholder_visualization()
        return lines(
            self.to_xarray(),
            x=x,
            components=components,
            component_dim=component_dim,
            name=name or self.name,
        )

    def histogram(self, *, bins: int | str = 50, name: str | None = None) -> PlotItem:
        from sopran.core.plotting import histogram

        self._raise_if_placeholder_visualization()
        return histogram(self.to_xarray(), bins=bins, name=name or self.name)

    def pitch_spectrogram(
        self,
        *,
        x: str = "time",
        pitch_dim: str = "pitch_angle",
        energy_dim: str = "energy",
        energy: Any | None = None,
        reduction: str = "sum",
        log_color: bool | None = None,
        yscale: str | None = None,
        ylim: tuple[float, float] | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        name: str | None = None,
    ) -> PlotItem:
        from sopran.core.plotting import spectrogram

        self._raise_if_placeholder_visualization()
        array = self.to_xarray()
        dims = set(_dims(array))
        if pitch_dim not in dims and "look" in dims:
            raise ValueError(
                "pitch_spectrogram requires pitch_angle-binned data; this array has "
                "detector 'look' bins. Convert them first with the endpoint's "
                "pitch_angle_spectrum(time, magnetic_field=...)."
            )
        _require_dims(array, (x, pitch_dim), "pitch_spectrogram")
        if energy is not None:
            array = _select_coordinate_range(array, energy_dim, energy)
        reduce_dims = tuple(dim for dim in _dims(array) if dim not in {x, pitch_dim})
        if reduce_dims:
            array = _reduce_xarray(array, reduce_dims, reduction)
        return spectrogram(
            array,
            x=x,
            y=pitch_dim,
            name=name or f"{self.name}_pitch",
            value_label=_label_with_units(self.name, self.schema.units),
            log_color=self._log_color(log_color),
            yscale=yscale or self.schema.default_yscale(pitch_dim),
            ylim=ylim,
            vmin=vmin,
            vmax=vmax,
        )

    def energy_spectrogram(
        self,
        *,
        x: str = "time",
        energy_dim: str = "energy",
        pitch_dim: str = "pitch_angle",
        pitch: Any | None = None,
        reduction: str = "sum",
        log_color: bool | None = None,
        yscale: str | None = None,
        ylim: tuple[float, float] | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        name: str | None = None,
    ) -> PlotItem:
        from sopran.core.plotting import spectrogram

        self._raise_if_placeholder_visualization()
        array = self.to_xarray()
        _require_dims(array, (x, energy_dim), "energy_spectrogram")
        if pitch is not None:
            array = _select_coordinate_range(array, pitch_dim, pitch)
        reduce_dims = tuple(dim for dim in _dims(array) if dim not in {x, energy_dim})
        if reduce_dims:
            array = _reduce_xarray(array, reduce_dims, reduction)
        return spectrogram(
            array,
            x=x,
            y=energy_dim,
            name=name or f"{self.name}_energy",
            value_label=_label_with_units(self.name, self.schema.units),
            log_color=self._log_color(log_color),
            yscale=yscale or self.schema.default_yscale(energy_dim),
            ylim=ylim,
            vmin=vmin,
            vmax=vmax,
        )

    def quicklook(
        self,
        name: str | None = None,
        *,
        root: str | Path = ".",
        formats: tuple[str, ...] = ("png",),
        backend: str = "matplotlib",
        x: str = "time",
        y: str | None = None,
        log_color: bool | None = None,
        yscale: str | None = None,
        ylim: tuple[float, float] | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        reduce_dims: tuple[str, ...] | None = None,
        reduction: str = "sum",
        frame: str | None = None,
        aggregation: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        context: Any | None = None,
        figsize: tuple[float, float] | None = None,
        configure: Any | None = None,
        mode: PlotMode = "auto",
        pitch: Any | None = None,
        energy: Any | None = None,
    ) -> QuicklookResult:
        from sopran.core.plotting import stack

        self._raise_if_placeholder_visualization()
        quicklook_name = name or self.name
        items = (
            (
                self.spectrogram(
                    x=x,
                    y=y,
                    log_color=log_color,
                    yscale=yscale,
                    ylim=ylim,
                    vmin=vmin,
                    vmax=vmax,
                    reduce_dims=reduce_dims,
                    reduction=reduction,
                ),
            )
            if y is not None
            else self.plot_items(
                mode=mode,
                x=x,
                pitch=pitch,
                energy=energy,
                log_color=log_color,
                yscale=yscale,
                ylim=ylim,
                vmin=vmin,
                vmax=vmax,
                reduction=reduction,
            )
        )
        return stack(*items).quicklook(
            quicklook_name,
            root=root,
            formats=formats,
            backend=backend,  # type: ignore[arg-type]
            dataset_id=self.name,
            time_range=self.time,
            frame=frame or self.schema.frame,
            aggregation=aggregation,
            metadata=_metadata_with_operations(metadata, self.operations),
            context=context,
            figsize=figsize,
            configure=configure,
        )

    def spectrogram(
        self,
        *,
        y: str,
        x: str = "time",
        name: str | None = None,
        reduce_dims: tuple[str, ...] | None = None,
        reduction: str = "sum",
        log_color: bool | None = None,
        yscale: str | None = None,
        ylim: tuple[float, float] | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
    ) -> PlotItem:
        from sopran.core.plotting import spectrogram

        self._raise_if_placeholder_visualization()
        array = self.to_xarray()
        if reduce_dims is None and hasattr(array, "dims"):
            kept = {x, *_axis_dims(array, y)}
            reduce_dims = tuple(dim for dim in array.dims if dim not in kept)
        if reduce_dims:
            array = getattr(array, reduction)(reduce_dims)
        resolved_name = name or self.name
        return spectrogram(
            array,
            x=x,
            y=y,
            name=resolved_name,
            value_label=_label_with_units(resolved_name, self.schema.units),
            log_color=self._log_color(log_color),
            yscale=yscale or self.schema.default_yscale(y),
            ylim=ylim,
            vmin=vmin,
            vmax=vmax,
        )

    def _with_xarray(
        self,
        array: Any,
        *,
        operation: dict[str, Any] | None = None,
    ) -> SopranArray:
        name = str(getattr(array, "name", None) or self.name)
        dims = tuple(str(dim) for dim in getattr(array, "dims", self.schema.dims))
        schema = replace(self.schema, name=name, dims=dims)
        operations = self.operations if operation is None else (*self.operations, operation)
        return SopranArray(
            name=name,
            time=self.time,
            schema=schema,
            files=self.files,
            operations=operations,
            xr=array,
        )

    def _log_color(self, log_color: bool | None) -> bool:
        """Explicit choice, else the schema's ``log_scale`` hint."""

        return self.schema.log_scale if log_color is None else bool(log_color)

    def _raise_if_placeholder_visualization(self) -> None:
        attrs = getattr(self.to_xarray(), "attrs", {})
        if str(attrs.get("physical_validity", "")) != "placeholder":
            return
        calibration_status = attrs.get("calibration_status", "unknown")
        hint = attrs.get("usage_hint") or "Load the calibrated product instead."
        raise ValueError(
            f"{self.name} is an uncalibrated placeholder "
            f"(calibration_status={calibration_status!r}) and cannot be plotted. {hint}"
        )


def rebin(
    data: Any,
    axis: str | None = None,
    bins: Any | None = None,
    *,
    reduction: RebinReduction = "sum",
) -> Any:
    if isinstance(data, SopranArray):
        return data.rebin(axis=axis, bins=bins, reduction=reduction)
    if axis is None and isinstance(bins, Mapping):
        result = data
        for mapped_axis, mapped_bins in bins.items():
            result = rebin(result, axis=str(mapped_axis), bins=mapped_bins, reduction=reduction)
        return result
    if axis is None:
        raise TypeError("rebin() requires axis=... unless bins is an axis-to-bins mapping")
    return _rebin_xarray(data, axis=axis, bins=bins, reduction=reduction)


@dataclass(frozen=True)
class SopranArrayResampler:
    parent: SopranArray
    resampler: Any
    parameters: dict[str, Any]

    def mean(self, *args: Any, **kwargs: Any) -> SopranArray:
        return self._reduce("mean", *args, **kwargs)

    def sum(self, *args: Any, **kwargs: Any) -> SopranArray:
        return self._reduce("sum", *args, **kwargs)

    def median(self, *args: Any, **kwargs: Any) -> SopranArray:
        return self._reduce("median", *args, **kwargs)

    def max(self, *args: Any, **kwargs: Any) -> SopranArray:
        return self._reduce("max", *args, **kwargs)

    def first(self, *args: Any, **kwargs: Any) -> SopranArray:
        return self._reduce("first", *args, **kwargs)

    def last(self, *args: Any, **kwargs: Any) -> SopranArray:
        return self._reduce("last", *args, **kwargs)

    def _reduce(self, method: str, *args: Any, **kwargs: Any) -> SopranArray:
        reduction = getattr(self.resampler, method)
        return self.parent._with_xarray(
            reduction(*args, **kwargs),
            operation={
                "operation": "resample",
                "parameters": dict(self.parameters),
                "reducer": method,
            },
        )


def _metadata_with_operations(
    metadata: dict[str, Any] | None,
    operations: tuple[dict[str, Any], ...],
) -> dict[str, Any] | None:
    if not operations:
        return metadata
    merged = dict(metadata or {})
    merged.setdefault("operations", [dict(operation) for operation in operations])
    return merged


def _dims(array: Any) -> tuple[str, ...]:
    return tuple(str(dim) for dim in getattr(array, "dims", ()))


def _plot_x(array: Any, requested: str) -> str:
    dims = _dims(array)
    if requested in dims or not dims:
        return requested
    return dims[0]


def _line_x(array: Any, requested: str) -> str:
    return _plot_x(array, requested)


def _axis_dims(array: Any, name: str) -> tuple[str, ...]:
    """Dimensions spanned by ``name``: itself, or those of a non-dimension coordinate."""

    if name in _dims(array):
        return (name,)
    coords = getattr(array, "coords", {})
    if name in coords:
        return tuple(str(dim) for dim in coords[name].dims)
    return (name,)


def _infer_spectrogram_y(array: Any, *, x: str) -> str:
    dims = _dims(array)
    coords = getattr(array, "coords", {})
    for preferred in ("energy", "pitch_angle", "look"):
        if preferred in dims and preferred != x:
            return preferred
        if preferred not in dims and preferred in coords:
            coord_dims = tuple(str(dim) for dim in coords[preferred].dims)
            if len(coord_dims) == 2 and x in coord_dims:
                return preferred
    for dim in dims:
        if dim != x:
            return dim
    raise ValueError("spectrogram requires at least two dimensions")


def _numeric_coord_values(array: Any, dim: str, np: Any) -> Any:
    if hasattr(array, "coords") and dim in array.coords:
        values = array.coords[dim].values
    else:
        values = np.arange(array.shape[array.dims.index(dim)])
    try:
        return np.asarray(values, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"peak_trace requires numeric coordinate values for {dim}") from exc


def _coord_units(array: Any, dim: str) -> str | None:
    if hasattr(array, "coords") and dim in array.coords:
        units = getattr(array.coords[dim], "attrs", {}).get("units")
        if units is not None:
            return str(units)
    return None


def _label_with_units(name: str, units: str | None) -> str:
    if units is None or units == "":
        return name
    return f"{name} [{units}]"


def _peak_indices(
    row: Any,
    np: Any,
    *,
    method: str,
    max_peaks: int,
    min_value: float | None,
    min_prominence: float | None,
) -> Any:
    if method == "prominence" or min_prominence is not None:
        candidates = _prominent_peak_indices(row, np, min_prominence=min_prominence)
    else:
        candidates = np.flatnonzero(np.isfinite(row))
    if min_value is not None:
        candidates = candidates[row[candidates] >= min_value]
    if candidates.size == 0:
        return candidates
    order = np.argsort(row[candidates])[::-1]
    return candidates[order[:max_peaks]]


def _prominent_peak_indices(row: Any, np: Any, *, min_prominence: float | None) -> Any:
    try:
        from scipy.signal import find_peaks  # type: ignore[import-untyped]
    except ImportError as exc:
        raise BackendError(
            "scipy is required for peak_trace(method='prominence'). "
            'Use method=\'max\' or install it with: pip install "sopran[analysis]"'
        ) from exc
    finite_row = np.asarray(row, dtype=float)
    finite_row = np.where(np.isfinite(finite_row), finite_row, -np.inf)
    peaks, _ = find_peaks(finite_row, prominence=min_prominence)
    return peaks


def _require_dims(array: Any, required: tuple[str, ...], method: str) -> None:
    dims = set(_dims(array))
    missing = [dim for dim in required if dim not in dims]
    if missing:
        raise ValueError(
            f"{method} requires dimensions {', '.join(required)}; "
            f"missing {', '.join(missing)}"
        )


def _select_coordinate_range(array: Any, dim: str, selection: Any) -> Any:
    _require_dims(array, (dim,), "coordinate range selection")
    if isinstance(selection, slice):
        return array.sel({dim: selection})
    try:
        start, stop = selection
    except TypeError as exc:
        raise TypeError("range selection must be a slice or a two-value tuple") from exc
    if start > stop:
        start, stop = stop, start
    return array.sel({dim: slice(start, stop)})


def _reduce_xarray(array: Any, dims: tuple[str, ...], reduction: str) -> Any:
    reducer = getattr(array, reduction, None)
    if not callable(reducer):
        raise ValueError(f"Unsupported reduction: {reduction}")
    return reducer(dims)


def _rebin_xarray(
    array: Any,
    *,
    axis: str,
    bins: Any,
    reduction: RebinReduction,
) -> Any:
    import numpy as np
    import xarray as xr

    edges = _validate_bin_edges(bins, np)
    dims = _dims(array)
    if axis not in dims:
        raise ValueError(f"rebin axis has no {axis!r} dimension")
    axis_index = dims.index(axis)
    coordinates = _rebin_coord_values(array, axis, np)
    if coordinates.shape[0] != int(array.shape[axis_index]):
        raise ValueError(
            f"rebin coordinate {axis!r} length {coordinates.shape[0]} does not match "
            f"axis length {array.shape[axis_index]}"
        )

    values = np.asarray(array.values)
    moved = np.moveaxis(values, axis_index, -1)
    rebinned_moved = np.empty((*moved.shape[:-1], edges.size - 1), dtype=float)
    for index, (left, right) in enumerate(zip(edges[:-1], edges[1:], strict=True)):
        if index == edges.size - 2:
            mask = (coordinates >= left) & (coordinates <= right)
        else:
            mask = (coordinates >= left) & (coordinates < right)
        rebinned_moved[..., index] = _reduce_rebin_values(
            moved[..., mask],
            reduction=reduction,
            np=np,
        )
    rebinned_values = np.moveaxis(rebinned_moved, -1, axis_index)
    coords = _rebin_coords(array, axis=axis, edges=edges, np=np)
    attrs = dict(getattr(array, "attrs", {}))
    attrs["rebin_axis"] = axis
    attrs["rebin_reduction"] = reduction
    return xr.DataArray(
        rebinned_values,
        dims=dims,
        coords=coords,
        name=getattr(array, "name", None),
        attrs=attrs,
    )


def _validate_bin_edges(bins: Any, np: Any) -> Any:
    if bins is None:
        raise TypeError("rebin() requires bins=...")
    try:
        edges = np.asarray(bins, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError("rebin bins must be numeric") from exc
    if edges.ndim != 1 or edges.size < 2:
        raise ValueError("rebin bins must be a one-dimensional sequence with at least 2 edges")
    if not np.isfinite(edges).all():
        raise ValueError("rebin bins must be finite")
    if not np.all(np.diff(edges) > 0):
        raise ValueError("rebin bins must be strictly increasing")
    return edges


def _bin_edges_list(bins: Any) -> list[float]:
    import numpy as np

    return [float(value) for value in _validate_bin_edges(bins, np)]


def _rebin_coord_values(array: Any, axis: str, np: Any) -> Any:
    if hasattr(array, "coords") and axis in array.coords:
        raw_values = array.coords[axis].values
    else:
        raw_values = np.arange(array.shape[_dims(array).index(axis)])
    try:
        return np.asarray(raw_values, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"rebin requires numeric coordinate values for {axis}") from exc


def _reduce_rebin_values(values: Any, *, reduction: RebinReduction, np: Any) -> Any:
    if values.shape[-1] == 0:
        if reduction == "count":
            return np.zeros(values.shape[:-1], dtype=float)
        return np.full(values.shape[:-1], np.nan, dtype=float)
    finite = np.isfinite(values)
    if reduction == "count":
        return np.sum(finite, axis=-1).astype(float)
    any_finite = np.any(finite, axis=-1)
    if reduction == "sum":
        reduced = np.nansum(values, axis=-1)
    elif reduction == "mean":
        with np.errstate(invalid="ignore"):
            reduced = np.nanmean(values, axis=-1)
    elif reduction == "median":
        with np.errstate(invalid="ignore"):
            reduced = np.nanmedian(values, axis=-1)
    elif reduction == "min":
        with np.errstate(invalid="ignore"):
            reduced = np.nanmin(values, axis=-1)
    elif reduction == "max":
        with np.errstate(invalid="ignore"):
            reduced = np.nanmax(values, axis=-1)
    else:
        raise ValueError(f"Unsupported rebin reduction: {reduction}")
    return np.where(any_finite, reduced, np.nan)


def _rebin_coords(array: Any, *, axis: str, edges: Any, np: Any) -> dict[str, Any]:
    centers = (edges[:-1] + edges[1:]) / 2.0
    coords: dict[str, Any] = {}
    for coord_name, coord in getattr(array, "coords", {}).items():
        if coord_name == axis:
            continue
        coord_dims = tuple(str(dim) for dim in getattr(coord, "dims", ()))
        if axis in coord_dims:
            continue
        coords[str(coord_name)] = coord
    axis_attrs = _coord_attrs(array, axis)
    axis_attrs["bin_edges"] = [float(edge) for edge in edges]
    coords[axis] = (axis, centers, axis_attrs)
    edge_attrs = _coord_attrs(array, axis)
    edge_attrs["description"] = f"{axis} rebin edge"
    coords[f"{axis}_bin_left"] = (axis, edges[:-1], dict(edge_attrs))
    coords[f"{axis}_bin_right"] = (axis, edges[1:], dict(edge_attrs))
    return coords


def _coord_attrs(array: Any, axis: str) -> dict[str, Any]:
    if hasattr(array, "coords") and axis in array.coords:
        return dict(getattr(array.coords[axis], "attrs", {}))
    return {}


def ensure_polars_row_limit(
    rows: int,
    *,
    name: str,
    max_rows: int | None = DEFAULT_MAX_POLARS_ROWS,
    allow_large: bool = False,
) -> None:
    if max_rows is None or allow_large or rows <= max_rows:
        return
    raise ValueError(
        f"{name}.to_polars() would create {rows} rows. "
        "Use to_xarray() for dense multidimensional data, reduce a dimension first, "
        "or pass allow_large=True if this long table is intentional."
    )


def _resolve_polars_layout(values: Any, layout: PolarsLayout) -> Literal["array", "long"]:
    if layout == "auto":
        return "array" if getattr(values, "ndim", 0) >= 3 else "long"
    if layout in ("array", "long"):
        return layout
    raise ValueError("layout must be 'auto', 'array', or 'long'")


def _data_array_to_array_polars(array: Any, name: str, np: Any, pl: Any) -> Any:
    values = np.asarray(array.values)
    if values.ndim < 2:
        return _data_array_to_long_polars(array, name, np, pl)

    dims = tuple(array.dims)
    leading_dim = dims[0]
    leading_values = (
        np.asarray(array.coords[leading_dim].values)
        if hasattr(array, "coords") and leading_dim in array.coords
        else np.arange(values.shape[0])
    )
    dtype = pl.Array(_polars_inner_dtype(values, np, pl), shape=values.shape[1:])
    return pl.DataFrame(
        {
            leading_dim: leading_values,
            name: pl.Series(name, values, dtype=dtype),
        }
    )


def _data_array_to_long_polars(array: Any, name: str, np: Any, pl: Any) -> Any:
    dims = tuple(array.dims)
    values = np.asarray(array.values)
    columns: dict[str, Any] = {}
    for axis, dim in enumerate(dims):
        coord_values = (
            np.asarray(array.coords[dim].values)
            if hasattr(array, "coords") and dim in array.coords
            else np.arange(values.shape[axis])
        )
        repeat = int(np.prod(values.shape[axis + 1 :], dtype=int))
        tile = int(np.prod(values.shape[:axis], dtype=int))
        columns[dim] = np.tile(np.repeat(coord_values, repeat), tile)
    columns[name] = values.reshape(-1)
    return pl.DataFrame(columns)


def _polars_inner_dtype(values: Any, np: Any, pl: Any) -> Any:
    dtype = np.asarray(values).dtype
    if np.issubdtype(dtype, np.floating):
        return pl.Float32 if dtype == np.dtype("float32") else pl.Float64
    if np.issubdtype(dtype, np.signedinteger):
        if dtype.itemsize <= 1:
            return pl.Int8
        if dtype.itemsize <= 2:
            return pl.Int16
        if dtype.itemsize <= 4:
            return pl.Int32
        return pl.Int64
    if np.issubdtype(dtype, np.unsignedinteger):
        if dtype.itemsize <= 1:
            return pl.UInt8
        if dtype.itemsize <= 2:
            return pl.UInt16
        if dtype.itemsize <= 4:
            return pl.UInt32
        return pl.UInt64
    if np.issubdtype(dtype, np.bool_):
        return pl.Boolean
    return pl.Object
