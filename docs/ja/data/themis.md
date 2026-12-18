# THEMIS

THEMISは、2007年2月17日に打ち上げた5機の探査機で地球の磁気圏とサブストームを調べるNASAのミッションです。
このうちA・D・E（THEMIS-A、THEMIS-D、THEMIS-E）が地球周回を続けており、SOPRANでは`spn.themis`で読みます。
BとCは月周回へ移ってARTEMIS P1・P2となったため、[ARTEMIS](artemis.md)（`spn.artemis`）で読みます。
SOPRANはNASA SPDFのCDFから、FGMの磁場、ESAのエネルギーフラックス・モーメント・品質フラグ、地球中心の探査機位置を読みます。
読み込みには`cdflib`と`xarray`が必要です（`[themis]`）。

## 変数

| 入口（`d`・`e`も同じ） | 次元 | 単位 | 内容 |
|---|---|---|---|
| `th.a.fgm.magnetic_field` | `time, component` | nT | スピン周期（約3秒）の磁場ベクトル（FGS、GSE）。別名`b` |
| `th.a.fgm.magnetic_field_gsm` | `time, component` | nT | 同じ磁場のGSM成分。別名`b_gsm` |
| `th.a.esa.ion_energy_flux` | `time, energy_bin` | eV/(cm^2 s sr eV) | イオンの微分エネルギーフラックス |
| `th.a.esa.electron_energy_flux` | `time, energy_bin` | eV/(cm^2 s sr eV) | 電子の微分エネルギーフラックス |
| `th.a.esa.ion_density` | `time` | cm^-3 | イオン密度（地上処理のモーメント） |
| `th.a.esa.ion_velocity` | `time, component` | km/s | イオンの速度（GSE） |
| `th.a.esa.electron_density` | `time` | cm^-3 | 電子密度 |
| `th.a.esa.ion_data_quality`、`electron_data_quality` | `time` | 1 | 選択したモードのESAモーメント品質フラグ |
| `th.a.state.position` | `time, component` | km | 地球中心GSEでの探査機位置。別名`pos` |
| `th.a.state.position_gsm` | `time, component` | km | 地球中心GSMでの探査機位置。別名`pos_gsm` |

CDFの変数名・単位・時刻の意味は、ARTEMISと同じTHEMISの製品仕様です（`tha_fgs_gse`、`tha_peir_density`、`tha_pos_gse`など）。
エネルギーフラックスのエネルギーは、記録ごとの座標`energy`（`time, energy_bin`、eV）で、元のビンのまま返します。

```python
th = spn.themis
time = spn.period("2008-02-26T03:00", "2008-02-26T06:00")

th.a.fgm.magnetic_field.plan(time)            # データセットIDと取得元のディレクトリ
b = th.a.fgm.magnetic_field_gsm.load(time)
flux = th.a.esa.ion_energy_flux.load(time)
pos = th.a.positions(time)                    # 地球中心GSEのPositions

spn.stack(
    th.a.esa.ion_energy_flux.spectrogram(time),
    th.a.esa.electron_energy_flux.spectrogram(time),
    th.a.fgm.magnetic_field_gsm.lines(time, components="xyz"),
).plot()
```

ESAのモード（`mode="reduced"`・`"full"`・`"burst"`）と品質フラグの扱いは[ARTEMIS](artemis.md)と同じです。

## 取得と置き場所

元ファイルは`https://spdf.gsfc.nasa.gov/pub/data/themis/<tha|thd|the>/l2/<fgm|esa>/YYYY/`にある
`tha_l2_fgm_YYYYMMDD_vNN.cdf`の形の日別ファイルで、位置は`l1/state/YYYY/`のLevel 1 CDFです。
年ごとのディレクトリの一覧からその日の最新版を選び、Storeの`raw/themis/nasa-spdf/themis/<tha|thd|the>/...`に置いて、
取得元とチェックサムを記録します。`download`と`missing`の扱いはARTEMISと同じです。

打ち上げ日（2007-02-17）より前の日は`outside_coverage`として扱います。
それ以降で配布元にファイルが無い日（機器の立ち上げ前や運用の休止など）は、一覧を見た上で`not_in_archive`になります。

## 解釈上の注意

- 磁場はスピン周期の値（FGS）の全品質の値を読みます。高時間分解能の`fgl`・`fgh`、品質で絞った`*Q`変数は読みません。
- 磁場と位置はGSEとGSMを配布ファイルの値のまま返し、SOPRANでは座標変換しません。
- ESAのモーメントは配布元の地上処理の値です。`*_data_quality`はモード別に読み、`0`は良好、`NaN`はフラグ欠損です。
- stateファイルの`*_pos_gse`・`*_pos_gsm`には単位の属性がありません。同じファイルの軌道図用の変数（`*_pos_gseV`など）がkmなので、kmとして扱います。

出典：[NASA SPDF THEMIS](https://spdf.gsfc.nasa.gov/pub/data/themis/)
