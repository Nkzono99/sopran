# IMP 8 MAG・MITプラズマ

IMP 8は1973年から2006年まで、月とほぼ同じ約35地球半径の軌道を回り、毎周回で太陽風・磁気シース・磁気圏尾部を横切りました。`sopran[imp8]`を入れると、15.36秒値の磁場と位置、MITファラデーカップの陽子fit値を配布元の時刻のまま読めます。期間はApolloの月面観測と重なり、その時代の月の上流と磁気圏尾部の状態を与えます。 [NASA CDAWebのデータセットの説明](https://cdaweb.gsfc.nasa.gov/misc/NotesI.html)

```python
import sopran as spn

view = spn.view(time=spn.period("1978-01-10T00:00", "1978-01-10T12:00"))
field = view.imp8.mag.magnetic_field.load()
density = view.imp8.plasma.proton_density.load()
region = view.imp8.plasma.region.load()
spn.stack(field.lines(components="xyz"), density.line(), region.line()).plot()
```

| `view.imp8`の下の入口 | 配布元のデータセット | CDFの変数 | 次元 | 単位と座標系 |
|---|---|---|---|---|
| `mag.magnetic_field` | `I8_15SEC_MAG` | `B_Vector_GSE` | time, component | nT、GSE |
| `mag.magnetic_field_gsm` | `I8_15SEC_MAG` | `B_Vector_GSM` | time, component | nT、GSM |
| `mag.magnetic_field_magnitude` | `I8_15SEC_MAG` | `F1_Average_B_15s` | time | nT |
| `mag.solar_wind_flag` | `I8_15SEC_MAG` | `SW_flag` | time | 0が太陽風、1がそれ以外 |
| `orbit.spacecraft_position` | `I8_15SEC_MAG` | `SC_Pos_GSE` | time, component | 地球半径、地球中心GSE |
| `orbit.spacecraft_position_gsm` | `I8_15SEC_MAG` | `SC_Pos_GSM` | time, component | 地球半径、地球中心GSM |
| `plasma.proton_density` | `I8_H0_MITPLASMA` | `proton_density_fit` | time | cm⁻³ |
| `plasma.flow_speed` | `I8_H0_MITPLASMA` | `V_fit` | time | km/s |
| `plasma.thermal_speed` | `I8_H0_MITPLASMA` | `protonV_thermal_fit` | time | km/s |
| `plasma.flow_angle_ew` | `I8_H0_MITPLASMA` | `EW_flowangle_best` | time | deg |
| `plasma.region` | `I8_H0_MITPLASMA` | `Region` | time | 1が太陽風、2が太陽風か磁気シース、3が磁気シースか磁気圏 |

StoreはNASA SPDFの日別CDF（`mag/mag_15sec_cdaweb/`、`plasma_mit/mitplasma_h0/`）を、配布元のディレクトリのまま`raw/imp8/nasa-spdf/`に置きます。 [Storeの共有](../guide/store-sync.md)

CDFのfill値はフラグの9も含めてNaNになります。プラズマの値は領域で選ばないfit値で、太陽風だけを残す配布元の`_rfilt`版は読みません。領域は`plasma.region`か`mag.solar_wind_flag`で明示的に選んでください。配布元には流速ベクトルがなく、速さと流れの角度だけがあります。

## 時刻と取得できる期間

磁場の`Epoch`は「15.36秒平均の最後のデータ列の時刻」で、プラズマのファイルは時刻を「Time」としか書いていません。そのためスキーマは`time_reference`を宣言せず、磁場の変数だけ`integration_seconds=15.36`を持ちます。時刻と変数は`i8_15sec_mag`と`i8_h0_mitplasma`の[CDAWebのマスターCDF](https://spdf.gsfc.nasa.gov/pub/software/cdawlib/0MASTERS/)に従います。

`plan()`は通信せずに、読み込む日別ファイルとStoreでの状態を並べます。データの無い日は理由つきで`data.missing`に残ります。`outside_coverage`は磁場では1973-10-30より前、プラズマでは1973-10-31より前の日です。追跡の欠けを含め、配布元に無い日は`not_in_archive`になります。

位置は配布元のとおり地球半径です。`spn.Positions`で使うときはkmに直してください。
