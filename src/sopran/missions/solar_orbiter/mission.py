"""Solar Orbiter MAG and SWA-PAS ground moments from NASA SPDF.

Variable names, units, fill values and time tags follow the CDAWeb master CDFs
``solo_l2_mag-rtn-normal-1-minute_00000000_v01`` and
``solo_l2_swa-pas-grnd-mom_00000000_v01``; the SPDF paths follow pySPEDAS:

- MAG ``B_RTN`` (nT, fill NaN) is on ``EPOCH``; the master does not say where in the
  minute the stamp lies. ``QUALITY_FLAG`` runs from 0 (bad data) to 4 (excellent),
  fill 254, so larger is better.
- SWA-PAS moments are on ``Epoch`` with ``DELTA_PLUS_VAR`` and ``DELTA_MINUS_VAR``
  both ``Half_interval``: the stamp is the center of the acquisition. Moments are
  computed on the ground from the proton part of the PAS distribution; temperatures
  are in eV.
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
_RTN = ("r", "t", "n")

MAG_PRODUCT = SpdfProduct(
    "solo_l2_mag-rtn-normal-1-minute",
    "mag/science/l2/rtn-normal-1-minute",
    quality_variable="QUALITY_FLAG",
)
PAS_PRODUCT = SpdfProduct("solo_l2_swa-pas-grnd-mom", "swa/science/l2/pas-grnd-mom")


def _mag(name: str, description: str) -> VariableSchema:
    return spdf_variable(
        name,
        _XYZ,
        "nT",
        description,
        time_reference=None,
        integration_seconds=60.0,
        frame="RTN",
        quality=True,
    )


def _pas(
    name: str,
    dims: tuple[str, ...],
    units: str,
    description: str,
    frame: str | None = None,
) -> VariableSchema:
    reference: TimeReference = "interval_center"
    return spdf_variable(name, dims, units, description, time_reference=reference, frame=frame)


MAG = SpdfInstrumentSpec(
    "mag",
    "Solar Orbiter MAG",
    (
        SpdfField(
            _mag("magnetic_field", "MAG 1-minute magnetic field vector."),
            "B_RTN",
            MAG_PRODUCT,
            components=_RTN,
        ),
    ),
    summary="MAG 1-minute magnetic field, RTN (SOLO_L2_MAG-RTN-NORMAL-1-MINUTE)",
)
SWA = SpdfInstrumentSpec(
    "swa",
    "Solar Orbiter SWA-PAS",
    (
        SpdfField(
            _pas("proton_density", ("time",), "cm^-3", "PAS ground-computed proton density."),
            "N",
            PAS_PRODUCT,
        ),
        SpdfField(
            _pas("velocity", _XYZ, "km/s", "PAS ground-computed proton bulk velocity.", "RTN"),
            "V_RTN",
            PAS_PRODUCT,
            components=_RTN,
        ),
        SpdfField(
            _pas("temperature", ("time",), "eV", "PAS ground-computed proton temperature."),
            "T",
            PAS_PRODUCT,
        ),
        SpdfField(
            _pas(
                "temperature_rtn",
                _XYZ,
                "eV",
                "Diagonal proton temperature components in RTN (Tr, Tt, Tn).",
                "RTN",
            ),
            "TxTyTz_RTN",
            PAS_PRODUCT,
            components=_RTN,
        ),
        SpdfField(
            _pas(
                "spacecraft_velocity",
                _XYZ,
                "km/s",
                "Solar Orbiter velocity in RTN, as delivered with the moments.",
                "RTN",
            ),
            "V_SOLO_RTN",
            PAS_PRODUCT,
            components=_RTN,
        ),
    ),
    summary="SWA-PAS ground-computed proton moments (SOLO_L2_SWA-PAS-GRND-MOM)",
)

_GUIDE = {
    "ja": """# Solar Orbiter MAG・SWA-PAS

Solar Orbiterは0.28〜1 auの間を巡り、内部太陽圏の太陽風を観測します。SOPRANはNASA SPDFの日別CDF
（`SOLO_L2_MAG-RTN-NORMAL-1-MINUTE`、`SOLO_L2_SWA-PAS-GRND-MOM`）を、配布元の時刻のまま読みます。

