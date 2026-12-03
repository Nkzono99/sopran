# Chandrayaan-1 SARA・M³

## M³の波長別反射率

```python
import sopran as spn

strip = spn.chandrayaan1.m3.load("M3G20081118T222604", wavelength_nm=750)
strip.reflectance.isel(wavelength=0).plot.imshow()
```

`[chandrayaan1]` extraで、NASA PDS ImagingのLevel 2反射率と、同じ観測IDのLevel 1B位置データを読みます。
`wavelength_nm=`は最も近い配布バンドを選び、実際の中心波長（nm）を座標に残します。省略すると全バンドを返します。
`reflectance`は無次元で、各画素の経緯度と月中心からの距離（m）をMOON_MEで保持します。出力は観測ストリップの画素格子です。
Level 1Bの`TIM.TAB`から画像行ごとの`time`（UTC）を付け、`View`の期間や`time=`で行を選べます。
`plan()`で取得元を確認できます。`wavelength_nm=`を指定した場合も元の画像ファイルは全体を取得します。Storeの`raw/chandrayaan1/pds-imaging/`に保存します。
手元に異なる版がある場合は、対応するRFL・LOC・TIMを`read_product()`へ渡して版の組み合わせを指定できます。

[NASA PDS M³ Level 2](https://pds.nasa.gov/ds-view/pds/viewDataset.jsp?dsid=CH1-ORB-L-M3-4-L2-REFLECTANCE-V1.0)

## SARAのEDR

`spn.chandrayaan1.sara`から、SWIMのイオンとCENAの中性原子のExperiment Data Records（EDR）を読みます。
`pip install "sopran[chandrayaan1]"`で読み込みに必要な依存を導入します。

```python
import sopran as spn

time = spn.period("2009-03-09T04:34:48", "2009-03-09T04:34:50")
swim = spn.view(time=time).chandrayaan1.sara.swim
products = swim.load()
counts = products[0].accumulation_counts.to_xarray()
```

`load()`は元の製品ごとに`SaraObservation`を返します。UTCの時刻は各測定の開始です。軌道番号、積分サイクル数、利用できる衛星直下点・高度・圧縮モードを保持します。
2桁の品質コードは、1桁目がデータの品質、2桁目が時刻の品質です。時刻に既知の問題がない製品は2桁目が3です。

| 変数 | 次元 | 内容 |
|---|---|---|
| `accumulation_counts` | `time, accumulation_bin` | EDRの積算行列 |
| `scaling_counts` | `time, scaling_bin` | EDRのスケーリング行列 |

行列は配布された計数値を元の列順で保持します。`pds_axis_names`と`pds_axis_lengths`はラベルにある軸名と長さです。
CENAのカウンターモードでは、配布製品にスケーリング行列がないため、`scaling_bin`の長さは0です。
フラックスへの校正と圧縮の復元は今後の対応です。

ESA PSAのEPN-TAPで期間に該当する製品を選び、PDS3ラベルとASCII表を含むZIPをStoreの`raw/chandrayaan1/esa-psa/`に置きます。
保存済みのZIP単体は`swim.read_product(path)`で読めます。
配布元が`QUESTIONABLE`に置いた製品も使う場合は`include_questionable=True`を指定します。
[ESA SWIM](https://doi.org/10.5270/esa-f282cwo) · [ESA CENA](https://doi.org/10.5270/esa-1i7js7s)
