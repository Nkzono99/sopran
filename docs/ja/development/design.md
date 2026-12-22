# 設計方針

SOPRANの公開APIと内部実装を決めるときの基準です。新しい機能やデータ源を加えるときは、この方針に沿っているかを確かめてください。
ここにある規則は現在の実装が守っているもので、決まっている予定と未実装の構想は最後の2節に分けています。

## 目指す使い心地

1. **データに詳しくなくても、使ううちに構造と意味が分かる。** `spn.kaguya.esa1.energy_flux`はミッション・機器・物理量の順に並び、
   型・補完・`info()`・単位・座標系・時間とエネルギーと視線のビンも同じ構造にそろえます。
   ファイル形式や配布サーバー、Rust実装の都合を物理量の名前に持ち込みません。
2. **標準の入口から図まで一続きに進める。** `plot(time)`のような短い入口で、取得・校正・保存・再読み込みを経て、
   軸とカラーバーに物理量と単位のある図にたどり着けるようにします。自動化しても、適用した補正・入力ファイル・設定・処理履歴は後から確かめられるようにし、
   欠測やモデルの不適合を別の値に置き換えません。
3. **元ファイルと元の観測ビンへ戻れる。** 加工した結果だけに閉じ込めず、出典ファイル（`files`）と、
   校正・再ビン化・時間積分の前の記録（PACEの`pace`など）を読み込み結果に残します。

## APIの契約

- **属性を取り出すのは探索だけ。** ミッション・機器・変数・月面マップの属性は軽いオブジェクトを返し、
  ダウンロード・デコード・スキャン・計算を起こしません。
- **処理が始まる点を限る。** `load()`はデータを読み、`compute()`は入力から派生量を作り、`plot()`は図を作ります。
  Pipelineでは`run()`・`collect()`・`scan()`・`stream()`です。エンドポイントの`plot(time)`は読み込みを伴う便利な入口で、
  条件を記録して残す成果物には`quicklook()`を使います。
- **どの階層でも同じ探索の手段を持つ。** `info()`（短い説明）、`guide()`（詳しい説明）、`schema()`（機械可読な定義）、
  `plan()`（実行前の計画）、`example()`（試せる例）です。データ源は`endpoints()`で全エンドポイントを属性のパスつきで返し、
  `plan()`はどのデータ源でも`LoadPlan`（読むファイルと、それが手元・共有元・配布元のどこにあるか）を返します。
  `plan()`はローカルのファイルだけを確かめ、配布元へ問い合わせません。この契約は`sopran.core.contract`のProtocolで表し、
  登録した全データ源を`tests/core/test_source_contract.py`が走査して確かめます。
- **意味の分かる名前を正式名にする。** `energy_flux`、`magnetic_field`のような名前をドキュメント・図のラベル・スキーマの主表記にし、
  `eflux`、`b`などの短い名前は別名として`info()`に示します。仕様に無い別名は増やしません。
- **型・単位・座標系・時刻・ビンを付けて返す。** 外部ライブラリとの型の境界を明確にし、`Any`を連鎖させません。
- **設定は一か所で解決する。** プロセスの既定は`spn.config.use()`、一時的な変更は`spn.config.using()`で、
  それ以外は既存の設定・Project・Viewを通して解決します。Storeのルートは`resolve_store_roots()`、ダウンロード方針は
  `resolve_download_mode()`だけが決め、どの入口から使っても同じ結果になります。Storeを作っただけでグローバルな設定を変えたり、
  機器ごとに別のグローバルな状態を作ったりしません。
- **データ源は登録で増やす。** ミッションと天体はそれぞれのパッケージで`register_source()`により登録し、
  `core`はミッションをimportしません（[データ源を追加する](extending.md)）。

## スキーマをコードに持つ

変数の名前・次元・単位・データ型・座標系・別名は`InstrumentSchema`・`VariableSchema`としてコードに書きます。
`info()`、検証（`validate_schema`）、Storeの`schema.json`、図の軸ラベルと既定の対数表示（`log_scale`・`log_dims`）、
[スキーマ](../reference/schemas.md)のページはすべてここから作り、手書きの表や変数名ごとの特別扱いとのずれを防ぎます。

## 保存と再現性

- 加工したデータは既存のプロダクトとキャッシュの仕組みで保存・再読み込みします。キャッシュのキーは設定と入力の内容から作り、
  設定の違う結果を同じ項目として再利用しません。
- ファイルの探索はStore・レイアウト・取得元を経由し、計算機固有の絶対パスをパッケージに埋め込みません。
- Storeは`rsync`で運べる形に保ちます。マニフェストとカタログにはルートからの相対パスだけを書き、シャードの付属JSONを正本にします
  （[Storeを別マシンへ運ぶ](../guide/store-sync.md)）。
