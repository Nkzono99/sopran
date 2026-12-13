# SOPRAN Agent Guide

SOPRANは衛星データの取得・保存・解析・可視化を提供するPythonパッケージです。
APIの階層・型・単位でデータの意味を伝え、標準の入口から可視化まで進める設計にします。
元ファイルとnative観測ビンへの直接アクセスを保ち、重い数値処理は同梱のPyO3/Rust拡張へまとめて渡します。
会話と報告は日本語で書きます。

## 設計の基準と置き場所

- 公開API、Store・cache、依存、Rust拡張、試作を変えるときは、先に `docs/ja/development/design.md` を読み、その規則に沿わせる（パッケージの構成の表もそこにある）。データ源の追加は `docs/ja/development/extending.md`、ドキュメントの構成と書き方は `docs/ja/development/documentation.md`。
- design.md に無い規則: sopranが自動で作るcacheには `managed=True` を付ける（同期の既定の対象になる）。試作を通常の機器やルート（`spn.*`）へ再公開しない。
- `tests/` はテスト対象ごと（`core/`、`missions/<mission>/`、`experimental/<分野>/`）に置く。
- `working/` と `_handoff/` はGit管理外。個別研究のテーマ設定・文献調査・run単位の評価・生成物は `working/`、一時的な進捗は `_handoff/` や解析出力のログに置き、公開docsのナビゲーションへ追加しない。全体ルールはこのファイル、再利用可能な仕様は `docs/` に書く。

## データと実行中ジョブの保護

- 実データ・キャッシュ・secret・大量の図やfit結果はGitに入れない。外部データセットや旧実装 `F:\idl\lunarsat` は明示依頼なしに削除・移動・書換えしない。
- 旧IDL/SPEDASは読み取り参照とし、移植時は出典・単位・補正条件を記録する。
- 長時間処理の再開・停止・並列数変更はコマンド・PID・ログ・出力先を確認して行う。Pythonプロセスの一括停止や別ジョブの再起動は行わない。
- 実行中ジョブの入力・コード・nativeバイナリを差し替える前に影響を確認する。設定・コードhashが変わる結果は別の出力先に置き、実行を固定した記録（`er_batch` の `run.json`、`working/` の旧runnerのbinding）を編集して再開条件を回避しない。
- 全期間計算・大量ダウンロードは要求された範囲・並列数で、まず少数ケースを検証する。一時的なPID・完了率・run固有の既定値はこのガイドやskillへ固定しない。

## 変更と検証

- commitは作業の区切りで、作業用のbranchに確認なしで行う。merge・push・リリースは依頼された場合だけ行う。既存の未コミット変更は保全する。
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
