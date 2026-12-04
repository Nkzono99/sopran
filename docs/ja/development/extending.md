# データ源を追加する

新しいミッションや天体のデータを`spn.<name>`・`view.<name>`・`spn.load("<name>...")`から使えるようにする手順です。
探索の手段（`info()`・`guide()`・`schema()`・`plan()`・`example()`）までそろった例は`src/sopran/missions/artemis/`（ARTEMIS）、
`core.spdf`と`core.archive.ArchiveFiles`による小さな取得の例は`src/sopran/missions/ace/`（ACE）なので、並べて読むと分かりやすくなります。
自分の解析で使うだけなら、SOPRANに手を入れずに同じ形のモジュールを書いて登録できます（[収録していないデータを使う](../guide/custom-sources.md)）。

## 1. 登録する

データ源はそれぞれのパッケージの`__init__.py`で登録します。`core`はミッションをimportしないため、登録はミッション側で行います。

```python
# src/sopran/missions/<name>/__init__.py
from sopran.core.sources import register_source

register_source("<name>", "sopran.missions.<name>.mission:<Mission>.from_view")
```

第2引数は`"モジュール:属性のパス"`で、最初に使われたときにimportします。
登録されたファクトリーは`View`を受け取り、その期間・ダウンロード方針・Storeに結び付いた実体を返します。

```python
class Mission:
    def __init__(self, *, store: Store | None = None, download: DownloadMode | None = None,
                 view: View | None = None) -> None:
        self.store = store or Store()
        self.download = resolve_download_mode(download)   # 方針の解決は一か所に任せる
        self.view = view

    @classmethod
    def from_view(cls, view: View) -> "Mission":
        return cls(store=view.project.store, download=view.context.download, view=view)
```

`src/sopran/__init__.py`でこのパッケージをimportすると登録が済み、`spn.<name>`・`view.<name>`・`case.<name>`・`spn.load("<name>.…")`がすべて同じ実体を使うようになります。

実行時はこれだけで動きます。補完と型検査のために、次の型付きの入口も足します（中身は`self.source("<name>")`などへ委ねるだけです）。

- `src/sopran/__init__.py`：クラスのimport、`TYPE_CHECKING`内の`<name>: <Mission>`、`__all__`
- `src/sopran/core/view.py`の`View`、`src/sopran/core/project.py`の`Project`と`Case`：`<name>`プロパティ（`TYPE_CHECKING`内でのみimport）

## 2. スキーマを書く

変数ごとに`VariableSchema`を書き、機器ごとに`InstrumentSchema`にまとめます。単位・次元・座標系・時刻の意味はここが正本です。

```python
DENSITY = VariableSchema(
    name="density", dims=("time",), units="cm^-3", description="Proton density.",
    time_scale="UTC", time_reference="interval_start", integration_seconds=60.0,
    quality="data_quality",
)
SCHEMA = InstrumentSchema(mission="<name>", instrument="<instrument>", variables=(DENSITY,))
```

`time_reference`は時刻が積分区間のどこにあるか（`instant`、`interval_start`、`interval_center`、`interval_end`）、
`integration_seconds`は名目の積分時間です。記録ごとに積分時間が変わる製品は、秒単位の`integration_time`座標を付けます。
`spn.match(..., method="containing")`はこれらから区間を決めます。`quality`は配布元の品質フラグを持つ座標の名前です。

何桁にもまたがる量（フラックスやパワースペクトル密度など）には`log_scale=True`、対数軸で描く座標には`log_dims=("energy",)`を付けます。
配列とエンドポイントの作図は、この指定から既定の対数表示を決めます。

スキーマをリファレンスに載せるには、`sopran.schema_docs.builtin_schemas()`に加えてから
`python -m sopran.schema_docs`でページを作り直します。

## 3. エンドポイントを作る

エンドポイントは、属性として取り出しただけではファイルを読まないようにします。探索の契約は`sopran.core.contract`のProtocol
（`DataSource`、`Instrument`、`DataEndpoint`）で、少なくとも次を用意します。

