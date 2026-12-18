# DSCOVR MAG・Faraday Cup

DSCOVRは太陽・地球系のL1付近で太陽風を観測します。`sopran[dscovr]`をインストールすると、MAGの1秒磁場、Faraday Cupの1分の陽子モーメント、予測軌道による探査機と月の位置を、配布元の時刻のまま読めます。[NASA CDAWebのデータ仕様](https://cdaweb.gsfc.nasa.gov/misc/NotesD.html)

```python
import sopran as spn

view = spn.view(time=spn.period("2017-09-07T00:00", "2017-09-07T06:00"))
field = view.dscovr.mag.magnetic_field.load()
density = view.dscovr.fc.proton_density.load()
good = density.where(density.to_xarray().data_quality == 0)
spn.stack(field.lines(components="xyz"), good.line()).plot()
```

| `view.dscovr`以下の入口 | 配布元のデータセット | CDF変数 | 次元 | 単位・座標系 |
|---|---|---|---|---|
| `mag.magnetic_field` | `DSCOVR_H0_MAG` | `B1GSE` | time, component | nT、GSE |
| `mag.magnetic_field_magnitude` | `DSCOVR_H0_MAG` | `B1F1` | time | nT |
| `mag.magnetic_field_rtn` | `DSCOVR_H0_MAG` | `B1RTN` | time, component（r, t, n） | nT、RTN |
| `fc.proton_density` | `DSCOVR_H1_FC` | `Np` | time | cm⁻³ |
| `fc.velocity` | `DSCOVR_H1_FC` | `V_GSE` | time, component | km/s、GSE |
| `fc.thermal_speed` | `DSCOVR_H1_FC` | `THERMAL_SPD` | time | km/s |
| `fc.proton_temperature` | `DSCOVR_H1_FC` | `THERMAL_TEMP` | time | K |
| `orbit.spacecraft_position` | `DSCOVR_ORBIT_PRE` | `GSE_POS` | time, component | km、地球中心GSE |
| `orbit.moon_position` | `DSCOVR_ORBIT_PRE` | `MOON_GSE_POS` | time, component | km、地球中心GSE |

元ファイルはNASA SPDFの日別CDF（`h0/mag/`、`h1/faraday_cup/`、`orbit/pre_or/`）です。Storeは`raw/dscovr/nasa-spdf/`以下に配布元の構造のまま保存します。[Storeの共有設定](../guide/store-sync.md)

CDFの欠損値はNaNに変換します。MAGの`data_quality`座標には`FLAG1`（0が良好）、Faraday Cupには`DQF`（0が良好、1が不良）を残し、自動では除きません。品質で絞る場合は上の例のように条件を指定します。

`thermal_speed`は太陽方向にほぼ垂直な向きの最確熱速度で、`proton_temperature`は同じ熱幅から求めた温度です。どちらも1分間に積算したスペクトルへのMaxwell分布の当てはめです。

## 時刻と取得状況

MAGの`Epoch1`は1秒平均の区間の中心、Faraday Cupは1分ごとの記録で、区間の中心を指します。スキーマの`time_reference`は`interval_center`、`integration_seconds`は1または60です。軌道は各時刻の位置（`instant`）です。時刻と変数の定義は[CDAWebのマスターCDF](https://spdf.gsfc.nasa.gov/pub/software/cdawlib/0MASTERS/)の`dscovr_h0_mag`・`dscovr_h1_fc`・`dscovr_orbit_pre`に従います。

`plan()`は通信せずに、読む日別ファイルとStoreでの状態を返します。データの無い日は`data.missing`に理由とともに残ります。`outside_coverage`はMAGで2015-06-08、Faraday Cupで2016-06-03より前の日です。予測軌道は配布元の一覧で判断します。

配布元に無い日は`not_in_archive`になります。

月面・月周回の観測と比べるときは、`orbit.moon_position`と太陽風の速度からL1から月までの伝播時間を見積もってください。地球のバウショック到達時刻に換算した太陽風は[OMNI](omni.md)で扱えます。
