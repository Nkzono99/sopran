# MAVEN MAG・SWIA・SWEA

火星周回機MAVENの磁場、イオン、電子を観測時刻のまま読みます。
太陽風と火星の誘導磁気圏・電離圏の相互作用を見るためのデータです。`[maven]` extraが必要です。

```python
import sopran as spn

view = spn.view(time=spn.period("2015-03-08T00:00", "2015-03-08T06:00"))
field = view.maven.mag.magnetic_field.load()
density = view.maven.swia.ion_density.load()
electrons = view.maven.swea.electron_energy_flux.load()
density.to_xarray().data_quality
electrons.spectrogram(y="energy").show()
```

| 入口 | 次元 | 単位・座標系 | 配布変数 |
|---|---|---|---|
| `maven.mag.magnetic_field` | `time, component` | `nT`、MSO | `MVN_MAG_L2-SUNSTATE-1SEC`の`OB_B`（1秒値） |
| `maven.mag.position` | `time, component` | `km`、MSO（火星中心） | `MVN_MAG_L2-SUNSTATE-1SEC`の`POSN` |
| `maven.swia.ion_density` | `time` | `cm^-3` | `MVN_SWI_L2_ONBOARDSVYMOM`の`density` |
| `maven.swia.ion_velocity` | `time, component` | `km/s`、MSO | `MVN_SWI_L2_ONBOARDSVYMOM`の`velocity_mso` |
| `maven.swia.ion_temperature` | `time, component` | `eV`、MSOの各軸 | `MVN_SWI_L2_ONBOARDSVYMOM`の`temperature_mso` |
| `maven.swia.ion_energy_flux` | `time, energy_bin` | `eV/(cm^2 s sr eV)` | `MVN_SWI_L2_ONBOARDSVYSPEC`の`spectra_diff_en_fluxes` |
| `maven.swea.electron_energy_flux` | `time, energy_bin` | `eV/(cm^2 s sr eV)` | `MVN_SWE_L2_SVYSPEC`の`diff_en_fluxes` |

SPDFの日別CDF（`<YYYY>/<MM>/`の月別フォルダ、`_vNN_rNN`の版と改訂）から最も新しいものを選び、
Storeの`raw/maven/nasa-spdf/`へ配布元と同じ構成（例：`swea/l2/svyspec/2015/03/`）で保存します。
CDFの欠損値はNaNにします。

- MAGの磁場と位置は配布元のSun-State（SS）座標です。MAVEN MAGではこれがMSO座標（X軸が火星から太陽、Z軸が火星の公転面の北）なので、`frame="MSO"`とします。
  `spn.maven.positions()`は`origin="MARS"`の位置を返します。
- SWIAのモーメントは搭載計算の値で、密度は全イオンを陽子とみなしています。`quality_flag`を`data_quality`座標として付けます（`1`が良好、`0`が不良）。
- SWEAのスペクトルには`quality`を`data_quality`座標として付けます（`2`が良好、`1`が不明、`0`が低エネルギー側の異常）。配布元の説明では2014-11-15より前は判定がありません。
- スペクトルのエネルギー表（`energy_spectra`、`energy`）は記録によらない固定値です。ほかの機器にそろえて、`(time, energy_bin)`の`energy`座標（eV）として各記録に付けます。

## 時刻と取得状況

時刻は衛星での観測時刻（UTC、CDFのTT2000から変換）です。
配布元のマスターCDFでは、SWIAは積算の開始（`time_reference="interval_start"`）、SWEAは積算の中心（`"interval_center"`）です。
MAGの時刻の位置はマスターCDFに書かれていないため指定しません。
SWIAとSWEAの積算時間はテレメトリのモードで変わるため、固定の`integration_seconds`は付けません。

`plan()`は通信せずに、読む日別ファイルとStoreでの状態（`local`・`shared`・`remote`・`unavailable`）、月別ディレクトリを返します。
データの無い日は`load()`の結果の`availability`に理由とともに残ります。理由は`not_downloaded`、`not_in_archive`、`outside_coverage`（MAGは2014-10-10、SWIAとSWEAは2014-03-19より前）、`no_records`です。
観測開始日はNASA SPASEのデータセット記録によります。SPDFにあるMAGのファイルは2019-02-15までです。

```python
plan = view.maven.swia.ion_velocity.plan()
velocity = view.maven.swia.ion_velocity.load(missing="warn")
velocity.missing
```

[pySPEDASのMAVEN読み込み](https://github.com/spedas/pyspedas/tree/master/pyspedas/projects/maven) · [NASA SPDFのMAVENデータ](https://spdf.gsfc.nasa.gov/pub/data/maven/)
