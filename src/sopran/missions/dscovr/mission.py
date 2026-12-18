"""DSCOVR magnetometer, Faraday cup and orbit data at L1 from NASA SPDF.

Variable names, units, fill values and time tags follow the CDAWeb master CDFs
``dscovr_h0_mag_00000000_v01``, ``dscovr_h1_fc_00000000_v01`` and
``dscovr_orbit_pre_00000000_v01``:

- MAG ``Epoch1`` is "Time, centered" for 1-second averages; ``FLAG1`` is 0 for good data.
- FC ``Epoch`` has a one-minute cadence and ``Time_PB5`` is "Time, centered"; the
  moments are fits to one-minute integrated spectra; ``DQF`` is 0 good, 1 bad.
- The predicted orbit gives the spacecraft and the Moon in GSE (km).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from sopran.core.schema import VariableSchema
from sopran.missions._spdf_daily import (
    SpdfDailyMission,
    SpdfField,
    SpdfInstrument,
    SpdfInstrumentSpec,
    SpdfMissionSpec,
    SpdfProduct,
    spdf_variable,
)

if TYPE_CHECKING:
    from sopran.missions._spdf_daily import SpdfVariable

_XYZ = ("time", "component")

MAG_PRODUCT = SpdfProduct(
    "dscovr_h0_mag", "h0/mag", coverage_start="2015-06-08", quality_variable="FLAG1"
)
FC_PRODUCT = SpdfProduct(
    "dscovr_h1_fc", "h1/faraday_cup", coverage_start="2016-06-03", quality_variable="DQF"
)
ORBIT_PRODUCT = SpdfProduct("dscovr_orbit_pre", "orbit/pre_or")


def _mag(
    name: str, dims: tuple[str, ...], description: str, frame: str | None = None
) -> VariableSchema:
    return spdf_variable(
        name,
        dims,
        "nT",
        description,
        time_reference="interval_center",
        integration_seconds=1.0,
        frame=frame,
        quality=True,
    )


def _fc(
    name: str, dims: tuple[str, ...], units: str, description: str, frame: str | None = None
) -> VariableSchema:
    return spdf_variable(
        name,
        dims,
        units,
        description,
        time_reference="interval_center",
        integration_seconds=60.0,
        frame=frame,
        quality=True,
    )


def _orbit(name: str, description: str) -> VariableSchema:
    return spdf_variable(name, _XYZ, "km", description, time_reference="instant", frame="GSE")


MAG = SpdfInstrumentSpec(
    "mag",
    "DSCOVR MAG",
    (
        SpdfField(
            _mag("magnetic_field", _XYZ, "MAG 1-second mean magnetic field vector.", "GSE"),
            "B1GSE",
            MAG_PRODUCT,
        ),
        SpdfField(
            _mag("magnetic_field_magnitude", ("time",), "MAG 1-second mean field magnitude."),
            "B1F1",
            MAG_PRODUCT,
        ),
        SpdfField(
            _mag("magnetic_field_rtn", _XYZ, "MAG 1-second mean magnetic field vector.", "RTN"),
            "B1RTN",
            MAG_PRODUCT,
            components=("r", "t", "n"),
        ),
    ),
    summary="MAG 1-second magnetic field (DSCOVR_H0_MAG)",
)
FC = SpdfInstrumentSpec(
    "fc",
    "DSCOVR Faraday Cup",
    (
        SpdfField(
            _fc("proton_density", ("time",), "cm^-3", "Faraday cup solar wind proton density."),
            "Np",
            FC_PRODUCT,
        ),
        SpdfField(
            _fc("velocity", _XYZ, "km/s", "Faraday cup solar wind proton velocity.", "GSE"),
            "V_GSE",
            FC_PRODUCT,
        ),
        SpdfField(
            _fc(
                "thermal_speed",
                ("time",),
                "km/s",
                "Most probable proton thermal speed, roughly perpendicular to the Sun direction.",
            ),
            "THERMAL_SPD",
            FC_PRODUCT,
        ),
        SpdfField(
            _fc(
                "proton_temperature",
                ("time",),
                "K",
                "Proton temperature from the same thermal width as thermal_speed.",
            ),
            "THERMAL_TEMP",
            FC_PRODUCT,
        ),
    ),
    summary="Faraday cup 1-minute proton moments (DSCOVR_H1_FC)",
)
ORBIT = SpdfInstrumentSpec(
    "orbit",
    "DSCOVR orbit",
    (
        SpdfField(
            _orbit("spacecraft_position", "Predicted DSCOVR position relative to Earth's center."),
            "GSE_POS",
            ORBIT_PRODUCT,
        ),
        SpdfField(
            _orbit("moon_position", "Moon position relative to Earth's center."),
            "MOON_GSE_POS",
            ORBIT_PRODUCT,
        ),
    ),
    summary="Predicted spacecraft and Moon positions (DSCOVR_ORBIT_PRE)",
)

_GUIDE = {
    "ja": """# DSCOVR MAG・Faraday Cup

