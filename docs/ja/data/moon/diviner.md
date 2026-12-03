# LRO Divinerの月面温度

`spn.moon.surface_temperature`は、LRO DivinerのGlobal Cumulative Products（GCP）から、指定した地方時と領域のボロメトリック輝度温度（K）を読みます。

```python
import sopran as spn

region = spn.Region(lon=(60, 63), lat=(17, 19))
temperature = spn.view(region=region).moon.surface_temperature
plan = temperature.plan(local_time_hours=12)
layer = temperature.load(local_time_hours=12)
layer.sample(lat=18.56, lon=61.81)
```

返り値は`RasterLayer`です。格子間隔は経緯度ともに0.5°です。`local_time_hours`は0以上24未満で、値を含む15分間のビンを選びます。
たとえば12は12:00以上12:15未満を指定し、結果に中心12.125時間とビン境界を記録します。
領域は東経正・惑星中心緯度で指定します。
経度の切れ目をまたぐ領域は、領域外のセルが少なくなる定義域を選びます。結果に使った定義域は`layer.metadata["lon_domain"]`で確認できます。
どちらの定義域でも領域が分かれる場合は、0.5°間隔を保ち、間にある領域外のセルをNaNにします。

NASA PDSから領域に交わる緯度帯の元テーブルを取得します。1帯は約156 MBで、Storeの`raw/moon/pds-diviner/`に保存します。
`plan()`で対象ファイルを確認でき、`download="never"`はStoreに保存済みのファイルを使います。
配布元が無効・不明として記録した`-9998`と`-9999`はNaNにします。

GCPは2009年7月〜2015年4月の観測を集計した地図です。個々の衛星観測に照合する場合は、月面位置と地方時から背景値として参照します。

## RDRで観測時刻とフットプリントを読む

```python
time = spn.period("2025-03-03T00:00:01", "2025-03-03T00:00:02")
rdr = spn.view(time=time).moon.diviner_rdr
samples = rdr.load(channel=5, missing="error")
```

`diviner_rdr`は検出器ごとの観測を`sample`軸の`xarray.Dataset`で返します。`time`（UTC）、`c`（チャネル）、`det`（検出器）、`clat`・`clon`（MOON_MEでのフットプリント緯度・経度）を保持します。
`tb`の意味と単位はチャネルで変わります。1・2は太陽照明に対する相対放射輝度（無次元）、3〜9は輝度温度（K）です。各行の単位は`tb_units`で確認できます。
`radiance`は放射輝度です。`qca`・`qge`・`qmi`には元の品質フラグを残し、`-9999`はNaNへ変換します。
`sclk`は整数秒と16ビットのカウンタをピリオドで結んだ配布元の文字列です。
`region=`または`View`の領域でフットプリントを選べます。取得単位は10分のZIPで、Storeの`raw/moon/pds-diviner-rdr/`に保存します。

[NASA PDS Diviner](https://pds-geosciences.wustl.edu/missions/lro/diviner.htm)
