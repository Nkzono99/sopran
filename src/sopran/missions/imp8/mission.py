"""IMP 8 magnetometer and MIT plasma data from NASA SPDF.

IMP 8 orbited Earth at about 35 Earth radii from 1973 to 2006, crossing the solar
wind, the magnetosheath and the magnetotail at roughly the Moon's distance. Variable
names, units, fill values and time tags follow the CDAWeb master CDFs
``i8_15sec_mag_00000000_v01`` and ``i8_h0_mitplasma_00000000_v01``:

- MAG ``Epoch`` is the "time of last data sequence in the 15.36-second average"; the
  field is in GSE and GSM (nT, fill 9999.99) and the position in Earth radii.
  ``SW_flag`` is 0 when IMP 8 is in the solar wind and 1 otherwise.
- MIT plasma ``Epoch`` is labelled only "Time". The fit-based proton values without
  region selection are read; ``Region`` is 1 solar wind, 2 solar wind or
  magnetosheath, 3 magnetosheath or magnetosphere.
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

#: First days from the NASA SPASE records of I8_15SEC_MAG and I8_H0_MITPLASMA.
MAG_PRODUCT = SpdfProduct("i8_15sec_mag", "mag/mag_15sec_cdaweb", coverage_start="1973-10-30")
PLASMA_PRODUCT = SpdfProduct(
    "i8_h0_mitplasma", "plasma_mit/mitplasma_h0", coverage_start="1973-10-31"
)


def _mag(
    name: str, dims: tuple[str, ...], units: str, description: str, frame: str | None = None
) -> VariableSchema:
    return spdf_variable(
        name,
        dims,
        units,
        description,
        time_reference=None,
        integration_seconds=15.36,
        frame=frame,
    )


def _plasma(name: str, units: str, description: str) -> VariableSchema:
    return spdf_variable(name, ("time",), units, description, time_reference=None)


def _flag(name: str, description: str, integration_seconds: float | None) -> VariableSchema:
    return VariableSchema(
        name,
        ("time",),
        None,
        description=description,
        time_scale="UTC",
        integration_seconds=integration_seconds,
    )


MAG = SpdfInstrumentSpec(
    "mag",
    "IMP 8 MAG",
    (
        SpdfField(
            _mag("magnetic_field", _XYZ, "nT", "15.36-s mean magnetic field vector.", "GSE"),
            "B_Vector_GSE",
            MAG_PRODUCT,
        ),
        SpdfField(
            _mag("magnetic_field_gsm", _XYZ, "nT", "15.36-s mean magnetic field vector.", "GSM"),
            "B_Vector_GSM",
            MAG_PRODUCT,
        ),
        SpdfField(
            _mag("magnetic_field_magnitude", ("time",), "nT", "15.36-s mean of |B|."),
            "F1_Average_B_15s",
            MAG_PRODUCT,
        ),
        SpdfField(
            _flag("solar_wind_flag", "0 when IMP 8 is in the solar wind, 1 otherwise.", 15.36),
            "SW_flag",
            MAG_PRODUCT,
        ),
    ),
    summary="MAG 15.36-s magnetic field, GSE and GSM (I8_15SEC_MAG)",
)
ORBIT = SpdfInstrumentSpec(
    "orbit",
    "IMP 8 orbit",
    (
        SpdfField(
            _mag(
                "spacecraft_position",
                _XYZ,
                "Re",
                "IMP 8 position relative to Earth's center, given with each field average.",
                "GSE",
            ),
            "SC_Pos_GSE",
            MAG_PRODUCT,
        ),
        SpdfField(
            _mag(
                "spacecraft_position_gsm",
                _XYZ,
                "Re",
                "IMP 8 position relative to Earth's center, given with each field average.",
                "GSM",
            ),
            "SC_Pos_GSM",
            MAG_PRODUCT,
        ),
    ),
    summary="Spacecraft position from the 15.36-s field files (I8_15SEC_MAG)",
)
PLASMA = SpdfInstrumentSpec(
    "plasma",
    "IMP 8 MIT plasma",
    (
        SpdfField(
            _plasma("proton_density", "cm^-3", "Fit-based proton number density."),
            "proton_density_fit",
            PLASMA_PRODUCT,
        ),
        SpdfField(
            _plasma("flow_speed", "km/s", "Fit-based proton flow speed."),
            "V_fit",
            PLASMA_PRODUCT,
        ),
        SpdfField(
            _plasma("thermal_speed", "km/s", "Fit-based proton most-probable thermal speed."),
            "protonV_thermal_fit",
            PLASMA_PRODUCT,
        ),
        SpdfField(
            _plasma(
                "flow_angle_ew",
                "deg",
                "Fit-based proton east-west flow angle, aberration corrected.",
            ),
            "EW_flowangle_best",
            PLASMA_PRODUCT,
        ),
        SpdfField(
            _flag(
                "region",
                "1 solar wind, 2 solar wind or magnetosheath, 3 magnetosheath or magnetosphere.",
                None,
            ),
            "Region",
            PLASMA_PRODUCT,
        ),
    ),
    summary="MIT Faraday cup proton fits (I8_H0_MITPLASMA)",
)

_GUIDE = {
    "ja": """# IMP 8 MAG・MITプラズマ

