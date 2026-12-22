# データ一覧

SOPRANで扱えるデータ源と、それぞれで実装済みの機能をまとめます。
各ページには、変数の次元・単位・座標系、取得元、校正と品質の扱い、既知の制約を書いています。

## 対応状況

| データ源 | 入口 | 自動取得 | 読み込み | 校正・派生量 | キャッシュ | Pipeline |
|---|---|---|---|---|---|---|
| [KAGUYA PACE](kaguya/pace.md) | `spn.kaguya.esa1`など | ○ DARTS | ○ | エネルギーフラックス、ピッチ角スペクトル | ○ | ○ |
| [KAGUYA LMAG・軌道](kaguya/lmag-orbit.md) | `spn.kaguya.lmag`、`spn.kaguya.orbit` | ○ DARTS | ○ | 軌道幾何、太陽天頂角、磁力線の接続 | ○ | — |
| [KAGUYA LRS](kaguya/lrs.md) | `spn.kaguya.lrs` | ○ DARTS | ○ | 電場強度、パワースペクトル密度 | ○ | — |
| [ARTEMIS](artemis.md) | `spn.artemis` | ○ SPDF | ○ | — | 元ファイルのみ | — |
| [THEMIS](themis.md) | `spn.themis` | ○ SPDF | ○ | — | 元ファイルのみ | — |
| [MMS](mms.md) | `spn.mms` | SPDF | ○ | FGM磁場、FPIイオン・電子モーメント（4機） | 元ファイルのみ | — |
| [Lunar Prospector](lunar-prospector.md) | `spn.lunar_prospector` | ○ PDS PPI | ○ | — | 元ファイルのみ | — |
| [Blue Ghost 1 LMS](blue-ghost.md) | `spn.blue_ghost.lms` | ○ PDS PPI | ○ | 配布元の校正済み磁場・電場 | 元ファイルのみ | — |
| [Chandrayaan-1 SARA・M³](chandrayaan1.md) | `spn.chandrayaan1` | ESA PSA・NASA PDS | ○ | EDR計数、反射率 | 元ファイルのみ | — |
| [Wind](wind.md) | `spn.wind` | SPDF | ○ | SWE太陽風、MFI磁場、3DPイオン・電子モーメント、衛星電位 | 元ファイルのみ | — |
| [Parker Solar Probe](psp.md) | `spn.psp` | SPDF | ○ | FIELDS磁場、SWEAP（SPC・SPAN-i）イオン | 元ファイルのみ | — |
| [Solar Orbiter](solar-orbiter.md) | `spn.solar_orbiter` | SPDF | ○ | MAG磁場（RTN）、SWA-PASの陽子モーメント | 元ファイルのみ | — |
| [MAVEN](maven.md) | `spn.maven` | SPDF | ○ | MAG磁場、SWIAイオン、SWEA電子 | 元ファイルのみ | — |
| [ACE](ace.md) | `spn.ace` | SPDF | ○ | MAG磁場、SWEPAM太陽風 | 元ファイルのみ | — |
| [DSCOVR](dscovr.md) | `spn.dscovr` | SPDF | ○ | MAG磁場、Faraday Cup太陽風、月の位置 | 元ファイルのみ | — |
| [Geotail](geotail.md) | `spn.geotail` | SPDF | ○ | MGF磁場、CPIの太陽風・磁気圏プラズマ | 元ファイルのみ | — |
| [Explorer 35](explorer35.md) | `spn.explorer35` | SPDF | ○ | 月周回の磁場（GSE）・太陽風プラズマ・月中心位置（1967〜1972年） | 元ファイルのみ | — |
| [IMP 8](imp8.md) | `spn.imp8` | SPDF | ○ | MAG磁場と位置、MITプラズマの陽子fit値 | 元ファイルのみ | — |
| [LADEE・Apollo・IM-1](lunar-observations.md) | `spn.ladee`、`spn.apollo`、`spn.im1` | NASA PDS | ○ | 校正済み表、電波スペクトル | 元ファイルのみ | — |
| [Chandrayaan-3 RAMBHA-LP](lunar-observations.md) | `spn.chandrayaan3.rambha_lp` | PRADANから手動取得 | PDS4表 | 配布値 | — | — |
| [OMNI](omni.md) | `spn.omni` | ○ SPDF | ○ | 観測時刻への対応付け | 元ファイルのみ | — |
| [月面マップ](moon/index.md) | `spn.moon` | DEM・Diviner | ○ | 太陽天頂角、日照、影 | — | — |
| [高解像度DEMのタイル](moon/tiles.md) | `spn.moon.dem`（`source=`でタイル製品） | ○ DARTS・imbrium | ○ | 領域の切り出しと結合 | — | — |
| [磁気異常カタログ](moon/magnetic-anomalies.md) | `spn.moon.magnetic_anomalies()` | 不要（同梱） | ○ | — | — | — |

「自動取得」は、`download="missing"`（既定）のときに足りない元ファイルを取得してStoreの`raw/`へ置くことを指します。
「キャッシュ」は、計算結果を`cache="use"`でStoreに残せることを指します（[Storeにデータを保存する](../guide/store.md)）。

研究用の試作（電子反射法、波動候補の抽出）は通常の入口から分けて、[試作API](../experimental/index.md)にまとめています。

## 共通の引数

時系列のエンドポイントは、次の引数を共通に受け取ります。

| 引数 | 値 | 意味 |
|---|---|---|
| `time` | `TimeRange` | 期間。`View`や`Case`から呼ぶときは省略できる |
| `download` | `"missing"`、`"never"`、`"always"` | 元ファイルの取得方針（[設定](../guide/configuration.md#ダウンロード方針)） |
| `missing` | `"empty"`、`"warn"`、`"error"` | 元ファイルが無いときに、空の結果を返す・警告して返す・例外にする |
| `cache` | `"use"`、`"refresh"`、`"never"` | 計算結果の再利用（派生量のみ） |

`missing`はKAGUYAのエンドポイントが受け取り、既定は`"empty"`です。元ファイルが欠けても例外にならないため、
長期間を処理するときは欠測を見落とさないよう`missing="warn"`か`"error"`を明示してください。

## 欠測とゼロ

SOPRANは、未取得・未観測・欠損値（fill value）・観測されたゼロを区別して返します。
欠損値は各データの仕様（PACEの`65535`、LRSのCDFのpad値、OMNIの変数別fill値など）に従ってNaNに変え、
観測されたゼロ計数はゼロのまま残します。データごとの規則は各ページにあります。