DSCOVRは太陽・地球系のL1付近で太陽風を観測します。SOPRANはNASA SPDFの日別CDF
（`DSCOVR_H0_MAG`、`DSCOVR_H1_FC`、`DSCOVR_ORBIT_PRE`）を、配布元の時刻のまま読みます。

- `mag.magnetic_field`、`magnetic_field_magnitude`、`magnetic_field_rtn`：
  1秒平均の磁場（nT、GSE・RTN）。`data_quality`座標は配布元の`FLAG1`（0が良好）。
- `fc.proton_density`、`velocity`、`thermal_speed`、`proton_temperature`：1分のスペクトルに
  Maxwell分布を当てはめた陽子の量。`data_quality`座標は`DQF`（0が良好、1が不良）。
- `orbit.spacecraft_position`、`moon_position`：予測軌道による地球中心GSEの探査機と月の位置（km）。

時刻は各平均区間の中心（UTC）です。月での観測と比べるときは、`orbit.moon_position`を使って
L1から月までの伝播時間を見積もってください。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# DSCOVR MAG and Faraday Cup

DSCOVR observes the solar wind near the Sun-Earth L1 point. SOPRAN reads the daily CDF files
of NASA SPDF (`DSCOVR_H0_MAG`, `DSCOVR_H1_FC`, `DSCOVR_ORBIT_PRE`) at the provider's times.

- `mag.magnetic_field`, `magnetic_field_magnitude`, `magnetic_field_rtn`: 1-second mean field
  (nT, GSE and RTN). The `data_quality` coordinate is the provider's `FLAG1` (0 is good).
- `fc.proton_density`, `velocity`, `thermal_speed`, `proton_temperature`: proton quantities from
  Maxwellian fits to one-minute spectra. The `data_quality` coordinate is `DQF` (0 good, 1 bad).
- `orbit.spacecraft_position`, `moon_position`: predicted Earth-centered GSE positions of the
  spacecraft and the Moon (km).

Times mark the center of each averaging interval (UTC). To compare with observations at the
Moon, estimate the propagation time from L1 with `orbit.moon_position`.

See the public documentation for details: {url}
""",
}

DSCOVR_SPEC = SpdfMissionSpec(
    name="dscovr",
    title="DSCOVR",
    base_url="https://spdf.gsfc.nasa.gov/pub/data/dscovr/",
    docs_path="data/dscovr/",
    extra="dscovr",
    guides=_GUIDE,
    instruments=(MAG, FC, ORBIT),
    example_period=("2017-09-07T00:00", "2017-09-07T06:00"),
)
DSCOVR_MAG_SCHEMA = DSCOVR_SPEC.schema("mag")
DSCOVR_FC_SCHEMA = DSCOVR_SPEC.schema("fc")
DSCOVR_ORBIT_SCHEMA = DSCOVR_SPEC.schema("orbit")


class DscovrMag(SpdfInstrument):
    magnetic_field: SpdfVariable
    magnetic_field_magnitude: SpdfVariable
    magnetic_field_rtn: SpdfVariable


class DscovrFc(SpdfInstrument):
    proton_density: SpdfVariable
    velocity: SpdfVariable
    thermal_speed: SpdfVariable
    proton_temperature: SpdfVariable


class DscovrOrbit(SpdfInstrument):
    spacecraft_position: SpdfVariable
    moon_position: SpdfVariable


class Dscovr(SpdfDailyMission):
    """DSCOVR MAG field, Faraday cup protons and orbit at L1 (NASA SPDF daily CDFs)."""

    spec: ClassVar[SpdfMissionSpec] = DSCOVR_SPEC
    instrument_types: ClassVar[dict[str, type[SpdfInstrument]]] = {
        "mag": DscovrMag,
        "fc": DscovrFc,
        "orbit": DscovrOrbit,
    }
    example_code: ClassVar[str] = """
import sopran as spn

view = spn.view(time=spn.period("2017-09-07T00:00", "2017-09-07T06:00"))
field = view.dscovr.mag.magnetic_field.load()
density = view.dscovr.fc.proton_density.load()
good = density.where(density.to_xarray().data_quality == 0)
spn.stack(field.lines(components="xyz"), good.line()).plot()
"""

    mag: DscovrMag
    fc: DscovrFc
    orbit: DscovrOrbit


__all__ = [
    "DSCOVR_FC_SCHEMA",
    "DSCOVR_MAG_SCHEMA",
    "DSCOVR_ORBIT_SCHEMA",
    "DSCOVR_SPEC",
    "Dscovr",
    "DscovrFc",
    "DscovrMag",
    "DscovrOrbit",
]
