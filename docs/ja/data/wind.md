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

`plan()`で対象の年別ディレクトリを確認できます。SPDFの日別CDFを版番号で選び、Storeの`raw/wind/nasa-spdf/`へ保存します。
SWEの密度と速度には`QF_Np`と`QF_V`をそれぞれ`data_quality`座標として付けます。
`0`は良好、`2`と`130`は要注意です。取得したフラグはそのまま保持し、CDFの欠損値をNaNにします。

時刻は衛星での観測時刻です。地球のバウショックへの到達時刻で照合する場合は[OMNI](omni.md)を参照してください。

[NASA CDAWebのWindデータ仕様](https://cdaweb.gsfc.nasa.gov/misc/NotesW.html) · [SWE品質フラグ](https://cdaweb.gsfc.nasa.gov/wind_swe_quality.html)
