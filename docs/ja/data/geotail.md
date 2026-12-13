# Geotail MGF・CPI

Geotailは地球磁気圏の尾部と、その周りの磁気圏境界・太陽風を観測しました。`sopran[geotail]`をインストールすると、MGFの約3秒の磁場と位置、CPIの太陽風解析器（SWA）と高温プラズマ解析器（HPA）のモーメントを、配布元の時刻のまま読めます。[NASA CDAWebのデータ仕様](https://cdaweb.gsfc.nasa.gov/misc/NotesG.html)

```python
import sopran as spn

view = spn.view(time=spn.period("1996-03-01T00:00", "1996-03-01T12:00"))
field = view.geotail.mgf.magnetic_field_gsm.load()
density = view.geotail.hpa.ion_density.load()
spn.stack(field.lines(components="xyz"), density.line()).plot()
```

| `view.geotail`以下の入口 | 配布元のデータセット | CDF変数 | 次元 | 単位・座標系 |
|---|---|---|---|---|
| `mgf.magnetic_field` | `GE_EDB3SEC_MGF` | `BGSE` | time, component | nT、GSE |
| `mgf.magnetic_field_gsm` | `GE_EDB3SEC_MGF` | `BGSM` | time, component | nT、GSM |
| `mgf.spacecraft_position` | `GE_EDB3SEC_MGF` | `XYZGSE` | time, component | 地球半径（Re）、地球中心GSE |
| `mgf.spacecraft_position_gsm` | `GE_EDB3SEC_MGF` | `XYZGSM` | time, component | 地球半径（Re）、地球中心GSM |
| `swa.ion_density` | `GE_H0_CPI` | `SW_P_Den` | time | cm⁻³ |
| `swa.velocity` | `GE_H0_CPI` | `SW_Vc` | time, component | km/s、GSE |
| `swa.ion_temperature` | `GE_H0_CPI` | `SW_T` | time | K |
| `hpa.ion_density` | `GE_HPAMOM_CPI` | `Density_i` | time | cm⁻³ |
| `hpa.ion_velocity` | `GE_HPAMOM_CPI` | `Velocity_i` | time, component | km/s、GSE |
| `hpa.ion_temperature` | `GE_HPAMOM_CPI` | `Temp_i` | time | K |
| `hpa.electron_density` | `GE_HPAMOM_CPI` | `Density_e` | time | cm⁻³ |
| `hpa.electron_temperature` | `GE_HPAMOM_CPI` | `Temp_e` | time | K |

元ファイルはNASA SPDFの日別CDF（`mgf/edb3sec_mgf/`、`cpi/cpi_h0/`、`cpi/cpi_hpamom/`）です。HPAのファイル名は`ge_HPAmom_cpi_19960301_v01.cdf`のように大文字と小文字が混ざっており、SOPRANはこの名前のまま扱います。Storeは`raw/geotail/nasa-spdf/`以下に配布元の構造のまま保存します。[Storeの共有設定](../guide/store-sync.md)

CDFの欠損値はNaNに変換します。これらのデータセットには品質フラグの変数が無いため、`data_quality`座標はありません。

## 使うときの注意

- **MGFのEditor-B 3秒値はBzのオフセットを補正していません**（配布元の説明による）。磁気圏尾部の弱い磁場や電流シートの解析でBzの符号や大きさを使うときは、オフセットの扱いを確かめてください。
- SWAの速度は太陽風中の陽子についてのモーメントです。配布元は、密度が0.3/cc未満のときは計数統計が悪いため速度と温度を使わないよう注意しています。磁気圏内ではHPAを使ってください。
- HPAのモーメントは磁気圏の高温プラズマ向けで、イオンと電子の密度・温度、イオンの速度を含みます。

## 時刻と取得状況

SWAとHPAの`Epoch`は「Time, centered」で、スキーマの`time_reference`は`interval_center`です。記録の間隔はSWAが約48秒、HPAが約72秒で、`integration_seconds`にはこの目安の値を入れています。MGFのマスターCDFは`Epoch`が区間のどこを指すかを書いていないため、`time_reference`は空です（約3秒間隔）。時刻と変数の定義は[CDAWebのマスターCDF](https://spdf.gsfc.nasa.gov/pub/software/cdawlib/0MASTERS/)の`ge_edb3sec_mgf`・`ge_h0_cpi`・`ge_hpamom_cpi`に従います。

`plan()`は通信せずに、読む日別ファイルとStoreでの状態を返します。データの無い日は`data.missing`に理由とともに残ります。`outside_coverage`はMGFで1993-09-01、SWAで1992-09-28、HPAで1992-10-06より前の日です。

Geotailは2022年に運用を終えています。配布元の一覧に無い日は`not_in_archive`になります。
