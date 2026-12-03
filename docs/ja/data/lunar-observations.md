# LADEEと月面着陸機の観測

LADEEの周回観測、Apolloの月面プラズマ観測、IM-1の電波観測、Chandrayaan-3のLangmuirプローブ観測を読み込みます。
PDS4表には`[pds]`、ROLSESには`[im1]`が必要です。

## LADEEの衝突イベントとスペクトル

```python
import sopran as spn

impacts = spn.ladee.ldex.load("mass_13297_13304.xml")
mass_scan = spn.ladee.nms.load("2014-03/nms_cal_sci_37071_20140331_232205.xml")
uv = spn.ladee.uvs.load("0011L/UVS_CAL_0011l_0000.XML")
```

| 入口 | 読み込んだ表の軸 | 主な変数 |
|---|---|---|
| `ladee.ldex` | `time`（衝突のUTC時刻） | `MASS`（kg）、`MCP_CHARGE`（C）、`QUALITY`、`SATURATED` |
| `ladee.nms` | `record`（積分区間ごとの走査記録） | `Time`（SCLKの秒）、`Integration_Period`（s）、`Mass`（u/e）、`Counts_Per_Second`（Hz） |
| `ladee.uvs` | `wavelength`（nm） | `Flux`（W/(nm m² sr)）。ラベルに観測の開始・終了UTC |

観測を選ぶには、配布ディレクトリから相対ラベル名を指定します。ラベルと表はStoreの`raw/ladee/pds-atmospheres/`に保存します。
NMSのSCLKからUTCへの変換と、各観測のSPICE幾何は別途必要です。UVSは配布元の波長校正表を読み、スペクトルの画素に波長を付けます。
期間を指定するとLDEXは衝突時刻で絞り、NMSとUVSはラベルの観測区間との重複を確認して製品全体を返します。

[NASA PDSのLADEEアーカイブ](https://pdsatmospheres.nmsu.edu/data_and_services/atmospheres_data/LADEE/mainr.html)

## ApolloのSWSとCPLEE

```python
(sws,) = spn.apollo.sws.load(spn.period("1971-11-10T00:00", "1971-11-10T00:02"))
(cplee,) = spn.apollo.cplee.load(spn.period("1973-01-01T17:44", "1973-01-01T17:45"))
```

日ごとに`xarray.Dataset`を返し、`time`を指定範囲のUTCに絞ります。`site_latitude`と`site_longitude`はLROCのALSEP中央局の座標です。
Apollo 12 SWSの28秒表には`DENSITY`（protons/cm³）、`VEL`（km/s）、`VTH`（km/s）、`FLAG`があります。
Apollo 14 CPLEEには分析器A/Bの電子・イオンフラックス（1/(cm² s sr eV)）と`mode_step`があり、15チャネルの中心エネルギーは分析器・粒子別の`energy_ea`、`energy_eb`、`energy_pa`、`energy_pb`（eV）です。
CPLEEの中心エネルギーを含む補助表もStoreへ保存します。

[NASA PDSのApolloアーカイブ](https://pds-geosciences.wustl.edu/missions/apollo/) · [LROCのALSEP座標](https://lroc.im-ldi.com/images/938)

## IM-1のROLSES

```python
spectrum = spn.im1.rolses.load(phase="surface", antenna="A", band="low")
spn.stack(spectrum.spectrogram(y="frequency")).plot()
```

スペクトルの軸は`time`（UTC）と`frequency`（kHz）です。`quantity="voltage"`で電圧（mV）を選べます。既定はパワースペクトル密度（mV²/(m² Hz)）です。
`phase="surface"`は2024年2月27日の製品を選びます。2月26日のチェックアウトは`"surface_checkout"`、月周回中は`"orbit"`、地上試験は`"ground"`です。
`antenna`にはPDSのDSP入力A〜Dを指定します。`antenna_status`座標の`0`は収納状態、`1`は展開済みです。

[NASA PDSのROLSES校正済みスペクトル](https://pds.nasa.gov/ds-view/pds/viewCollection.jsp?identifier=urn:nasa:pds:clps_to2_im_rolses:data_cal_efl_spectra)

## Chandrayaan-3のRAMBHA-LP

PRADANで取得した製品のXMLラベルとデータファイルを同じディレクトリに置き、`spn.chandrayaan3.rambha_lp.read_product(label)`で読みます。
返り値は配布元の変数名・単位・測定値を持つ`xarray.Dataset`です。`utc_field`にラベル内のUTC列名を渡すと、その時刻で`View`や`time=`の期間を選べます。
この入口はPDS4の表を対象にしています。電圧掃引からの密度推定と、PRADANの実ファイルを使った動作確認は未実施です。

[ISROのデータ公開案内](https://www.isro.gov.in/Release_of_Chandrayaan-3_science_data_to_the_Scientific_Community.html) · [PRADAN](https://pradan.issdc.gov.in/ch3/) · [LROCの着陸地点](https://lroc.im-ldi.com/images/1314)