| 階層 | メソッド | 返り値 |
|---|---|---|
| データ源 | `endpoints()` | 属性のパス（`"mag.magnetic_field"`）からエンドポイントへの辞書 |
| すべての階層 | `info()`、`guide(language=)`、`example()` | `InfoPage`、公開ドキュメントへのリンクを含む`GuidePage`（日本語と英語）、試せるコードの`GuidePage` |
| 機器とエンドポイント | `schema()` | `InstrumentSchema`または`VariableSchema` |
| エンドポイント | `plan(time=None, ...)` | `LoadPlan`。配布元へ問い合わせず、手元のファイルだけを確かめる |
| エンドポイント | `load(time=None, *, download=None, missing="empty", ...)` | `SopranArray`（ファイルごとの表を返す製品は`SopranTables`）。`time`を省いたら`view.time`を使い、どちらも無ければ例を添えた例外にする |
| エンドポイント | `plot(time=None, **kwargs)`、`line()`、`lines()`、`spectrogram()`など | 図とPlotStack用のパネル |

`plan()`は`View`の期間と領域の下で引数なしでも動くように、期間以外の選択には既定値を持たせます。
`tests/core/test_source_contract.py`が、登録した全データ源について通信を禁じた状態でこの契約を確かめます。

### 元ファイルを取得する

取得は`sopran.core.archive.ArchiveFiles`に任せます。ベースURLは、配布元でのパスがそのまま
`raw/<mission>/<provider>/<provider_path>`の`provider_path`になり、ベースURLとつなぐと取得元のURLになるように選びます。

```python
files = ArchiveFiles(store, "<name>", "<provider>", "https://example.org/archive/")
plan_entry = files.planned("data/2008/x_20080101.cdf", time=spn.day("2008-01-01"))  # plan() 用
result = files.resolve("data/2008/x_20080101.cdf", download=policy)                 # load() 用
result.path or result.missing_unit(spn.day("2008-01-01"))
```

`resolve()`は一時ファイルに書いてから置き換え、付属JSONにURLとチェックサムを記録します。失敗しても以前のファイルを残します。
`check=`で中身を確かめてから置き換え、`sha256=`で登録済みの内容と照合できます。版の付いた日別ファイルは
`resolve_versioned()`か`sopran.core.spdf`の関数で、手元の最新版、無ければ配布元の一覧の最新版を選びます。

### 欠測の理由を残す

`load()`は取得の単位（日・月・ファイル）ごとに`MissingUnit`を集め、`Availability`として`SopranArray(availability=...)`に付けます。
理由は`not_downloaded`、`not_in_archive`、`outside_coverage`、`no_records`、`manual_acquisition`です。
最後に`availability.report(missing, label=dataset_id)`を呼び、`missing="warn"`・`"error"`の扱いをそろえます。

### 配置を変えたら移行規則を登録する

以前の版が別の場所に置いた元ファイルは、ミッションのモジュールで移行規則を登録し、`sopran-store migrate-raw`で移せるようにします。

```python
from sopran.core.raw_layout import prefix_rule, register_raw_layout_rule

register_raw_layout_rule(
    "<name>",
    prefix_rule("<name>/old", mission="<name>", provider="<provider>", base_url="https://example.org/archive/"),
)
```

付属JSONの`mission`・`provider`・`provider_path`が新しい場所を表しているファイルには規則は要りません。

派生量をキャッシュするときは、設定と入力の内容（ファイルのチェックサムなど）から`variant_id`を作り、絶対パスを混ぜずに`managed=True`で登録します。

## 4. Pipelineに対応する（必要な場合）

`PipelineBackend`を継承し、対応する操作だけを上書きします。エンドポイントの`pipeline(time)`は、このバックエンドを付けた`Pipeline`を返します。

```python
from sopran.core.pipeline import Pipeline, PipelineBackend

class MyBackend(PipelineBackend):
    def scan_pipeline(self, pipeline: Pipeline):
        ...   # polars.LazyFrame を返す。stream(partition="day") はここから自動で分割される

    def run_pipeline(self, pipeline: Pipeline, *, mode, run_id, resume, only_failed, on_error, download):
        ...   # PipelineResult を返す
```

上書きしない操作は`PipelineError`になります。PACEの実装は`src/sopran/missions/kaguya/pipeline.py`にあります。

## 5. 説明とテストを付ける

- `guide()`が返す説明は、パッケージの中の`README.md`（英語）と`README.ja.md`に書き、公開ドキュメントのURLを`GuidePage(url=...)`に渡します。
- 公開ドキュメントには[データ](../data/index.md)の下にページを作り、[ドキュメントの書き方](documentation.md)のひな形に沿って書きます。
- 任意の依存は使う経路で遅延importし、extraに加えます。`tests/packaging/test_project_metadata.py`がextraと実際のimportの一致を確かめます。
- 合成データかfixtureで、単位・欠測とゼロの区別・欠測の理由・期間の半開区間・キャッシュのキー・以前の配置からの移行をテストします。