IMP 8は1973年から2006年まで地球から約35地球半径の軌道を回り、月とほぼ同じ距離で太陽風・
磁気シース・磁気圏尾部を横切りました。SOPRANはNASA SPDFの日別CDF（`I8_15SEC_MAG`、
`I8_H0_MITPLASMA`）を、配布元の時刻のまま読みます。

- `mag.magnetic_field`、`magnetic_field_gsm`、`magnetic_field_magnitude`：15.36秒平均の磁場（nT）。
  `mag.solar_wind_flag`は太陽風中なら0、それ以外は1です。
- `orbit.spacecraft_position`、`spacecraft_position_gsm`：磁場ファイルにある
  地球中心の位置（地球半径）。
- `plasma.proton_density`、`flow_speed`、`thermal_speed`、`flow_angle_ew`：MITファラデーカップの
  陽子のfit値（領域を選ばない値）。`plasma.region`は1が太陽風、2が太陽風か磁気シース、
  3が磁気シースか磁気圏です。

磁場の時刻は「15.36秒平均の最後のデータ列の時刻」で、プラズマの時刻は区間のどこかが
書かれていません。どちらも`time_reference`を付けません。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# IMP 8 MAG and MIT plasma

IMP 8 orbited Earth at about 35 Earth radii from 1973 to 2006 and crossed the solar wind,
the magnetosheath and the magnetotail at roughly the Moon's distance. SOPRAN reads the daily
CDF files of NASA SPDF (`I8_15SEC_MAG`, `I8_H0_MITPLASMA`) at the provider's times.

- `mag.magnetic_field`, `magnetic_field_gsm`, `magnetic_field_magnitude`: 15.36-s mean field
  (nT). `mag.solar_wind_flag` is 0 in the solar wind and 1 otherwise.
- `orbit.spacecraft_position`, `spacecraft_position_gsm`: Earth-centered positions (Earth radii)
  from the field files.
- `plasma.proton_density`, `flow_speed`, `thermal_speed`, `flow_angle_ew`: MIT Faraday cup proton
  fits without region selection. `plasma.region` is 1 solar wind, 2 solar wind or magnetosheath,
  3 magnetosheath or magnetosphere.

Field times are the "time of last data sequence in the 15.36-second average", and the plasma
files do not say where in the interval their times lie. Neither has a `time_reference`.

See the public documentation for details: {url}
""",
}

IMP8_SPEC = SpdfMissionSpec(
    name="imp8",
    title="IMP 8",
    base_url="https://spdf.gsfc.nasa.gov/pub/data/imp/imp8/",
    docs_path="data/imp8/",
    extra="imp8",
    guides=_GUIDE,
    instruments=(MAG, ORBIT, PLASMA),
    example_period=("1978-01-10T00:00", "1978-01-10T12:00"),
)
IMP8_MAG_SCHEMA = IMP8_SPEC.schema("mag")
IMP8_ORBIT_SCHEMA = IMP8_SPEC.schema("orbit")
IMP8_PLASMA_SCHEMA = IMP8_SPEC.schema("plasma")


class Imp8Mag(SpdfInstrument):
    magnetic_field: SpdfVariable
    magnetic_field_gsm: SpdfVariable
    magnetic_field_magnitude: SpdfVariable
    solar_wind_flag: SpdfVariable


class Imp8Orbit(SpdfInstrument):
    spacecraft_position: SpdfVariable
    spacecraft_position_gsm: SpdfVariable


class Imp8Plasma(SpdfInstrument):
    proton_density: SpdfVariable
    flow_speed: SpdfVariable
    thermal_speed: SpdfVariable
    flow_angle_ew: SpdfVariable
    region: SpdfVariable


class Imp8(SpdfDailyMission):
    """IMP 8 magnetometer, orbit and MIT plasma fits (NASA SPDF daily CDFs)."""

    spec: ClassVar[SpdfMissionSpec] = IMP8_SPEC
    instrument_types: ClassVar[dict[str, type[SpdfInstrument]]] = {
        "mag": Imp8Mag,
        "orbit": Imp8Orbit,
        "plasma": Imp8Plasma,
    }
    example_code: ClassVar[str] = """
import sopran as spn

view = spn.view(time=spn.period("1978-01-10T00:00", "1978-01-10T12:00"))
field = view.imp8.mag.magnetic_field.load()
density = view.imp8.plasma.proton_density.load()
region = view.imp8.plasma.region.load()
spn.stack(field.lines(components="xyz"), density.line(), region.line()).plot()
"""

    mag: Imp8Mag
    orbit: Imp8Orbit
    plasma: Imp8Plasma


__all__ = [
    "IMP8_MAG_SCHEMA",
    "IMP8_ORBIT_SCHEMA",
    "IMP8_PLASMA_SCHEMA",
    "IMP8_SPEC",
    "Imp8",
    "Imp8Mag",
    "Imp8Orbit",
    "Imp8Plasma",
]
