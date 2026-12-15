# THEMIS

THEMISのA・D・E（THEMIS-A、THEMIS-D、THEMIS-E）は、地球の磁気圏を周回する探査機です。
SOPRANはNASA SPDF（CDAWeb）のLevel 2の日別CDFを取得してStoreに置き、FGMとESAの量と、Level 1のstateの位置を読みます。
THEMIS-BとCは月周回のARTEMIS P1・P2で、`spn.artemis`で読みます。

## 入口

- `a.fgm.magnetic_field`、`a.fgm.magnetic_field_gsm`：スピン周期（約3秒）の磁場ベクトル（GSE・GSM、nT）。
- `a.esa.ion_energy_flux`、`a.esa.electron_energy_flux`：微分エネルギーフラックス。
  エネルギーは記録ごとの座標`energy`（`time, energy_bin`）。
- `a.esa.ion_density`、`a.esa.ion_velocity`（GSE）、`a.esa.electron_density`：地上処理のモーメント。
- `a.state.position`、`a.state.position_gsm`：地球中心の探査機位置（GSE・GSM、km）。
- `d`・`e`も同じ構成です。ESAは`mode="reduced"`（既定）・`"full"`・`"burst"`を選べます。

## 例

```python
import sopran as spn

th = spn.themis
time = spn.period("2008-02-26T03:00", "2008-02-26T06:00")

stack = spn.stack(
    th.a.esa.ion_energy_flux.spectrogram(time),
    th.a.fgm.magnetic_field_gsm.lines(time, components="xyz"),
)
plot_result = stack.plot()
```

取得方針は`download=`（`missing`・`never`・`always`）、ファイルが無い日の扱いは`missing=`（`empty`・`warn`・`error`）で指定します。
詳しくは公開ドキュメントのTHEMISのページを見てください。
