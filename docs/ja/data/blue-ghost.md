# Blue Ghost 1 LMS

`spn.blue_ghost.lms`は、月面に設置されたLunar Magnetotelluric Sounderが測った校正済みの1 Hz磁場・電場を読みます。
`pip install "sopran[blue-ghost]"`で読み込みに必要な依存を導入します。

| 入口 | 次元 | 単位 | 成分 |
|---|---|---|---|
| `lms.magnetic_field` | `time, component` | nT | 着陸地点の東・北・上 |
| `lms.electric_field` | `time, component` | mV/m | 着陸地点の東・北 |

```python
import sopran as spn

view = spn.view(time=spn.period("2025-03-03T19:00", "2025-03-03T19:10"))
lms = view.blue_ghost.lms
field = lms.magnetic_field.load()
spn.stack(lms.magnetic_field.lines(), lms.electric_field.lines()).plot()
```

時刻には配布ファイルの年月日と小数秒を使います。配布元のUnix秒列は`unix_time_reported`に保持します。
電場の配布製品名は「Calibrated Differential Voltages」で、収録値の単位は mV/m です。
LROCが着陸後に撮像した位置（北緯18.5623度、東経61.8103度、標高−3.650 km）を結果に記録します。`spn.blue_ghost.landing_site`を`spn.match`に渡すと周回機までの距離を計算できます。

NASA PDS PPIの科学観測フェーズの日別CSVを、Storeの`raw/blue_ghost/pds-ppi/`に保存します。
`plan()`で取得先を確認できます。ファイルのない日は既定で空の結果になり、`missing="warn"`や`"error"`で確認できます。
[LMSアーカイブ](https://pds.nasa.gov/ds-view/pds/viewBundle.jsp?identifier=urn:nasa:pds:clps_to_19d_lms&version=1.0) · [LROCの着陸機撮像](https://lroc.im-ldi.com/images/1407)
