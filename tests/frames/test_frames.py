from __future__ import annotations

import sys
import types

import numpy as np
import pytest

import sopran as spn
from sopran.core.data import SopranArray


def test_frame_context_records_backend_and_kernel_metadata() -> None:
    context = spn.FrameContext(
        spice_kernels=("kernels/naif0012.tls", "kernels/moon_pa_de421_1900-2050.bpc"),
        time_scale="utc",
    )

    metadata = context.metadata()

    assert metadata["time_scale"] == "utc"
    assert metadata["spice_kernels"] == [
        "kernels/naif0012.tls",
        "kernels/moon_pa_de421_1900-2050.bpc",
    ]
    assert "spiceypy" in metadata["available_backends"]
    assert "spacepy" in metadata["available_backends"]
    assert metadata["implemented_backends"]["identity"] == "built-in"
    assert "spiceypy" in metadata["implemented_backends"]


def test_frame_context_plan_distinguishes_implemented_planned_and_unavailable() -> None:
    context = spn.FrameContext()

    identity = context.plan("MOON_ME", "MOON_ME").metadata()
    spice = context.plan("MOON_ME", "SSE").metadata()
    planned = context.plan("GSE", "GSM").metadata()
    unavailable = context.plan("MOON_ME", "SSE", backend="experimental").metadata()

    assert identity["status"] == "applied"
    assert identity["backend_available"] is True
    assert spice["status"] == "implemented"
    assert isinstance(spice["backend_available"], bool)
    assert planned["status"] == "planned"
    assert isinstance(planned["backend_available"], bool)
    assert unavailable["status"] == "unavailable"
    assert unavailable["backend_available"] is False


def test_sopran_array_identity_transform_preserves_values_and_records_provenance() -> None:
    xr = pytest.importorskip("xarray")
    array = xr.DataArray(
        [[-2.61, 2.98, -1.09]],
        dims=("time", "component"),
        coords={"time": ["2008-01-01T00:00:00Z"], "component": ["x", "y", "z"]},
        name="magnetic_field",
        attrs={"units": "nT", "frame": "MOON_ME"},
    )
    field = SopranArray(
        name="magnetic_field",
        time=spn.day("2008-01-01"),
        schema=spn.VariableSchema(
            name="magnetic_field",
            dims=("time", "component"),
            units="nT",
            frame="MOON_ME",
        ),
        xr=array,
    )

    transformed = field.transform("moon_me", context=spn.FrameContext())

    assert transformed.schema.frame == "MOON_ME"
    assert transformed.to_xarray().attrs["frame"] == "MOON_ME"
    assert transformed.to_xarray().values.tolist() == [[-2.61, 2.98, -1.09]]
    assert transformed.to_xarray().attrs["frame_transform"]["backend"] == "identity"
    assert transformed.metadata["operations"][0]["operation"] == "frame_transform"


def test_frame_context_rejects_unimplemented_non_identity_transform() -> None:
    xr = pytest.importorskip("xarray")
    field = SopranArray(
        name="magnetic_field",
        time=spn.day("2008-01-01"),
        schema=spn.VariableSchema(
            name="magnetic_field",
            dims=("time", "component"),
            units="nT",
            frame="MOON_ME",
        ),
        xr=xr.DataArray(
            [[-2.61, 2.98, -1.09]],
            dims=("time", "component"),
            coords={"time": ["2008-01-01T00:00:00Z"], "component": ["x", "y", "z"]},
            name="magnetic_field",
            attrs={"units": "nT", "frame": "MOON_ME"},
        ),
    )

    with pytest.raises(spn.FrameTransformError, match="MOON_ME -> GSE"):
        field.transform("GSE", context=spn.FrameContext())


