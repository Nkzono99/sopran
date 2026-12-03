# Wind SWE・MFI

Windの太陽風速度、陽子密度、熱速度、磁場を観測時刻のまま読みます。`[wind]` extraが必要です。

```python
import sopran as spn

view = spn.view(time=spn.period("2009-03-09T00:00", "2009-03-09T00:15"))
velocity = view.wind.swe.velocity.load()
field = view.wind.mfi.magnetic_field.load()
velocity.to_xarray().data_quality
field.plot()
```

| 入口 | 次元 | 単位・座標系 | 配布変数 |
|---|---|---|---|
| `wind.swe.proton_density` | `time` | `cm^-3` | `WI_K0_SWE`の`Np` |
| `wind.swe.velocity` | `time, component` | `km/s`、GSE | `WI_K0_SWE`の`V_GSE` |
| `wind.swe.thermal_speed` | `time` | `km/s` | `WI_K0_SWE`の`THERMAL_SPD` |
| `wind.mfi.magnetic_field` | `time, component` | `nT`、GSE | `WI_H0_MFI`の`BGSE`（1分平均） |

SPDFの日別CDFを版番号で選び、Storeの`raw/wind/nasa-spdf/`へ配布元と同じ構成（例：`swe/swe_k0/2009/`）で保存します。
SWEの密度・速度・熱速度には`QF_Np`・`QF_V`・`QF_Vth`をそれぞれ`data_quality`座標として付けます。
`0`は良好、`2`と`130`は要注意です。取得したフラグはそのまま保持し、CDFの欠損値をNaNにします。

## 時刻と取得状況

時刻は衛星での観測時刻（UTC）で、配布元のマスターCDFでは各収集区間の中心です（`time_reference="interval_center"`）。
MFIは1分平均（`integration_seconds=60`）です。SWEの収集区間は記録ごとに変わるため、配布元の`Delta_time`（区間の半分、ミリ秒）の2倍を`integration_time`座標（秒）に入れます。
範囲外の`Delta_time`はNaNにします。

`plan()`は通信せずに、読む日別ファイルとStoreでの状態（`local`・`shared`・`remote`・`unavailable`）、年別ディレクトリを返します。
データの無い日は`load()`の結果の`availability`に理由とともに残ります。理由は`not_downloaded`、`not_in_archive`、`outside_coverage`（SWEは1994-11-01、MFIは1994-11-13より前）、`no_records`です。
既定の`missing="empty"`は空の結果を返し、`"warn"`は警告、`"error"`は`DatasetNotFoundError`を出します。

```python
plan = view.wind.mfi.magnetic_field.plan()
field = view.wind.mfi.magnetic_field.load(missing="warn")
field.missing
```

地球のバウショックへの到達時刻で照合する場合は[OMNI](omni.md)を参照してください。

[NASA CDAWebのWindデータ仕様](https://cdaweb.gsfc.nasa.gov/misc/NotesW.html) · [SWE品質フラグ](https://cdaweb.gsfc.nasa.gov/wind_swe_quality.html)