- 欠測・ゼロ・未取得・校正の状態・品質フラグを区別して返します。測った値の欠損はNaNとして配列に残し、
  データそのものが無い取得単位（日・月・ファイル）は、理由（未取得、配布元に無い、観測期間外、記録が無い、手動での入手が必要）を
  読み込み結果の`availability`に残します。
- 元ファイルは`raw/<mission>/<provider>/<provider_path>`に置き、`provider_path`は配布元でのパスと一致させます。
  取得は`ArchiveFiles`に集め、一時ファイルへの書き込み・置き換え・付属JSONへの記録を一か所で行います。
  配置を変えたときは、ミッションが移行規則を登録し、`sopran-store migrate-raw`で既存のStoreを移します。
- 保存したデータセットのスキーマは、公開API以上に慎重に変えます。互換性を壊す変更ではスキーマの版を上げます。

## 依存関係

`import sopran`に必要なのは`numpy`と`pandas`だけです。ミッション・地図・可視化の依存は用途別のextraに分け、
その経路に入ったときに遅延importします。各extraにはSOPRANが実際にimportするパッケージだけを入れ、
この一致を`tests/packaging/test_project_metadata.py`で確かめます。依存とビルドの設定は`pyproject.toml`が正本です。

## 既存のライブラリを使う

時刻系の変換、天体暦と姿勢、標準的な座標変換、CDF・PDSなどの汎用の読み込み、単位の換算は自作しません。

| 領域 | 使うライブラリ |
|---|---|
| 天体・探査機の幾何、座標変換 | `spiceypy` |
| 地球周辺の座標系（GSE・GSM・SM） | `spacepy`（予定） |
| CDF | `cdflib` |
| 地図・DEM | `rasterio` |
| 表・Parquet | `polars`、`pyarrow` |
| 多次元配列 | `xarray` |
| 図 | `matplotlib`、`panel` |

自作してよいのは、ミッション固有のバイナリのデコード、配布元のメタデータの不具合の補正、既存ライブラリに無い機器の校正、
性能のためのRustへの移植です。その場合も、外部ライブラリか公式仕様と比べるテストを置きます。
SPEDASの挙動に合わせる場合は、出典・単位・補正条件を記録します（[ライセンスと移植](license.md)）。

## Rust拡張の境界

重い決定的な処理（PACEのデコード、ピッチ角の集計、ERの当てはめ、磁力線の追跡）は、同梱のRust拡張`sopran._native`に任せます。

- 記録やビンごとにPythonとRustを往復せず、ファイル群・配列・問題・バッチの単位でまとめて渡します。
- 結果は通常のPythonの型で返し、日常のAPIで利用者にFFIを意識させません。
- 再現性と不具合の調査のため、使ったバックエンドの名前と設定を記録します。
- Rust化の前にPythonの参照実装か公式仕様と小さなgolden出力で一致を確かめ、黙ってPython版へ切り替わらないようにします。

## 試作の隔離

未確定のモデルや解析手順は`sopran.experimental`に置き、通常APIから依存しません。試作にも型・単位・テストを付け、
Storeのキーを通常のプロダクトと分けます。未公開APIの互換の別名や移行用のshimは作りません。
個別の研究の計算・比較の図・考察は`working/`に置き、公開ドキュメントには入れません（[試作API](../experimental/index.md)）。

## パッケージの構成

| 場所 | 役割 |
|---|---|
| `src/sopran/core/` | Store、設定、Project・Case・View、データ型、Pipeline、作図、時刻合わせ |
| `src/sopran/missions/` | KAGUYA・ARTEMIS・THEMIS・MMS・Lunar Prospector・OMNI・ACE・Wind・Parker Solar Probe・Solar Orbiter・MAVEN・DSCOVR・Geotail・Explorer 35・IMP 8・Chandrayaan-1・Chandrayaan-3・Blue Ghost 1・Apollo・LADEE・IM-1の読み込み、機器、プロダクトのAPI |
| `src/sopran/bodies/moon/` | DEM・影・SVMなどの月面のプロダクト |
| `src/sopran/frames/`、`src/sopran/maps/` | 座標・時刻の変換、地図の共通の型 |
| `src/sopran/experimental/` | 明示的にimportする試作 |
| `crates/sopran-native/` | Rust拡張`sopran._native` |
| `tests/` | 合成データとfixtureを中心にした回帰テスト |
| `scripts/hpc/` | スーパーコンピューター用の環境構築とジョブの雛形 |
| `docs/` | 公開ドキュメント（[ドキュメントの書き方](documentation.md)） |

## 例外とエラーメッセージ