def test_frame_context_transforms_identity_vectors_without_spice() -> None:
    import numpy as np

    vectors = np.array([[1.0, 2.0, 3.0], [-1.0, 0.0, 4.0]])

    transformed = spn.FrameContext().transform_vectors(
        vectors,
        times=["2008-01-01T00:00:00", "2008-01-01T00:00:01"],
        source_frame="SELENE_M_SPACECRAFT",
        target_frame="selene_m_spacecraft",
    )

    assert transformed.tolist() == vectors.tolist()


def test_frame_context_non_identity_vector_transform_reports_spice_setup() -> None:
    import numpy as np

    with pytest.raises(spn.FrameTransformError, match="SELENE_M_SPACECRAFT -> MOON_ME"):
        spn.FrameContext().transform_vectors(
            np.array([[1.0, 0.0, 0.0]]),
            times=["2008-01-01T00:00:00"],
            source_frame="SELENE_M_SPACECRAFT",
            target_frame="MOON_ME",
        )


def test_frame_context_spice_transform_uses_spice_compatible_utc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, object]] = []
    fake_spice = types.ModuleType("spiceypy")

    def furnsh(path: str) -> None:
        calls.append(("furnsh", path))

    def utc2et(value: str) -> float:
        timestamp = value.removesuffix(" UTC")
        if "T" in timestamp or ".123456789" in timestamp:
            raise ValueError(f"not SPICE-compatible: {value}")
        calls.append(("utc2et", value))
        return 123.0

    def pxform(source_frame: str, target_frame: str, et: float):
        calls.append(("pxform", (source_frame, target_frame, et)))
        return np.eye(3)

    fake_spice.furnsh = furnsh  # type: ignore[attr-defined]
    fake_spice.utc2et = utc2et  # type: ignore[attr-defined]
    fake_spice.pxform = pxform  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "spiceypy", fake_spice)

    transformed = spn.FrameContext(spice_kernels=("naif0012.tls",)).transform_vectors(
        np.asarray([[1.0, 2.0, 3.0]]),
        times=np.asarray(["2008-01-01T00:00:08.123456789"], dtype="datetime64[ns]"),
        source_frame="SELENE_M_SPACECRAFT",
        target_frame="MOON_ME",
    )

    np.testing.assert_allclose(transformed, np.asarray([[1.0, 2.0, 3.0]]))
    assert calls == [
        ("furnsh", "naif0012.tls"),
        ("utc2et", "2008-01-01 00:00:08.123456 UTC"),
        ("pxform", ("SELENE_M_SPACECRAFT", "MOON_ME", 123.0)),
    ]


def test_frame_context_spice_transform_can_mask_ck_gaps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_spice = types.ModuleType("spiceypy")
    resets: list[bool] = []

    fake_spice.furnsh = lambda _path: None  # type: ignore[attr-defined]
    fake_spice.utc2et = (  # type: ignore[attr-defined]
        lambda value: 1.0 if "00:00:01" in value else 0.0
    )

    def pxform(_source: str, _target: str, et: float):
        if et == 1.0:
            raise RuntimeError("CK coverage gap")
        return np.eye(3)

    fake_spice.pxform = pxform  # type: ignore[attr-defined]
    fake_spice.reset = lambda: resets.append(True)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "spiceypy", fake_spice)

    transformed = spn.FrameContext(spice_kernels=("selene.bc",)).transform_vectors(
        np.asarray([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]),
        times=("2008-01-01T00:00:00", "2008-01-01T00:00:01"),
        source_frame="MOON_ME",
        target_frame="SELENE_M_SPACECRAFT",
        missing="nan",
    )

    np.testing.assert_allclose(transformed[0], [1.0, 2.0, 3.0])
    assert np.isnan(transformed[1]).all()
    assert resets == [True]


