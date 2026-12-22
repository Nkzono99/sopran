# Solar Orbiter MAG・SWA-PAS

Solar Orbiterは0.28〜1 auの間を巡り、内部太陽圏の太陽風を観測します。`sopran[solar-orbiter]`をインストールすると、MAGの1分値の磁場とSWA-PASの陽子モーメントを、配布元の時刻のまま読めます。[NASA CDAWebのデータ仕様](https://cdaweb.gsfc.nasa.gov/misc/NotesS.html)

```python
import sopran as spn

view = spn.view(time=spn.period("2022-03-10T00:00", "2022-03-10T06:00"))
field = view.solar_orbiter.mag.magnetic_field.load()
good = field.where(field.to_xarray().data_quality >= 3)
density = view.solar_orbiter.swa.proton_density.load()
spn.stack(good.lines(components="rtn"), density.line()).plot()
```

| `view.solar_orbiter`以下の入口 | 配布元のデータセット | CDF変数 | 次元 | 単位・座標系 |
|---|---|---|---|---|
| `mag.magnetic_field` | `SOLO_L2_MAG-RTN-NORMAL-1-MINUTE` | `B_RTN` | time, component（r, t, n） | nT、RTN |
| `swa.proton_density` | `SOLO_L2_SWA-PAS-GRND-MOM` | `N` | time | cm⁻³ |
| `swa.velocity` | `SOLO_L2_SWA-PAS-GRND-MOM` | `V_RTN` | time, component（r, t, n） | km/s、RTN |
| `swa.temperature` | `SOLO_L2_SWA-PAS-GRND-MOM` | `T` | time | eV |
| `swa.temperature_rtn` | `SOLO_L2_SWA-PAS-GRND-MOM` | `TxTyTz_RTN` | time, component（r, t, n） | eV、RTN |
| `swa.spacecraft_velocity` | `SOLO_L2_SWA-PAS-GRND-MOM` | `V_SOLO_RTN` | time, component（r, t, n） | km/s、RTN |

元ファイルはNASA SPDFの日別CDF（`mag/science/l2/rtn-normal-1-minute/`、`swa/science/l2/pas-grnd-mom/`）です。Storeは`raw/solar_orbiter/nasa-spdf/`以下に配布元の構造のまま保存します。[Storeの共有設定](../guide/store-sync.md)

CDFの欠損値はNaNに変換します。MAGの`data_quality`座標は配布元の`QUALITY_FLAG`で、0が不良、1が既知の問題あり、2がサーベイ品質、3が論文に使える品質、4が特に良好です。ほかのデータ源と違い、値が大きいほど良い品質です。自動では除かないので、上の例のように条件を指定します。

PASのモーメントは、分布の陽子部分から地上で計算した値です。配布元の`quality_factor`は意味がマスターCDFに書かれていないため読みません。PASのデータは配布元が利用前にMSSL-UCLへ相談するよう求めています。

## 時刻と取得状況

PASの`Epoch`は取得区間の中心です（`DELTA_PLUS_VAR`と`DELTA_MINUS_VAR`がどちらも`Half_interval`）。スキーマの`time_reference`は`interval_center`です。区間の長さは記録ごとに変わるため、`integration_seconds`は付けません。MAGの`EPOCH`は1分値の時刻ですが、1分のどこを指すかはマスターCDFに書かれていないため、`time_reference`を付けません。時刻と変数の定義は[CDAWebのマスターCDF](https://spdf.gsfc.nasa.gov/pub/software/cdawlib/0MASTERS/)の`solo_l2_mag-rtn-normal-1-minute`・`solo_l2_swa-pas-grnd-mom`に従います。

`plan()`は通信せずに、読む日別ファイルとStoreでの状態を返します。データの無い日は`data.missing`に理由とともに残り、配布元の一覧に無い日は`not_in_archive`になります。

太陽からの距離が1 auより小さい時期の観測を、地球近くの[ACE](ace.md)・[Wind](wind.md)や[Parker Solar Probe](psp.md)と比べるときは、太陽からの距離と経度の差を考えてください。
