# Parker Solar Probe FIELDS・SWEAP

Parker Solar Probe（PSP）の磁場（FIELDS MAG）と太陽風イオン（SWEAPのSPCとSPAN-i）を観測時刻のまま読みます。
太陽近傍の太陽風、その構造と乱流を見るためのデータです。`[psp]` extraが必要です。

```python
import sopran as spn

view = spn.view(time=spn.period("2021-04-29T00:00", "2021-04-29T06:00"))
field = view.psp.fields.magnetic_field.load()
velocity = view.psp.spc.proton_velocity.load()
ions = view.psp.spi.ion_energy_flux.load()
velocity.to_xarray().data_quality
ions.spectrogram(y="energy").show()
```

| 入口 | 次元 | 単位・座標系 | 配布変数 |
|---|---|---|---|
| `psp.fields.magnetic_field` | `time, component` | `nT`、RTN | `PSP_FLD_L2_MAG_RTN_1MIN`の`psp_fld_l2_mag_RTN_1min`（1分値） |
| `psp.spc.proton_density` | `time` | `cm^-3` | `PSP_SWP_SPC_L3I`の`np_fit` |
| `psp.spc.proton_velocity` | `time, component` | `km/s`、RTN（慣性系） | `PSP_SWP_SPC_L3I`の`vp_fit_RTN` |
| `psp.spc.proton_thermal_speed` | `time` | `km/s` | `PSP_SWP_SPC_L3I`の`wp_fit` |
| `psp.spc.position` | `time, component` | `km`、HCI（太陽中心） | `PSP_SWP_SPC_L3I`の`sc_pos_HCI` |
| `psp.spi.ion_density` | `time` | `cm^-3` | `PSP_SWP_SPI_SF00_L3_MOM`の`DENS` |
| `psp.spi.ion_velocity` | `time, component` | `km/s`、RTN | `PSP_SWP_SPI_SF00_L3_MOM`の`VEL_RTN_SUN` |
| `psp.spi.ion_temperature` | `time` | `eV` | `PSP_SWP_SPI_SF00_L3_MOM`の`TEMP` |
| `psp.spi.ion_energy_flux` | `time, energy_bin` | `eV/(cm^2 s sr eV)` | `PSP_SWP_SPI_SF00_L3_MOM`の`EFLUX_VS_ENERGY` |

SPDFの日別CDF（`<YYYY>/`の年別フォルダ、`_vNN`の版）から最も新しいものを選び、
Storeの`raw/psp/nasa-spdf/`へ配布元と同じ構成（例：`sweap/spc/l3/l3i/2021/`）で保存します。
CDFの欠損値はNaNにします。

- SPCの値は1次元のマクスウェル分布のfitで、全品質の値（`_gd`の付かない変数）です。`general_flag`を`data_quality`座標として付けます（`0`が良好、正が不良、`-1`が未判定）。
  `vp_fit_RTN`はマスターCDFに単位が無いため、配布元の説明に従い`km/s`とします。`wp_fit`は動径方向の最確熱速度です。
- `spn.psp.positions()`はSPCのファイルの`sc_pos_HCI`から`origin="SUN"`の位置を返します。
- SPAN-iの値は部分モーメントです。分布の一部が視野の外にあるため、密度などは過小になり得ます。
  速度は太陽の静止系のRTNで、探査機の速度を除いています。`QUALITY_FLAG`（ビットごとに意味を持つ整数）を`data_quality`座標として付けます。
- SPAN-iのエネルギー表`ENERGY_VALS`は記録ごとの値です。`(time, energy_bin)`の`energy`座標（eV）として付けます。
- MAGの品質フラグは別の時刻軸にあるため付けません。

## 時刻と取得状況

時刻は探査機での観測時刻（UTC、CDFのTT2000から変換）です。
配布元のマスターCDFでは、SPAN-iの時刻は積算の中心（`time_reference="interval_center"`）です。
MAGとSPCの時刻の位置はマスターCDFに書かれていないため指定しません。
SPAN-iの積算時間はモードで変わるため、固定の`integration_seconds`は付けません。

`plan()`は通信せずに、読む日別ファイルとStoreでの状態（`local`・`shared`・`remote`・`unavailable`）、年別ディレクトリを返します。
データの無い日は`load()`の結果の`availability`に理由とともに残ります。理由は`not_downloaded`、`not_in_archive`、`outside_coverage`（MAGとSPCは2018-10-06、SPAN-iは2018-10-02より前）、`no_records`です。
観測開始日はNASA SPASEのデータセット記録によります。最近の観測は公開まで数か月かかります。

```python
plan = view.psp.spi.ion_density.plan()
density = view.psp.spi.ion_density.load(missing="warn")
density.missing
```

[pySPEDASのPSP読み込み](https://github.com/spedas/pyspedas/tree/master/pyspedas/projects/psp) · [NASA SPDFのPSPデータ](https://spdf.gsfc.nasa.gov/pub/data/psp/)
