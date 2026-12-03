# ACE MAG・SWEPAM

ACEは太陽・地球系のL1付近で太陽風を観測します。`sopran[ace]`をインストールすると、MAGの16秒磁場とSWEPAMの64秒プラズマを衛星での観測時刻で読めます。[NASA CDAWebのデータ仕様](https://cdaweb.gsfc.nasa.gov/misc/NotesA.html)

```python
import sopran as spn

view = spn.view(time=spn.period("2008-02-01T00:00", "2008-02-01T00:15"))
field = view.ace.mag.magnetic_field.load()
density = view.ace.swepam.proton_density.load()
field.where(field.to_xarray().data_quality == 0).plot()
```

| `view.ace`以下の入口 | CDF変数 | 次元 | 単位・座標系 |
|---|---|---|---|
| `mag.magnetic_field` | `BGSEc` | time, component | nT、GSE |
| `mag.magnetic_field_magnitude` | `Magnitude` | time | nT |
| `swepam.proton_density` | `Np` | time | cm⁻³ |
| `swepam.velocity` | `V_GSE` | time, component | km/s、GSE |
| `swepam.proton_speed` | `Vp` | time | km/s |
| `swepam.radial_proton_temperature` | `Tpr` | time | K |
| `swepam.spacecraft_position` | `SC_pos_GSE` | time, component | km、地球中心GSE |

MAGが配布する`Magnitude`は、磁場強度の区間平均です。`field.vector_magnitude()`は各区間の平均3成分から強度を計算するため、区間内で磁場の向きが変わると両者は異なります。[ACE MAGの平均方法](https://cdaweb.gsfc.nasa.gov/pub/data/ace/mag/mag_l2desc.html)

元ファイルはNASA SPDFの`AC_H0_MFI`と`AC_H0_SWE`の日別CDFです。Storeは`raw/ace/nasa-spdf/`以下に配布元の機器・プロダクト・年の構造で保存します。取得済みの期間は`load(download="never")`で共有先を含めて再読込できます。[Storeの共有設定](../guide/store-sync.md)

CDFの欠損値はNaNに変換します。MAGの`data_quality`には元の`Q_FLAG`を残します。0は良好、1は姿勢変更とその後の章動、2は不良または欠測です。品質で絞る場合は上の例のように条件を指定します。

選択範囲は各平均区間の開始時刻（UTC）に適用し、指定した終了時刻を含みません。月面・月周回の観測と突き合わせるときは、L1からの伝播時間を別途見積もってください。地球のバウショック到達時刻に換算した太陽風は[OMNI](omni.md)で扱えます。