例外はすべて`SopranError`の下にあり、標準の例外も継承しています。

| 例外 | 継承 | 場面 |
|---|---|---|
| `ConfigError` | `ValueError` | 設定の値が不正 |
| `DatasetNotFoundError` | `LookupError` | データセットや元ファイルが見つからない |
| `DownloadError` | `OSError` | 取得に失敗した |
| `DecodeError` | `ValueError` | ファイルを解読できない |
| `SchemaError` | `ValueError` | 次元・データ型・単位・座標系がスキーマと合わない |
| `FrameTransformError` | `ValueError` | 座標変換の条件が足りない、または未対応 |
| `PipelineError` | `RuntimeError` | Pipelineの実行部が無い、または対応しない操作 |
| `BackendError` | `RuntimeError` | バックエンドを使えない |

エラーメッセージには、失敗したエンドポイントやデータセットID、使える候補、次に試す呼び出し（`info()`や`plan()`）、
取得・デコード・スキーマ・座標変換のどの段階で失敗したかを、分かる範囲で含めます。

## 今後の予定

### マルチ衛星観測と月面データを照合する

時刻と位置による照合は`spn.match`と`spn.Positions`で実装済みです（[複数の観測を照合する](../guide/matching.md)）。
行ごとに照合元の時刻・時間差・共通の座標系での位置と距離・照合できなかった理由を残し、
Blue Ghost 1 LMSとARTEMISの合成データで、時間差と探査機から着陸地点までの距離を確かめています。
次の項目は、実データでの検証と、照合に加える月面の条件です。

一つの`View`で期間・領域・Storeを共有し、複数の周回機・着陸機・月面マップを読み込めるようにします。
再利用する期間と領域は`Case`に保存し、観測を組み合わせる条件は解析結果の来歴に記録します。 [期間・領域・解析条件](../guide/views-cases.md)

1. **元の観測を保つ。** 観測時刻と元の観測ビンに加え、配布元が提供する積分区間・位置・姿勢・品質フラグを保持します。
   時刻系、座標系、単位も記録します。
   PDS3・PDS4のファイル取得とStoreへの来歴記録を共通化し、機器固有の校正と品質の解釈は各readerが担います。
2. **時間と空間をそれぞれ照合する。** 時系列を比較するときは基準時刻、時間差の許容範囲、積分区間の扱いを指定します。
   観測の代表時刻で照合する場合は、既存の再サンプリングを使います。各観測時刻の位置を共通の月中心座標系へ変換し、距離を評価します。
   保存結果には照合元の時刻、時間差、使った位置・座標系、欠測や照合できなかった理由を残します。
3. **月面の条件を観測に添える。** 着陸地点や観測の月面上の位置を月固定座標で表し、`spn.moon`の地図を経緯度で参照します。
   月面上の位置には、観測フットプリントや衛星直下点など、使った位置の定義を記録します。
   Diviner GCPのように複数の観測をまとめた製品は、経緯度と地方時で参照する背景データとして扱います。
   観測時刻をそろえた温度比較には、時刻と測定位置を持つDiviner RDRを使います。

初期の検証では、KAGUYA PACEとChandrayaan-1 SARAの同時期の観測を小区間で照合します。
着陸機との照合は、Blue Ghost 1 LMSとARTEMISのデータが揃う区間を選び、時間差と探査機から着陸地点までの距離を確かめます。
着陸地点をDiviner GCPで参照する例では、経緯度と地方時で月面温度を引けることを確かめます。

### 対応製品と次の拡張