- `mag.magnetic_field`：1分値の磁場（nT、RTN）。`data_quality`座標は配布元の`QUALITY_FLAG`で、
  0が不良、1が既知の問題あり、2がサーベイ品質、3が論文に使える品質、4が特に良好です（大きいほど良い）。
- `swa.proton_density`、`velocity`（RTN）、`temperature`、`temperature_rtn`：PASの分布の陽子部分から
  地上で計算したモーメント。温度はeVです。`spacecraft_velocity`は同じファイルにある探査機の速度（RTN）。

MAGの時刻が1分のどこを指すかはマスターCDFに書かれていません。PASの時刻は取得区間の中心です。
1 au付近の太陽風と比べるときは、太陽からの距離と経度の差を考えてください。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# Solar Orbiter MAG and SWA-PAS

Solar Orbiter travels between 0.28 and 1 au and observes the solar wind of the inner
heliosphere. SOPRAN reads the daily CDF files of NASA SPDF
(`SOLO_L2_MAG-RTN-NORMAL-1-MINUTE`, `SOLO_L2_SWA-PAS-GRND-MOM`) at the provider's times.

- `mag.magnetic_field`: 1-minute magnetic field (nT, RTN). The `data_quality` coordinate is the
  provider's `QUALITY_FLAG`: 0 bad, 1 known problems, 2 survey quality, 3 publication quality,
  4 excellent (larger is better).
- `swa.proton_density`, `velocity` (RTN), `temperature`, `temperature_rtn`: moments computed on
  the ground from the proton part of the PAS distribution. Temperatures are in eV.
  `spacecraft_velocity` is the spacecraft velocity (RTN) delivered in the same files.

The master CDF does not say where in the minute the MAG time lies. PAS times mark the center
of the acquisition. When comparing with the solar wind near 1 au, account for the differences
in heliocentric distance and longitude.

See the public documentation for details: {url}
""",
}

SOLAR_ORBITER_SPEC = SpdfMissionSpec(
    name="solar_orbiter",
    title="Solar Orbiter",
    base_url="https://spdf.gsfc.nasa.gov/pub/data/solar-orbiter/",
    docs_path="data/solar-orbiter/",
    extra="solar-orbiter",
    guides=_GUIDE,
    instruments=(MAG, SWA),
    example_period=("2022-03-10T00:00", "2022-03-10T06:00"),
)
SOLAR_ORBITER_MAG_SCHEMA = SOLAR_ORBITER_SPEC.schema("mag")
SOLAR_ORBITER_SWA_SCHEMA = SOLAR_ORBITER_SPEC.schema("swa")


class SolarOrbiterMag(SpdfInstrument):
    magnetic_field: SpdfVariable


class SolarOrbiterSwa(SpdfInstrument):
    proton_density: SpdfVariable
    velocity: SpdfVariable
    temperature: SpdfVariable
    temperature_rtn: SpdfVariable
    spacecraft_velocity: SpdfVariable


class SolarOrbiter(SpdfDailyMission):
    """Solar Orbiter MAG field and SWA-PAS proton moments (NASA SPDF daily CDFs)."""

    spec: ClassVar[SpdfMissionSpec] = SOLAR_ORBITER_SPEC
    instrument_types: ClassVar[dict[str, type[SpdfInstrument]]] = {
        "mag": SolarOrbiterMag,
        "swa": SolarOrbiterSwa,
    }
    example_code: ClassVar[str] = """
import sopran as spn

view = spn.view(time=spn.period("2022-03-10T00:00", "2022-03-10T06:00"))
field = view.solar_orbiter.mag.magnetic_field.load()
good = field.where(field.to_xarray().data_quality >= 3)
density = view.solar_orbiter.swa.proton_density.load()
spn.stack(good.lines(components="rtn"), density.line()).plot()
"""

    mag: SolarOrbiterMag
    swa: SolarOrbiterSwa


__all__ = [
    "SOLAR_ORBITER_MAG_SCHEMA",
    "SOLAR_ORBITER_SPEC",
    "SOLAR_ORBITER_SWA_SCHEMA",
    "SolarOrbiter",
    "SolarOrbiterMag",
    "SolarOrbiterSwa",
]