def _fake_spice_with_ephemeris(calls: list[tuple[str, object]]) -> types.ModuleType:
    """Identity rotations; the Earth sits 384,400 km along -x of the Moon."""

    fake_spice = types.ModuleType("spiceypy")
    fake_spice.furnsh = lambda _path: None  # type: ignore[attr-defined]
    fake_spice.utc2et = lambda _value: 0.0  # type: ignore[attr-defined]

    def str2et(value: str) -> float:
        calls.append(("str2et", value))
        return 0.0

    def pxform(source_frame: str, target_frame: str, _et: float):
        calls.append(("pxform", (source_frame, target_frame)))
        return np.eye(3)

    def spkpos(target: str, _et: float, frame: str, abcorr: str, observer: str):
        calls.append(("spkpos", (target, frame, abcorr, observer)))
        assert (target, observer) == ("EARTH", "MOON")
        return np.asarray([-384_400.0, 0.0, 0.0]), 1.28

    fake_spice.str2et = str2et  # type: ignore[attr-defined]
    fake_spice.pxform = pxform  # type: ignore[attr-defined]
    fake_spice.spkpos = spkpos  # type: ignore[attr-defined]
    return fake_spice


def _vector_array(name: str, values: list[list[float]], *, units: str, frame: str) -> SopranArray:
    xr = pytest.importorskip("xarray")
    array = xr.DataArray(
        values,
        dims=("time", "component"),
        coords={
            "time": np.asarray(["2008-01-01T00:00:00"] * len(values), dtype="datetime64[ns]"),
            "component": ["x", "y", "z"],
        },
        name=name,
        attrs={"units": units, "frame": frame},
    )
    return SopranArray(
        name=name,
        time=spn.day("2008-01-01"),
        schema=spn.VariableSchema(
            name=name, dims=("time", "component"), units=units, frame=frame
        ),
        xr=array,
    )


def test_position_transform_moves_geocentric_gse_to_the_moon_centred_sse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, object]] = []
    monkeypatch.setitem(sys.modules, "spiceypy", _fake_spice_with_ephemeris(calls))
    position = _vector_array("position", [[380_000.0, 1_000.0, 0.0]], units="km", frame="GSE")

    moved = position.transform("SSE", context=spn.FrameContext(spice_kernels=("de421.bsp",)))

    np.testing.assert_allclose(moved.to_xarray().values, [[-4_400.0, 1_000.0, 0.0]])
    attrs = moved.to_xarray().attrs
    assert attrs["origin"] == "MOON"
    assert attrs["frame_transform"]["origin"] == {
        "source": "EARTH",
        "target": "MOON",
        "shifted": True,
    }
    assert moved.metadata["operations"][-1]["parameters"]["origin"]["shifted"] is True
    assert ("spkpos", ("EARTH", "SSE", "NONE", "MOON")) in calls


def test_position_in_metres_is_shifted_in_its_own_units(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, object]] = []
    monkeypatch.setitem(sys.modules, "spiceypy", _fake_spice_with_ephemeris(calls))
    position = _vector_array("position", [[384_400_000.0, 0.0, 0.0]], units="m", frame="GSE")

    moved = position.transform("SSE", context=spn.FrameContext())

    np.testing.assert_allclose(moved.to_xarray().values, [[0.0, 0.0, 0.0]], atol=1e-6)


def test_free_vectors_rotate_without_moving_the_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, object]] = []
    monkeypatch.setitem(sys.modules, "spiceypy", _fake_spice_with_ephemeris(calls))
    field = _vector_array("magnetic_field", [[1.0, 2.0, 3.0]], units="nT", frame="GSE")

    rotated = field.transform("SSE", context=spn.FrameContext())

    np.testing.assert_allclose(rotated.to_xarray().values, [[1.0, 2.0, 3.0]])
    assert "origin" not in rotated.to_xarray().attrs
    assert not any(call[0] == "spkpos" for call in calls)


def test_position_without_a_known_origin_is_not_guessed(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, object]] = []
    monkeypatch.setitem(sys.modules, "spiceypy", _fake_spice_with_ephemeris(calls))
    position = _vector_array("position", [[1.0, 0.0, 0.0]], units="km", frame="J2000")

    with pytest.raises(spn.FrameTransformError, match="origin"):
        position.transform("MOON_ME", context=spn.FrameContext())