| 項目 | 内容 | 主な作業 |
|---|---|---|
| LRO Diviner | GCPの地方時別輝度温度とRDRの検出器別観測 | フットプリント・観測時刻で同時観測と照合する。 [Divinerの月面地図と観測](../data/moon/diviner.md) |
| Blue Ghost 1 LMS | 月面で測った校正済みの磁場と水平電場の1 Hz製品を実装済み | 高時間分解能の製品は、比較に必要な時間分解能とファイル容量を確認して追加する。 [LMSの時系列](../data/blue-ghost.md) |
| Chandrayaan-1 SARA（SWIM・CENA） | ESA PSAのPDS3 EDRを軌道製品ごとに読み込む | フラックスへの校正は配布元の仕様と既存の`irfpy.sara`を参照して検証する。 [SARAのEDR](../data/chandrayaan1.md) |
| Wind SWE・MFI | SPDFの`WI_K0_SWE`と`WI_H0_MFI` | 太陽風の観測時刻、SWEの品質、MFIの平均サンプル数を保持する。 [Wind](../data/wind.md) |
| Parker Solar Probe FIELDS・SWEAP | SPDFの1分値磁場（RTN）、SPCのfit値、SPAN-iの部分モーメントとスペクトル | 太陽中心の位置と配布元の品質を保ち、1 au付近の太陽風と比べる。 [Parker Solar Probe](../data/psp.md) |
| Solar Orbiter MAG・SWA-PAS | SPDFの1分値磁場（RTN）と地上計算の陽子モーメント | 配布元の品質フラグ（大きいほど良い）を保ち、Parker Solar Probeや1 au付近の太陽風と比べる。 [Solar Orbiter](../data/solar-orbiter.md) |
| MMS FGM・FPI | SPDFの4機のsurvey磁場（GSE）とFPI fastのイオン・電子モーメント・スペクトル | 地球中心の位置と配布元の品質を保ち、1日を分けたFPIファイルは時間範囲にかかるものだけ読む。 [MMS](../data/mms.md) |
| MAVEN MAG・SWIA・SWEA | SPDFの磁場（MSO）、イオンモーメント・スペクトル、電子スペクトル | 火星中心の位置と配布元の品質を保ち、太陽風や地球周辺の観測と比べる。 [MAVEN](../data/maven.md) |
| Explorer 35 MAG・プラズマ | SPDFの年ごとのASCII表（81.92秒の磁場と位置、3分の太陽風） | 固定幅の列を配布元のREADMEどおりに読み、月中心の位置をkmで保つ。 [Explorer 35](../data/explorer35.md) |
| IMP 8 MAG・MITプラズマ | SPDFの15.36秒値磁場（GSE・GSM）と位置、MITファラデーカップの陽子fit値 | 配布元の領域フラグを保ち、1973〜2006年の月とほぼ同じ距離の太陽風・磁気圏尾部と比べる。 [IMP 8](../data/imp8.md) |
| Lunar Prospector ER | `ER_HI_TS`の約5秒のフラックスと3次元分布のピッチ角 | 配布時のエネルギー表と粒子進行方向を使う。 [Lunar Prospector](../data/lunar-prospector.md) |
| ARTEMIS | ESAのモード別品質フラグとSSEの月中心位置 | 元の時刻を保ち、比較時に時計をそろえる。 [ARTEMIS](../data/artemis.md) |

### 周回機・着陸機と月面の追加製品

Apolloと近年の着陸機のように観測年代が離れている場合は、地方時・日照・高度などの条件を揃えて比較し、使った条件を結果の来歴に記録します。

| 項目 | 最初に扱う製品 | マルチ衛星・月面解析での扱い |
|---|---|---|
| LADEE LDEX・NMS・UVS | 校正済みの衝突イベント・質量走査・UVSスペクトル | LDEXのUTCと品質、NMSの積分区間と質量電荷比、UVSの波長を保持する。位置と視線はSPICEの照合を加える。 [LADEE](../data/lunar-observations.md) |
| Chandrayaan-3 RAMBHA-LP | PRADANから取得したPDS4表のローカル読み込み | 電圧掃引の読込は実製品で検証し、密度の派生処理は校正仕様を確認して加える。 [RAMBHA-LP](../data/lunar-observations.md) |
| Apollo 12 SWS・Apollo 14 CPLEE | 28秒の太陽風プラズマ量と電子・イオンフラックス | ALSEP座標と元の時刻、分析器ごとのエネルギーを保持する。 [Apollo](../data/lunar-observations.md) |
| IM-1 ROLSES | 校正済みの電圧とパワースペクトル密度 | 観測フェーズを選び、DSP入力ごとの時刻と周波数を保持する。 [ROLSES](../data/lunar-observations.md) |
| Lunar Prospector GRS・NS | 元の校正済みスペクトル・配列と月面マップ | `spn.moon`で元素存在量と中性子計数率を位置から参照する。 [月面マップ](../data/moon/index.md) |
| Chandrayaan-1 M³ | Level 2反射率とLevel 1B画素位置 | 波長を選び、観測ストリップ上の緯度経度で温度・地形・磁場と照合する。 [M³](../data/chandrayaan1.md) |
| GRAIL | GL0420Aの球面調和係数と動径方向の重力加速度 | モデル・規格化・基準半径と評価高度を結果に記録する。 [月面マップ](../data/moon/index.md) |

## 構想

次の項目は構想の段階で、実装を約束していません。

- 対話的な作図（HoloViews・hvPlot・Datashader）と、長期間のクイックルック。
- `spacepy`・`astropy`による座標変換のバックエンド。
- 月面マップの投影変換、半影を含む影、`terrain_ray`の高速化。
- ミッションに依存しない汎用のPipelineの実行部と、Rustの処理段の接続。
- PACEの視線方向とエネルギーの座標情報の保存。
