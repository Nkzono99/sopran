# MMS FGM・FPI

Magnetospheric Multiscale（MMS）の4機（`mms1`〜`mms4`）の磁場（FGM）と、
イオン・電子のモーメント（FPIのfast survey）を観測時刻のまま読みます。
磁気圏界面・磁気リコネクション・バウショックなど、地球近傍のプラズマ境界を見るためのデータです。`[mms]` extraが必要です。

```python
import sopran as spn

view = spn.view(time=spn.period("2015-10-16T13:00", "2015-10-16T13:10"))
field = view.mms.mms1.fgm.magnetic_field.load()
ions = view.mms.mms1.fpi.ion_energy_flux.load()
electrons = view.mms.mms1.fpi.electron_density.load()
field.to_xarray().data_quality
ions.spectrogram(y="energy").show()
```

`<n>`は機体の番号（1〜4）、`mms<n>`は`view.mms.mms1`などの入口です。

| 入口 | 次元 | 単位・座標系 | 配布変数 |
|---|---|---|---|
| `mms<n>.fgm.magnetic_field` | `time, component` | `nT`、GSE | `MMS<n>_FGM_SRVY_L2`の`mms<n>_fgm_b_gse_srvy_l2`（x・y・z成分） |
| `mms<n>.fgm.position` | `time, component` | `km`、GSE（地球中心） | `MMS<n>_FGM_SRVY_L2`の`mms<n>_fgm_r_gse_srvy_l2`（x・y・z成分） |
| `mms<n>.fpi.ion_density` | `time` | `cm^-3` | `MMS<n>_FPI_FAST_L2_DIS-MOMS`の`mms<n>_dis_numberdensity_fast` |
| `mms<n>.fpi.ion_velocity` | `time, component` | `km/s`、GSE | `MMS<n>_FPI_FAST_L2_DIS-MOMS`の`mms<n>_dis_bulkv_gse_fast` |
| `mms<n>.fpi.ion_temperature_parallel` | `time` | `eV` | `MMS<n>_FPI_FAST_L2_DIS-MOMS`の`mms<n>_dis_temppara_fast` |
| `mms<n>.fpi.ion_temperature_perpendicular` | `time` | `eV` | `MMS<n>_FPI_FAST_L2_DIS-MOMS`の`mms<n>_dis_tempperp_fast` |
| `mms<n>.fpi.ion_energy_flux` | `time, energy_bin` | `eV/(cm^2 s sr eV)` | `MMS<n>_FPI_FAST_L2_DIS-MOMS`の`mms<n>_dis_energyspectr_omni_fast` |
| `mms<n>.fpi.electron_*` | 同上 | 同上 | `MMS<n>_FPI_FAST_L2_DES-MOMS`の`mms<n>_des_*`（イオンと同じ5変数） |

SPDFのCDF（`<YYYY>/<MM>/`の月別フォルダ、`_vX.Y.Z`の版）から最も新しい版を選び、
Storeの`raw/mms/nasa-spdf/`へ配布元と同じ構成（例：`mms1/fgm/srvy/l2/2015/10/`）で保存します。
版は数として比べます（`v4.10.0`は`v4.9.1`より新しい）。CDFの欠損値はNaNにします。

- FGMは1日1ファイルです。磁場は品質で除いていない全記録の変数を読み、`mms<n>_fgm_flag_srvy_l2`を`data_quality`座標として付けます（`0`が良好、`0`以外は使わない値）。
  配布値の4成分目（|B|、|r|）は落とします。毎秒8点または16点で、モードで変わります。
- `fgm.position`は30秒値の確定軌道です。`spn.mms.mms1.positions()`はこれから`origin="EARTH"`の位置を返します。
- FPIは1日を数個のファイル（`..._<YYYYMMDD><hhmmss>_v*.cdf`、名前の時刻はファイルの開始時刻）に分けています。
  `load()`は時間範囲にかかるファイルだけを読みます。どのファイルがあるかを知るため、`download="never"`以外では配布元の月別ディレクトリの一覧を読みます。
- FPIの値には`mms<n>_dis_errorflags_fast`（電子は`des`）を`data_quality`座標として付けます。`0`が問題なしで、ビットごとに意味を持ちます。
- エネルギースペクトルは全方向の微分エネルギーフラックスです。配布元の単位`keV/(cm^2 s sr keV)`は`eV/(cm^2 s sr eV)`と同じ値です。
  エネルギー表`mms<n>_dis_energy_fast`は記録ごとの値で、`(time, energy_bin)`の`energy`座標（eV）として付けます。

## 時刻と取得状況

時刻は探査機での観測時刻（UTC、CDFのTT2000から変換）です。
配布元のマスターCDFでは、FPIの時刻は4.5秒の積算の開始時刻（`time_reference="interval_start"`）です。
FGMの時刻は区間の中心と書かれていますが未確定（TBC）のため、指定しません。

`plan()`は通信せずに、読むファイルとStoreでの状態（`local`・`shared`・`remote`・`unavailable`）、月別ディレクトリを返します。
FPIで手元にファイルが無い日は、`..._<YYYYMMDD>??????_v*.cdf`を1件として示します。
データの無い日は`load()`の結果の`availability`に理由とともに残ります。理由は`not_downloaded`、`not_in_archive`、`outside_coverage`、`no_records`です。
観測開始日はNASA SPASEのデータセット記録によります（FGMは2015-09-01、FPIはmms1が2015-07-15、mms2が2015-06-22、mms3が2015-05-06、mms4が2015-07-28）。
最近の観測は公開まで時間がかかります。

```python
plan = view.mms.mms2.fpi.electron_density.plan()
density = view.mms.mms2.fpi.electron_density.load(missing="warn")
density.missing
```

[pySPEDASのMMS読み込み](https://github.com/spedas/pyspedas/tree/master/pyspedas/projects/mms) · [NASA SPDFのMMSデータ](https://spdf.gsfc.nasa.gov/pub/data/mms/)