def test_non_utc_time_scale_is_passed_to_spice(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, object]] = []
    monkeypatch.setitem(sys.modules, "spiceypy", _fake_spice_with_ephemeris(calls))

    spn.FrameContext(time_scale="ET").transform_vectors(
        np.asarray([[1.0, 0.0, 0.0]]),
        times=np.asarray(["2008-01-01T00:00:00"], dtype="datetime64[ns]"),
        source_frame="GSE",
        target_frame="SSE",
    )

    assert ("str2et", "2008-01-01 00:00:00 TDB") in calls


def test_unknown_time_scale_is_rejected() -> None:
    with pytest.raises(spn.ConfigError, match="time_scale"):
        spn.FrameContext(time_scale="banana")


def test_sse_and_gse_transforms_load_the_sopran_frame_kernel() -> None:
    from sopran.frames import SOPRAN_FRAME_KERNEL

    plan = spn.FrameContext(spice_kernels=("moon.bpc",)).plan("SSE", "MOON_ME")

    assert plan.spice_kernels[-1] == SOPRAN_FRAME_KERNEL
    assert SOPRAN_FRAME_KERNEL.is_file()
    assert plan.metadata()["spice_kernels"][-1] == "package:sopran/frames/sopran_frames.tf"
    assert spn.FrameContext().plan("MOON_ME", "MOON_PA").spice_kernels == ()


def test_frame_labels_without_a_definition_are_not_planned_as_implemented() -> None:
    context = spn.FrameContext()

    assert context.plan("SEL", "MOON_ME").status == "unavailable"
    assert context.plan("SELENE_M_SPACECRAFT", "MOON_ME").status == "needs_kernel_frame"
    with pytest.raises(spn.FrameTransformError, match="no single frame definition"):
        context.transform_vectors(
            [1.0, 0.0, 0.0], times="2008-01-01", source_frame="SEL", target_frame="MOON_ME"
        )


def test_sopran_frame_kernel_matches_the_spedas_sse_definition() -> None:
    """SSE: X Moon->Sun, Y = ecliptic north x X, Z = X x Y (SPEDAS gse2sse/sse2sel)."""

    spiceypy = pytest.importorskip("spiceypy")
    from pathlib import Path

    from sopran.frames import SOPRAN_FRAME_KERNEL

    root = Path(spn.Store().root or ".") / "raw"
    candidates = [
        root / "spice" / "naif-generic-kernels" / "generic_kernels",
        root / "spice" / "kernels" / "generic_kernels",
    ]
    base = next((path for path in candidates if (path / "spk/planets").exists()), None)
    lsk = None if base is None else base / "lsk/naif0012.tls"
    spk = None
    if base is not None:
        spk = next((base / "spk/planets").rglob("de421.bsp"), None)
    if lsk is None or spk is None or not lsk.exists():
        pytest.skip("NAIF generic kernels are not in the local Store")
    spiceypy.kclear()
    try:
        for kernel in (lsk, spk, SOPRAN_FRAME_KERNEL):
            spiceypy.furnsh(str(kernel))
        et = spiceypy.utc2et("2011-07-01T12:00:00")
        moon_sun, _ = spiceypy.spkpos("SUN", et, "J2000", "NONE", "MOON")
        x = moon_sun / np.linalg.norm(moon_sun)
        pole = spiceypy.pxform("SOPRAN_ECLIPDATE", "J2000", et) @ np.array([0.0, 0.0, 1.0])
        y = np.cross(pole, x)
        y /= np.linalg.norm(y)
        expected = np.vstack([x, y, np.cross(x, y)])
        np.testing.assert_allclose(spiceypy.pxform("J2000", "SSE", et), expected, atol=1e-12)
    finally:
        spiceypy.kclear()
