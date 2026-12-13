# SOPRAN Agent Guide

SOPRANは衛星データの取得・保存・解析・可視化を提供するPythonパッケージです。
APIの階層・型・単位でデータの意味を伝え、標準の入口から可視化まで進める設計にします。
元ファイルとnative観測ビンへの直接アクセスを保ち、重い数値処理は同梱のPyO3/Rust拡張へまとめて渡します。
会話と報告は日本語で書きます。

## 実装と記録の置き場所

| 場所 | 責務 |
|---|---|
| `src/sopran/core/` | Store、config、Project/Case/View、データ型、pipeline、plotting、resampling |
| `src/sopran/missions/` | KAGUYA・ARTEMIS・OMNIなどのreader・機器・product API |
| `src/sopran/bodies/moon/` | DEM・shadow・SVMなどの月面product |
| `src/sopran/frames/`, `src/sopran/maps/` | 座標・時刻変換、共通raster型 |
| `src/sopran/experimental/` | 明示importで使うER・波動候補・mission用adapterの試作 |
| `crates/sopran-native/` | `sopran._native` として呼ぶRust拡張 |
| `tests/` | 合成データ・fixture中心の回帰テスト。`core/`、`missions/<mission>/`、`experimental/<分野>/`など、テスト対象ごとに配置 |
| `scripts/hpc/` | スパコン用の環境構築・ジョブ雛形（京大Slurmは `scripts/hpc/kyoto/`） |
| `docs/ja/`, `docs/en/` | 公開ドキュメント。構成と書き方は `docs/ja/development/documentation.md`、ナビゲーションは `mkdocs.yml` |
| `working/`, `_handoff/` | Git管理外の個別研究・試行錯誤・生成物・進捗・ログ |

個別研究のテーマ設定・文献調査・run単位の評価は `working/` に置き、公開docsのナビゲーションへ追加しません。
全体ルールはこのファイル、再利用可能な仕様は `docs/`、一時的な進捗は `_handoff/` や解析出力のログに記録します。

## APIと実装の境界

- 日常の入口は `spn.kaguya` / `spn.artemis` / `spn.moon` / `spn.omni`。時刻・領域は `spn.view(...)`、永続的な研究条件は `Project` / `Case`、独立したStore/source設定は明示的なmissionオブジェクトで扱う。
- mission・天体は各パッケージで `sopran.core.sources.register_source` に登録し、`View` が渡す時刻・文脈を既定値として持つ実体（`Kaguya.from_view` など）を返す。`core` から missions/bodies を実行時importしない。
- プロセスの既定値は `spn.config.use(...)`、一時変更は `spn.config.using(...)`。設定は既存config/Project/View経由で解決し、Store生成でグローバル設定を変えたり、機器ごとに別のグローバル状態を作ったりしない。
- 公開APIには返り値型・単位・座標系・時刻・ビン情報を付ける。外部ライブラリとの型境界を明確にし、`Any` の連鎖を避ける。
- 加工データは既存product/cacheで取得・計算・保存・再読込する。入力と設定を区別できるキー、または明示保存を使い、異なる設定の結果を同じStore項目として再利用しない。
- ファイル探索はStore/layout/provider経由とし、ローカル絶対パスをパッケージへ埋め込まない。欠損・ゼロ・未取得・校正・品質フラグを区別する。
- Storeはrsyncで運べる形を保つ。manifest・catalogにはroot相対パスだけを書き、cacheのvariant IDは設定と入力の内容から作る（絶対パスや環境の一覧を混ぜない）。sopranが自動で作るcacheには`managed=True`を付け、shardの付属JSON（`*.sopran.json`）を正本とする。
- 任意依存は利用する経路で読み込み、`import sopran` に全ミッションの依存を要求しない。依存・build・extrasは `pyproject.toml` を正とする。
- 通常APIからexperimentalへ依存せず、試作を機器やルートへ再公開しない。試作にも型・単位・テストを付け、Storeキーを通常productと分ける。未確定点と正式化の条件は `src/sopran/experimental/README.md` で管理し、リリース前に棚卸しする。未公開APIの互換aliasやshimは作らない。
- 可視化は既存plot APIを使い、軸とカラーに物理量・単位を示す。科学画像は実データから作り、NaNとゼロ、候補解と採択解を区別する。

## データと実行中ジョブの保護

- 実データ・キャッシュ・secret・大量の図やfit結果はGitに入れない。外部データセットや旧実装 `F:\idl\lunarsat` は明示依頼なしに削除・移動・書換えしない。
- 旧IDL/SPEDASは読み取り参照とし、移植時は出典・単位・補正条件を記録する。
- 長時間処理の再開・停止・並列数変更はコマンド・PID・ログ・出力先を確認して行う。Pythonプロセスの一括停止や別ジョブの再起動は行わない。
- 実行中ジョブの入力・コード・nativeバイナリを差し替える前に影響を確認する。設定・コードhashが変わる結果は別の出力先に置き、実行を固定した記録（`er_batch` の `run.json`、`working/` の旧runnerのbinding）を編集して再開条件を回避しない。
- 全期間計算・大量ダウンロードは要求された範囲・並列数で、まず少数ケースを検証する。一時的なPID・完了率・run固有の既定値はこのガイドやskillへ固定しない。

## 変更と検証

- commit・merge・push・リリースは依頼された場合だけ行う。既存の未コミット変更は保全する。
- API・解析仕様を変えたら、テストと `docs/ja/`・`docs/en/` の両方（同じパスの対訳）を更新する。
- 対象環境のPythonを使う。Windowsの既存venvは `.venv/Scripts/python.exe`。依存は必要なextrasだけ導入し、共有環境・実行中ジョブへの影響を先に確認する。

リポジトリルートから、有効化した対象venvの `python` で実行します。

| 対象 | コマンド |
|---|---|
| 関連テスト / 全体テスト | `python -m pytest -q tests/missions/omni/test_omni.py` / `python -m pytest -q` |
| 構文・lint・型 | `python -m compileall -q src` / `python -m ruff check src tests` / `python -m mypy src` |
| Rust変更 | `cargo test -p sopran-native` / `cargo fmt --all --check` |
| schema変更 | `python -m sopran.schema_docs --check docs/ja/reference/schemas.md` / `python -m sopran.schema_docs --language en --check docs/en/reference/schemas.md` |
| docs変更 | `python -m mkdocs build` |
| 外部配布元への接続 | `python -m pytest -m network` / `sopran-env-check --sources`（通常のテストは通信しない。通信するテストには`@pytest.mark.network`） |

環境の作り方、テストの方針、CIの内容は `docs/ja/development/setup.md` にあります（上の表の元もそこ）。

## 作業に応じて読むskill

- ER解析・長時間バッチ: [.agents/skills/sopran-er-batch/SKILL.md](.agents/skills/sopran-er-batch/SKILL.md)
- Rust backend・性能検証: [.agents/skills/sopran-native/SKILL.md](.agents/skills/sopran-native/SKILL.md)
