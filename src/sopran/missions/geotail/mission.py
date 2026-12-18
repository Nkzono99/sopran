"""Geotail magnetic field and plasma moments in the magnetosphere from NASA SPDF.

Variable names, units, fill values and time tags follow the CDAWeb master CDFs
``ge_edb3sec_mgf_00000000_v01``, ``ge_h0_cpi_00000000_v01`` and
``ge_hpamom_cpi_00000000_v01``:

- MGF Editor-B 3-second field (``GE_EDB3SEC_MGF``) still contains the Bz offset; its
  ``Epoch`` does not say which part of the interval it marks.
- CPI SWA definitive moments (``GE_H0_CPI``) are protons only in the solar wind; the
  provider asks not to use the velocity or temperature when the density is below 0.3/cc.
- CPI HPA moments (``GE_HPAMOM_CPI``) cover the hot magnetospheric plasma (ions and
  electrons). Their files are named ``ge_HPAmom_cpi_<yyyymmdd>_v<NN>.cdf`` in mixed case.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from sopran.core.schema import TimeReference, VariableSchema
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
_SCALAR = ("time",)

MGF_PRODUCT = SpdfProduct("ge_edb3sec_mgf", "mgf/edb3sec_mgf", coverage_start="1993-09-01")
SWA_PRODUCT = SpdfProduct("ge_h0_cpi", "cpi/cpi_h0", coverage_start="1992-09-28")
HPA_PRODUCT = SpdfProduct("ge_HPAmom_cpi", "cpi/cpi_hpamom", coverage_start="1992-10-06")


def _variable(
    name: str,
    dims: tuple[str, ...],
    units: str,
    description: str,
    *,
    time_reference: TimeReference | None,
    seconds: float,
    frame: str | None = None,
) -> VariableSchema:
    return spdf_variable(
        name,
        dims,
        units,
        description,
        time_reference=time_reference,
        integration_seconds=seconds,
        frame=frame,
    )


def _mgf(name: str, units: str, description: str, frame: str) -> VariableSchema:
    # The master CDF only says "Number of milliseconds since the epoch" for Epoch.
    return _variable(name, _XYZ, units, description, time_reference=None, seconds=3.0, frame=frame)


def _swa(
    name: str, dims: tuple[str, ...], units: str, description: str, frame: str | None = None
) -> VariableSchema:
    return _variable(
        name, dims, units, description, time_reference="interval_center", seconds=48.0, frame=frame
    )


def _hpa(
    name: str, dims: tuple[str, ...], units: str, description: str, frame: str | None = None
) -> VariableSchema:
    return _variable(
        name, dims, units, description, time_reference="interval_center", seconds=72.0, frame=frame
    )


MGF = SpdfInstrumentSpec(
    "mgf",
    "Geotail MGF",
    (
        SpdfField(
            _mgf(
                "magnetic_field",
                "nT",
                "MGF 3-second magnetic field (Bz offset not removed).",
                "GSE",
            ),
            "BGSE",
            MGF_PRODUCT,
        ),
        SpdfField(
            _mgf(
                "magnetic_field_gsm",
                "nT",
                "MGF 3-second magnetic field (Bz offset not removed).",
                "GSM",
            ),
            "BGSM",
            MGF_PRODUCT,
        ),
        SpdfField(
            _mgf(
                "spacecraft_position", "Re", "Geotail position relative to Earth's center.", "GSE"
            ),
            "XYZGSE",
            MGF_PRODUCT,
        ),
        SpdfField(
            _mgf(
                "spacecraft_position_gsm",
                "Re",
                "Geotail position relative to Earth's center.",
                "GSM",
            ),
            "XYZGSM",
            MGF_PRODUCT,
        ),
    ),
    summary="MGF Editor-B 3-second magnetic field and position (GE_EDB3SEC_MGF)",
)
SWA = SpdfInstrumentSpec(
    "swa",
    "Geotail CPI Solar Wind Analyzer",
    (
        SpdfField(
            _swa("ion_density", _SCALAR, "cm^-3", "SWA ion number density (protons, no helium)."),
            "SW_P_Den",
            SWA_PRODUCT,
        ),
        SpdfField(
            _swa(
                "velocity",
                _XYZ,
                "km/s",
                "SWA ion bulk flow velocity (protons in the solar wind).",
                "GSE",
            ),
            "SW_Vc",
            SWA_PRODUCT,
        ),
        SpdfField(
            _swa("ion_temperature", _SCALAR, "K", "SWA ion average kinetic temperature."),
            "SW_T",
            SWA_PRODUCT,
        ),
    ),
    summary="CPI SWA definitive solar wind ion moments (GE_H0_CPI)",
)
HPA = SpdfInstrumentSpec(
    "hpa",
    "Geotail CPI Hot Plasma Analyzer",
    (
        SpdfField(
            _hpa("ion_density", _SCALAR, "cm^-3", "HPA hot plasma ion number density."),
            "Density_i",
            HPA_PRODUCT,
        ),
        SpdfField(
            _hpa("ion_velocity", _XYZ, "km/s", "HPA hot plasma ion bulk flow velocity.", "GSE"),
            "Velocity_i",
            HPA_PRODUCT,
        ),
        SpdfField(
            _hpa("ion_temperature", _SCALAR, "K", "HPA hot plasma ion kinetic temperature."),
            "Temp_i",
            HPA_PRODUCT,
        ),
        SpdfField(
            _hpa("electron_density", _SCALAR, "cm^-3", "HPA hot plasma electron number density."),
            "Density_e",
            HPA_PRODUCT,
        ),
        SpdfField(
            _hpa(
                "electron_temperature", _SCALAR, "K", "HPA hot plasma electron kinetic temperature."
            ),
            "Temp_e",
            HPA_PRODUCT,
        ),
    ),
    summary="CPI HPA hot plasma ion and electron moments (GE_HPAMOM_CPI)",
)

_GUIDE = {
    "ja": """# Geotail MGF・CPI

