# 座標変換

ベクトル量（磁場、位置）は、スキーマに座標系を持っています。たとえばLMAGの`magnetic_field`は`MOON_ME`、
`magnetic_field_gse`は`GSE`です。別の座標系への変換は`transform()`で明示し、
SPICEカーネルなど変換に使った条件を`FrameContext`にまとめて来歴に残します。

## 変換する

```python
# 変換元と変換先の両方の座標系を定義するカーネル（ここではメタカーネル）を渡す
frames = spn.FrameContext(spice_kernels=("kernels/kaguya.tm",))

b = spn.kaguya.lmag.magnetic_field.load(time)        # MOON_ME
b_sc = b.transform("SELENE_M_SPACECRAFT", context=frames)
b_sc.metadata["operations"]                           # 変換元・変換先・バックエンド・カーネルの記録
```

時刻ごとの3成分ベクトルの配列を直接変換することもできます。

```python
frames.transform_vectors(
    [[1.0, 0.0, 0.0]],
    times=["2008-01-01T00:00:00"],
    source_frame="MOON_ME",
    target_frame="SELENE_M_SPACECRAFT",
)
```

`View`から作る場合は`view.frame_context()`で、Viewに設定したSPICEカーネル・時刻系・バックエンドを使います。

## 変換の規則

- 同じ座標系への変換は恒等変換として記録だけを残します。
- 異なる座標系への変換は、現在`spiceypy`（SPICE）で行います。時刻カーネルと、変換元・変換先を定義する
  フレームカーネル・天体暦を`spice_kernels`に渡してください。足りない場合は推定で補わず`FrameTransformError`で止まります。
  `SSE`と`GSE`はNAIFの汎用カーネルに無いため、SOPRANが同梱するフレームカーネル（`sopran/frames/sopran_frames.tf`）で定義し、
  変換にこれらが含まれると自動で読み込みます。`SSE`はTHEMIS/ARTEMISのSPEDAS（`gse2sse.pro`、`sse2sel.pro`）と同じく、
  X軸が月から太陽の向き、Y軸が黄道北極（その日の黄道）とX軸の外積、Z軸がX×Yです。
  月は黄道面から外れるため、Z軸は黄道北極とわずかにずれます。`GSE`はX軸が地球から太陽の向きで、Z軸を黄道北極に合わせます。
- 磁場や速度のような向きを持つ量は、座標軸の回転だけを受けます。
- 長さの単位（`km`、`m`）を持つ配列は位置として扱い、変換先の座標系の原点が変換元と違えば原点も移します。
  SOPRANは`GSE`・`GSM`・`SM`の位置を地球中心、`SSE`・`SEL`・`MOON_ME`・`MOON_PA`・`IAU_MOON`の位置を月中心として扱います。
  たとえば`GSE`→`SSE`では回転に加えて地球から見た月の位置を引くため、惑星暦（DE421など）のカーネルも必要です。
  移した原点は配列の`attrs["origin"]`と`frame_transform`の記録に残ります。
  `J2000`のように原点を決めない座標系の位置を月中心・地球中心の座標系へ変換するときは、`attrs["origin"]`（`"EARTH"`、`"MOON"`など）を付けてください。
  無い場合は推定せず`FrameTransformError`になります。
- 時刻は`time_scale`（`utc`、`tdb`、`tt`。`et`は`tdb`、`tdt`は`tt`の別名）の時刻として解釈します。既定は`utc`で、
  それ以外の値は`ConfigError`になります。
- `GSE`・`GSM`・`SM`の間の変換は`spacepy`で行う予定で、まだ実装していません。
  `frames.plan("GSE", "GSM")`の`status`は`"planned"`になり、変換を試みると`FrameTransformError`になります。

`frames.plan(source, target)`は、実行せずに選ばれるバックエンドと状態を返します。

| 状態 | 意味 |
|---|---|
| `applied` | 同じ座標系（恒等変換） |
| `implemented` | SPICEの組み込み、NAIFの汎用カーネル、SOPRANのフレームカーネルで定義された座標系どうし |
| `needs_kernel_frame` | 機体座標系のように、ミッションのカーネルが定義する座標系を含む。そのカーネルを`spice_kernels`に渡す |
| `planned` | 実装予定（`GSE`・`GSM`・`SM`の間） |
| `unavailable` | 定義が1つに決まらないラベル（`SEL`、`Moon body-fixed`）を含む。データを定義の決まった座標系に付け替えてから変換する |

`frames.metadata()`は、環境にインストールされているバックエンド（`available_backends`）と、
SOPRANが実装済みとして扱うもの（`implemented_backends`）を分けて返します。

バックエンドは通常指定しません。研究上固定したい場合だけ、`FrameContext(default_backend="spiceypy")`や
`project.view(..., backend={"frames": "spiceypy"})`で指定します。

## SPICEカーネルの入手

月の座標系（`MOON_ME`・`MOON_PA`）、`SSE`、`GSE`の間の変換に必要なNAIFの汎用カーネル
（うるう秒、月の座標系と姿勢、DE421）は`spn.frames.moon_spice_kernels()`で取得できます。
Storeの`raw/spice/naif-generic-kernels/generic_kernels/`に置き、手元にあるものは取得し直しません。

```python
frames = spn.FrameContext(spice_kernels=spn.frames.moon_spice_kernels())
art = spn.artemis.p1.state.position.load(time)          # SSE（月中心）
art_me = art.transform("MOON_ME", context=frames)
```

KAGUYAの`orbit.sza`はカーネルを渡さない場合、同じカーネルを使います。
KAGUYAの姿勢を含むカーネルは`sopran.missions.kaguya.selene_spice_kernels(store, time)`で取得できます。

## 主な座標系

| 名前 | 意味 |
|---|---|
| `MOON_ME` | 月固定のMean Earth/Polar Axis系 |
| `MOON_PA` | 月固定のPrincipal Axis系 |
| `SSE` | 月中心のSelenocentric Solar Ecliptic系 |
| `GSE` | 地球中心のGeocentric Solar Ecliptic系 |
| `GSM` | 地球中心のGeocentric Solar Magnetospheric系 |
| `SELENE_M_SPACECRAFT` | KAGUYA（SELENE）の機体座標系。PACEの視線方向の基準 |
