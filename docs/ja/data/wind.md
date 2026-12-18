# Wind SWE・MFI・3DP

Windの太陽風速度、陽子密度、熱速度、磁場と、3DPのイオン・電子モーメント、衛星電位を観測時刻のまま読みます。`[wind]` extraが必要です。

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
| `wind.pm.proton_density`・`alpha_density` | `time` | `cm^-3` | `WI_PM_3DP`の`P_DENS`・`A_DENS` |
| `wind.pm.proton_velocity`・`alpha_velocity` | `time, component` | `km/s`、GSE | `WI_PM_3DP`の`P_VELS`・`A_VELS` |
| `wind.pm.proton_temperature`・`alpha_temperature` | `time` | `eV` | `WI_PM_3DP`の`P_TEMP`・`A_TEMP` |
| `wind.elm2.spacecraft_potential` | `time` | `V` | `WI_ELM2_3DP`の`SC_POT` |
| `wind.elm2.electron_density` | `time` | `cm^-3` | `WI_ELM2_3DP`の`DENSITY` |
| `wind.elm2.electron_velocity` | `time, component` | `km/s`、GSE | `WI_ELM2_3DP`の`VELOCITY` |
| `wind.elm2.electron_temperature` | `time` | `eV` | `WI_ELM2_3DP`の`AVGTEMP` |
| `wind.elm2.electron_thermal_speed` | `time` | `km/s` | `WI_ELM2_3DP`の`VTHERMAL` |

SPDFの日別CDFを版番号で選び、Storeの`raw/wind/nasa-spdf/`へ配布元と同じ構成（例：`swe/swe_k0/2009/`）で保存します。
SWEの密度・速度・熱速度には`QF_Np`・`QF_V`・`QF_Vth`をそれぞれ`data_quality`座標として付けます。
`0`は良好、`2`と`130`は要注意です。取得したフラグはそのまま保持し、CDFの欠損値をNaNにします。

## 3DPのイオン・電子モーメントと衛星電位

`pm`はPESA Lowが探査機上で計算したスピン分解能（約3秒）の陽子・アルファ粒子のモーメント（`WI_PM_3DP`、`3dp/3dp_pm/`）、
`elm2`はEESA Lowの電子モーメントと、電子だけから見積もった衛星電位（`WI_ELM2_3DP`、`3dp/3dp_elm2/`）です。
温度は配布元のままeVで、衛星電位は配布元のeV（電荷1あたり）をVとして扱います。
どちらも`VALID`を`data_quality`座標に付けます。**3DPでは`1`が良好、`0`が不良**で、SWEの品質フラグとは向きが逆です。

PMのマスターCDFには、2009-05-19から2010-05-11まで陽子・アルファの密度が欠損値、2012-03-08から2012-05-15まで値が乱れている、との注記があります。
3DPの観測開始日はSOPRANに入れておらず、配布元の一覧に無い日は`not_in_archive`になります。

## 時刻と取得状況

時刻は衛星での観測時刻（UTC）で、配布元のマスターCDFでは各収集区間の中心です（`time_reference="interval_center"`）。
MFIは1分平均（`integration_seconds=60`）です。SWEの収集区間は記録ごとに変わるため、配布元の`Delta_time`（区間の半分、ミリ秒）の2倍を`integration_time`座標（秒）に入れます。
範囲外の`Delta_time`はNaNにします。

`plan()`は通信せずに、読む日別ファイルとStoreでの状態（`local`・`shared`・`remote`・`unavailable`）、年別ディレクトリを返します。
データの無い日は`load()`の結果の`availability`に理由とともに残ります。理由は`not_downloaded`、`not_in_archive`、`outside_coverage`（SWEは1994-11-01、MFIは1994-11-13より前。3DPは判定しない）、`no_records`です。
既定の`missing="empty"`は空の結果を返し、`"warn"`は警告、`"error"`は`DatasetNotFoundError`を出します。

```python
plan = view.wind.mfi.magnetic_field.plan()
field = view.wind.mfi.magnetic_field.load(missing="warn")
field.missing
```

地球のバウショックへの到達時刻で照合する場合は[OMNI](omni.md)を参照してください。

[NASA CDAWebのWindデータ仕様](https://cdaweb.gsfc.nasa.gov/misc/NotesW.html) · [SWE品質フラグ](https://cdaweb.gsfc.nasa.gov/wind_swe_quality.html)