Geotailは地球磁気圏の尾部と周辺の太陽風を観測しました。SOPRANはNASA SPDFの日別CDF
（`GE_EDB3SEC_MGF`、`GE_H0_CPI`、`GE_HPAMOM_CPI`）を、配布元の時刻のまま読みます。

- `mgf.magnetic_field`、`magnetic_field_gsm`：約3秒値の磁場（nT、GSE・GSM）。
  **Bzのオフセットは補正されていません**。`spacecraft_position`、`spacecraft_position_gsm`は
  地球中心の位置（地球半径Re）。時刻が区間のどこを指すかはマスターCDFに書かれていません。
- `swa.ion_density`、`velocity`、`ion_temperature`：太陽風解析器（SWA）の確定モーメント（約48秒、
  区間の中心）。速度は太陽風中の陽子のみ。密度が0.3/cc未満のときは速度と温度を使わないよう
  配布元が注意しています。
- `hpa.ion_density`、`ion_velocity`、`ion_temperature`、`electron_density`、`electron_temperature`：
  高温プラズマ解析器（HPA）のイオン・電子モーメント（約72秒、区間の中心、GSE）。

品質フラグの変数は無いため`data_quality`座標はありません。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# Geotail MGF and CPI

Geotail observed Earth's magnetotail and the nearby solar wind. SOPRAN reads the daily CDF files
of NASA SPDF (`GE_EDB3SEC_MGF`, `GE_H0_CPI`, `GE_HPAMOM_CPI`) at the provider's times.

- `mgf.magnetic_field`, `magnetic_field_gsm`: magnetic field at about 3 s (nT, GSE and GSM).
  **The Bz offset is not corrected.** `spacecraft_position` and `spacecraft_position_gsm` give the
  Earth-centered position in Earth radii (Re). The master CDF does not say which part of the
  interval the time stamp marks.
- `swa.ion_density`, `velocity`, `ion_temperature`: Solar Wind Analyzer (SWA) definitive moments
  (about 48 s, interval center). The velocity is for protons in the solar wind only. The provider
  advises not to use the velocity and temperature when the density is below 0.3/cc.
- `hpa.ion_density`, `ion_velocity`, `ion_temperature`, `electron_density`,
  `electron_temperature`: Hot Plasma Analyzer (HPA) ion and electron moments (about 72 s,
  interval center, GSE).

None of these products has a quality flag variable, so there is no `data_quality` coordinate.

See the public documentation for details: {url}
""",
}

GEOTAIL_SPEC = SpdfMissionSpec(
    name="geotail",
    title="Geotail",
    base_url="https://spdf.gsfc.nasa.gov/pub/data/geotail/",
    docs_path="data/geotail/",
    extra="geotail",
    guides=_GUIDE,
    instruments=(MGF, SWA, HPA),
    example_period=("1996-03-01T00:00", "1996-03-01T12:00"),
)
GEOTAIL_MGF_SCHEMA = GEOTAIL_SPEC.schema("mgf")
GEOTAIL_SWA_SCHEMA = GEOTAIL_SPEC.schema("swa")
GEOTAIL_HPA_SCHEMA = GEOTAIL_SPEC.schema("hpa")


class GeotailMgf(SpdfInstrument):
    magnetic_field: SpdfVariable
    magnetic_field_gsm: SpdfVariable
    spacecraft_position: SpdfVariable
    spacecraft_position_gsm: SpdfVariable


class GeotailSwa(SpdfInstrument):
    ion_density: SpdfVariable
    velocity: SpdfVariable
    ion_temperature: SpdfVariable


class GeotailHpa(SpdfInstrument):
    ion_density: SpdfVariable
    ion_velocity: SpdfVariable
    ion_temperature: SpdfVariable
    electron_density: SpdfVariable
    electron_temperature: SpdfVariable


class Geotail(SpdfDailyMission):
    """Geotail MGF field and CPI plasma moments (NASA SPDF daily CDFs)."""

    spec: ClassVar[SpdfMissionSpec] = GEOTAIL_SPEC
    instrument_types: ClassVar[dict[str, type[SpdfInstrument]]] = {
        "mgf": GeotailMgf,
        "swa": GeotailSwa,
        "hpa": GeotailHpa,
    }
    example_code: ClassVar[str] = """
import sopran as spn

view = spn.view(time=spn.period("1996-03-01T00:00", "1996-03-01T12:00"))
field = view.geotail.mgf.magnetic_field_gsm.load()
density = view.geotail.hpa.ion_density.load()
spn.stack(field.lines(components="xyz"), density.line()).plot()
"""

    mgf: GeotailMgf
    swa: GeotailSwa
    hpa: GeotailHpa


__all__ = [
    "GEOTAIL_HPA_SCHEMA",
    "GEOTAIL_MGF_SCHEMA",
    "GEOTAIL_SPEC",
    "GEOTAIL_SWA_SCHEMA",
    "Geotail",
    "GeotailHpa",
    "GeotailMgf",
    "GeotailSwa",
]
