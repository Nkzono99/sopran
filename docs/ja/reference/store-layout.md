# Storeのファイル構造

Storeのディレクトリとファイルの形式です。使い方は[Storeにデータを保存する](../guide/store.md)、
別の計算機への移動は[Storeを別マシンへ運ぶ](../guide/store-sync.md)にあります。

```text
/path/to/sopran_data/
  raw/          配布元の元ファイル
  normalized/   機器の標準的な物理量
  features/     SOPRANが計算した派生量
  models/       校正・モデル当てはめの結果
  databases/    研究テーマごとに採用した表
  cache/        再生成できる一時ファイル（計算機ごと）
  registry/     検索用の索引（計算機ごと、自動生成）
```

## 元ファイル

```text
raw/<mission>/<provider>/<provider_path>
raw/<mission>/<provider>/<provider_path>.sopran.json
```

`provider_path`は配布元のアーカイブでのパスで、取得元のURLは配布元のベースURLにこのパスをつないだものです。
たとえばARTEMIS P1のFGMは`raw/artemis/nasa-spdf/themis/thb/l2/fgm/2011/thb_l2_fgm_20110701_v01.cdf`、
NAIFの汎用カーネルは`raw/spice/naif-generic-kernels/generic_kernels/lsk/naif0012.tls`に置きます。
`<mission>`はミッション名、SPICEの汎用カーネルでは`spice`です。

付属JSONには次を記録します。

| キー | 内容 |
|---|---|
| `path` | Storeのルートからの相対パス |
| `filename`、`mission`、`provider`、`provider_path`、`version` | 配布元での識別 |
| `download_url`、`acquired_at` | 取得元と取得日時（UTC） |
| `checksum`、`size_bytes` | sha256とバイト数 |
| `migrated_without_manifest` | 付属JSONの無いファイルを移行で登録したとき`true` |

### 以前の配置からの移行

以前の版は一部の元ファイルを別の場所に置いていました（`raw/artemis/themis/`、`raw/omni/omni2_YYYY.dat`、`raw/kaguya/pds3/`、
`raw/spice/kernels/`など）。`sopran-store migrate-raw`は、各ミッションが登録した移行規則か付属JSONの
`mission`・`provider`・`provider_path`から新しい場所を決め、ファイルと付属JSONを移します（[コマンドライン](cli.md#sopran-store)）。
移したファイルを`source_files`などで参照するデータセットのマニフェストも書き換えます。
移す先に別のファイルがあるときは上書きせず`conflicts`に、規則も付属JSONも無いファイルは`unmanaged`に挙げて残します。
変更の記録は`registry/raw-migration-<UTC時刻>.jsonl`（変更の前に1行ずつ追記するJSON Lines）に書き、`sopran-store revert-raw <記録>`で元に戻せます。移行後に内容が変わったファイルがあれば、SHA-256を照合して復元を中断します。

## データセット

```text
<layer>/<データセットIDの「.」を「/」にしたパス>/
  dataset.json        マニフェスト
  schema.json         変数・次元・単位・座標系
  catalog.parquet     シャードの索引（付属JSONから作り直せる）
  shards/             Parquetのシャードと、それぞれの <shard>.sopran.json
  logs/               Pipelineの実行記録 <run_id>.json
  preview/            Pipelineのクイックルック
  work/               実行途中のファイル（計算機ごと）
```

日別に分けたシャードは`shards/year=2008/month=01/day=01/part-000.parquet`のようなHive形式のパスです。
計算条件の違う結果は、同じデータセットIDの下の`variants/<variant_id>/`に、上と同じ構成で並べます。

```text
features/kaguya/lmag/magnetic_connection/variants/sphere_1737.4_both/
```

### マニフェスト（`dataset.json`）

| キー | 内容 |
|---|---|
| `dataset_id`、`layer`、`mission`、`instrument`、`product` | データセットの識別 |
| `version` | 内容の版（既定`"1"`） |
| `schema_version` | スキーマの版 |
| `status` | `scratch`、`candidate`（既定）、`adopted`、`deprecated` |
| `managed` | SOPRANが自動で作り再利用するデータセットか。同期の既定の対象になる |
| `time_coverage` | データの期間 |
| `source_files`、`source_datasets` | Store内の入力ファイル（ルートからの相対パス）と入力データセット |
| `external_source_files` | Store外の入力ファイル（手元のSPICEカーネルなど）。`name`・`checksum`（sha256）・`size_bytes`だけを記録し、パスは書かない。書き込み時に読めなかったファイルは`checksum`と`size_bytes`が`null`。外部の入力があるときだけ置く |
| `provenance` | 来歴。Pipelineの段・期間・ダウンロード方針・run ID、解析条件（`context`）など |
| `parameters` | 生成に使った設定。処理履歴（`operations`）、時刻合わせの設定（`alignment`）など |
| `partitioning` | シャードの分け方（例：`["year", "month", "day"]`） |
| `producer`、`software`、`created_at` | 作った処理、SOPRANとPythonの版、作成日時 |

以前の版が`source_files`に書いたStore外の絶対パスも読めます。これはStore外の入力として扱い、
`store.verify_dataset()`はStore内の元ファイルだけを照合します。

Parquetのデータセットは、スキーマの次元と表の列の対応を`storage_layout`に記録します。

```json
{
  "storage_layout": {
    "format": "parquet",
    "layout": "long",
    "index_columns": ["time", "energy", "look"],
    "value_columns": ["counts"],
    "encoded_dims": []
  }
}
```

`layout="array"`では、`time`などの索引列と配列値の列だけを持ち、展開していない次元を`encoded_dims`に入れます。

### カタログ（`catalog.parquet`）

| 列 | 内容 |
|---|---|
| `path` | シャードのパス |
| `start`、`stop` | シャードの期間 |
| `row_count` | 行数 |
| `checksum` | シャードのsha256 |
| `status` | `pending`、`running`、`complete`、`failed`、`skipped` |
| `schema_version` | スキーマの版 |

通常の読み込み（`record.scan()`）は`complete`のシャードだけを読みます。

## 正本と索引

`dataset.json`・`schema.json`と各シャードの付属JSONが正本です。`catalog.parquet`と`registry/*.parquet`は
そこから作り直せる索引で、`sopran-store rebuild`で再生成できます。

## 同期の対象外

計算機ごとのファイルは同期しません。パターンは`sopran-store excludes`で表示できます。

```text
*.sopran-tmp*
*.sopran-bak*
/registry/
/cache/
work/
```
