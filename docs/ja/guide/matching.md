# 複数の観測を照合する

着陸機と周回機、上流の太陽風と月周辺の観測のように、別々の観測を時刻と位置で突き合わせるには`spn.match`を使います。
基準の時刻ごとに比べる相手の観測を1つ選び、その観測時刻、時間差、両者の位置と距離、照合できなかった理由を行ごとに残します。
測った値を補間しないことと、基準の時刻を1つも捨てないことが、[時刻をそろえる](alignment.md)の`resample_like`との違いです。

## 時刻で照合する

```python
import sopran as spn

time = spn.period("2025-03-03T19:00", "2025-03-03T19:05")
lms = spn.blue_ghost.lms.magnetic_field.load(time)           # 基準（1 Hz）
fgm = spn.artemis.p1.fgm.magnetic_field.load(
    spn.period("2025-03-03T18:59:58", "2025-03-03T19:05:02")
)

result = spn.match(lms, fgm, tolerance="2s")
table = result.to_pandas()
table[result.matched]                                        # 採用した行
result.reason_counts()                                       # {'matched': ..., 'no_sample': ...}
```

基準には`SopranArray`（その観測時刻）、`spn.time_bins(...)`（ビンの中心）、時刻の列のどれでも渡せます。
時刻はUTCどうしで比べ、UTC以外の時刻系の観測は例外になります。
相手の選び方は`method`で決めます。

| `method` | 選ぶサンプル |
|---|---|
| `"nearest"` | `tolerance`以内で最も近く、値が欠損でないサンプル |
| `"containing"` | 積分区間が基準の時刻を含むサンプル |

`"containing"`は、OMNIの1時間値のように区間を代表する値に使います。区間は`integration_time`座標か、
スキーマの`integration_seconds`と`time_reference`（区間の始め・中央・終わりのどこに時刻があるか）から決めます。
どちらも無い観測では例外になります。

## 照合結果の列と理由

| 列 | 内容 |
|---|---|
| `reference_time` | 基準の時刻（UTC） |
| `source_time` | 選んだ相手の観測時刻。相手が無い行は`NaT` |
| `dt_seconds` | `source_time - reference_time`（秒） |
| `source_index` | 選んだサンプルの、相手の配列での位置。サンプルが無い行は`-1` |
| `source_start`、`source_stop` | `"containing"`のとき、選んだサンプルの積分区間 |
| `<名前>`、`<名前>_<成分>` | 相手の値。ベクトルは成分ごとの列 |
| `position_time` | 位置を評価した時刻 |
| `reference_x_km`など | 位置を渡したときの、共通の座標系での両者の位置 |
| `distance_km` | 両者の距離 |
| `reason` | 行の判定 |

| `reason` | 意味 |
|---|---|
| `matched` | 採用した行 |
| `missing_value` | 許容範囲内にサンプルはあるが、値が欠損（NaN） |
| `no_sample` | 相手のデータはあるが、許容範囲内・区間内にサンプルが無い |
| `not_downloaded`など | 相手のその時刻のファイルが無い。読み込み時の[欠測の理由](arrays.md#欠測の理由)をそのまま使う |
| `no_position` | どちらかの位置が分からない |
| `beyond_distance` | `max_distance_km`より遠い |

距離だけで外した行も相手の値と距離を残すので、しきい値を変えて見直せます。採用する行は`reason == "matched"`で選びます。

## 位置と距離を加える

```python
site = spn.blue_ghost.landing_site                           # 月面固定座標の着陸地点
probe = spn.artemis.p1.positions(spn.period("2025-03-03T18:59", "2025-03-03T19:06"))

frames = spn.FrameContext(spice_kernels=spn.frames.moon_spice_kernels())
result = spn.match(
    lms, fgm, tolerance="2s",
    reference_position=site, source_position=probe,
    context=frames,
)
```

この5分間はLMSの300行中278行で磁場と距離がそろいました。`no_sample`は21行、`no_position`は1行です。FGMの取得区間を照合の許容幅だけ広げ、衛星位置は前後1分も取得して両端で補間できるようにしています。距離を制限する場合は`max_distance_km`を指定します。

位置は`spn.Positions`で表します。座標系、原点（月中心・地球中心）、時刻系、位置の定義
（`spacecraft`、`landing_site`、`surface_point`、`subsatellite_point`、`footprint`）を持ちます。
着陸地点のような固定点は`spn.Positions.surface_site(name, latitude_deg=..., longitude_deg=...)`で作り、
その座標系（既定は`MOON_ME`）でだけ固定です。

照合では両者を`frame`（既定は基準の位置の座標系）へ変換し、両者の位置を同じ時刻（`position_time`。相手のサンプルの観測時刻、
サンプルが無い行は基準の時刻）で評価して、その時点の距離を求めます。同じ時刻の2点の距離は、原点が同じならどの座標系で測っても変わりません。
変換後に座標軸か原点がそろわないときは`FrameTransformError`になります。
時系列の位置は、間隔が`position_max_gap`（既定はサンプル間隔の中央値の2倍）以下の前後のサンプルで線形補間し、
それより広い切れ目では`no_position`になります。座標変換と原点の移動は[座標変換](frames.md)と同じ規則です。

## 結果を保存する

```python
result.write_parquet("lms_artemis_20250303.parquet")         # 照合の条件をParquetのメタデータに残す
result.write_dataset(spn.Store(), "analysis.lms_artemis.fgm") # Storeのデータセットとして保存
result.metadata()
```

`metadata()`には、方法と許容範囲、相手の単位・座標系・時刻系・時刻の位置、相手の欠測の理由、
共通の座標系と原点、両者の位置の定義、入力ファイルが入ります。保存したファイルにも同じ内容を書きます。
