# Explorer 35

Explorer 35（AIMP-E）は1967年7月から1973年6月まで月を周回し、月の周りの磁場と太陽風を観測しました。`sopran[explorer35]`をインストールすると、NASA SPDFが年ごとのASCII表で配布する復元データを、配布元の時刻のまま読めます。[Explorer 35のSPDFの配布元](https://spdf.gsfc.nasa.gov/pub/data/explorer/explorer35/)

```python
import sopran as spn

view = spn.view(time=spn.period("1967-10-01T00:00", "1967-10-02T00:00"))
field = view.explorer35.mag.magnetic_field.load()
density = view.explorer35.plasma.ion_density.load()
spn.stack(field.lines(components="xyz"), density.line()).plot()
```

| `view.explorer35`以下の入口 | 配布元の表 | 次元 | 単位・座標系 |
|---|---|---|---|
| `mag.magnetic_field` | GSFC磁力計 81.92秒平均（`exp35_mag<年>.txt`） | time, component | nT、GSE |
| `mag.magnetic_field_magnitude` | 同上 | time | nT |
| `orbit.position_sse` | 同上 | time, component | km、月中心SSE |
| `orbit.position_gse` | 同上 | time, component | km、地球中心GSE |
| `plasma.ion_density` | MITプラズマ計 3分値（`explorer35_3min_plasma<年>.txt`） | time | cm⁻³ |
| `plasma.velocity` | 同上 | time, component | km/s、GSE |
| `plasma.flow_speed` | 同上 | time | km/s |
| `plasma.thermal_speed` | 同上 | time | km/s |

元ファイルはSPDFの`gsfc_magnetometer/82s_mag_data_ascii/`と`plasma_probe/3-min_interplanetary_plasma_param/`にある年ごとの表です。Storeは`raw/explorer35/nasa-spdf/`以下に配布元の構造のまま保存します。1年分の表を読んでから、選んだ時間に切り出します。[Storeの共有設定](../guide/store-sync.md)

列の位置と意味は各フォルダの`aareadme.txt`に従います。磁場の表の`data_quality`座標は配布元の品質フラグ（0が最良）で、自動では除きません。配布元によると、このフラグは磁場の値ではなく探査機の時計の読みの品質です。1972年の表には0の記録が無く（1か3）、`data_quality == 0`で選ぶと1972年がすべて除かれます。9だけで埋まった値（プラズマ表で位置が無い記録の`999.999`など）は欠測としてNaNにします。

## 位置

表の位置は地球半径（GSE）と月半径（SSE）で書かれています。SOPRANは月半径1737.4 km、地球半径6371.2 kmでkmに直し、換算を`conversion`属性に残します。配布元は換算に使った半径を書いていません。`view.explorer35.positions()`は`orbit.position_sse`から月中心の位置（`Positions`）を作り、ARTEMISや月面の観測との照合に使えます。

## 時刻と取得状況

磁場の表の時刻は81.92秒平均の区間の始まり（UTC）です。スキーマの`time_reference`は`interval_start`、`integration_seconds`は81.92です。プラズマの表は時刻が区間のどこかを書いていないため、`time_reference`を付けません。

`plan()`は通信せずに、読む年ごとのファイルとStoreでの状態を返します。データの無い区間は`data.missing`に理由とともに残ります。`outside_coverage`は磁場・位置で1967-07-19〜1972-02-23、プラズマで1967-07-25〜1968-07-03（NASA SPASEの記録）の外の区間です。表に記録が無い区間は`no_records`になります。
