# 高解像度DEMのタイル

KAGUYA地形カメラのDTMやSLDEM2015のような高解像度の月面地形は、全球を一つのファイルにせず、緯度・経度の区画（タイル）ごとに分けて配られています。
`moon.dem`に`source=`でタイルの製品を選び、`region=`を渡すと、領域に重なるタイルだけを取得し、各タイルから領域の部分だけを読み、一枚の地図につなげて返します。

```python
import sopran as spn

moon = spn.moon
region = spn.Region(lon=(3.2, 3.6), lat=(-1.4, -1.1), body="moon")

dem = moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region)
dem.sample(lat=-1.25, lon=3.4)
```

## 製品

| `source` | 内容 | 格子 | タイル | 配布元 |
|---|---|---|---|---|
| `kaguya.tc.dtm_map_v2`（`kaguya.tc.dtm_map`） | KAGUYA地形カメラのステレオ画像から作ったDTMをモザイクしたもの（SLN-L-TC-5-DTM-MAP-V2.0） | 4096 pixel/deg（赤道で約7.4 m）、全球 | 3°×3°、1枚約288 MB、7200枚 | [JAXA DARTS](https://darts.isas.jaxa.jp/en/datasets/sln-l-tc-5-dtm-map-v2.0) |
| `lro.lola.sldem2015_512ppd_tiles`（`lro.lola.sldem2015_tiles`） | SLDEM2015（LOLAとKAGUYA地形カメラの合成）の浮動小数点タイル | 512 pixel/deg（約59 m）、南北60度まで | 30°×45°、1枚約1.4 GB、32枚 | [NASA PGDA](https://pgda.gsfc.nasa.gov/products/54)（imbrium.mit.edu） |

返す値は`moon.dem`の他の`source`と同じく、基準半径（ラベルの`A_AXIS_RADIUS`、無ければ1737.4 km）からの標高（m）です。
座標系は`MOON_ME`を記録し、ラベルの`COORDINATE_SYSTEM_NAME`を結果の`metadata["labels"]`に残します。

最初の対象にKAGUYA地形カメラのDTMを選んだのは、10 m級の解像度で全球をそろえて持ち、KAGUYAの観測と同じDARTSから取得できるためです。
SLDEM2015のタイルは、同じ仕組みで格子とタイルの大きさの違う製品を扱えることを示す2つ目の製品です。

## 読み込みの流れ

`plan()`は、領域に重なるタイルのラベル（`role="label"`）と画像（`role="data"`）を、Storeの手元・共有元・配布元のどこにあるかと一緒に返します。配布元へは問い合わせません。

```python
plan = moon.dem.plan(source="kaguya.tc.dtm_map_v2", region=region)
[(item.role, item.status, item.raw_path) for item in plan.files]
```

`load()`は次の順に処理します。

1. 格子から、領域に重なるタイルを選ぶ。経度0度・360度をまたぐ領域も扱い、タイルの端に接するだけの隣のタイルは選ばない。
2. ダウンロード方針（既定`missing`）に従い、無いタイルのラベルと画像を`raw/moon/<provider>/<配布元のパス>`へ取得する。ラベルが配布元に無いタイルは、画像を取りに行かない。
3. PDS3ラベル（`pvl`で読む）から行数・列数・サンプルの型・`SCALING_FACTOR`・`OFFSET`・欠損値（`MISSING_CONSTANT`、TCは`DUMMY`）・範囲を読み、SOPRANが想定するタイルの格子と一致するかを確かめる。一致しなければ`DecodeError`。
4. 画像を`numpy.memmap`で開き、領域にかかる行と列だけを読む。1枚が数百MB〜1.4 GBでも、領域の分しかメモリに載せない。
5. 全球の画素中心の格子の上で各タイルの値を置く。無いタイルの所はNaNのまま残し、理由を`dem.availability`に記録する。

```python
dem = moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region, missing="warn")
dem.missing          # 無かったタイルと理由（not_downloaded、not_in_archive）
dem.metadata["tiles"], dem.metadata["source_files"]
```

| 引数 | 既定 | 内容 |
|---|---|---|
| `region=` | Viewの領域 | 必須。月の`spn.Region`（東経正、惑星中心緯度） |
| `stride=` | `1` | n画素ごとに1画素を取る。全球の格子の上で間引くので、タイルの境目で位置がずれない |
| `max_pixels=` | `100_000_000` | 組み立てる画素数の上限（float64で約0.8 GB）。超えると`stride=`の目安を示して止まる |
| `missing=` | `"warn"` | 一部のタイルが無いとき、`"warn"`は警告、`"error"`は`DatasetNotFoundError`、`"empty"`は何もしない |
| `download=` | セッションの方針 | `never`・`missing`・`always` |
| `store=` | セッションのStore | タイルを置くStore |

KAGUYA地形カメラのDTMは4096 pixel/degなので、3°×3°の領域を全画素で読むと約1.5億画素になり、既定の上限を超えます。
広い範囲を見るときは`stride=`で間引くか、SLDEM2015やLOLAの全球DEMを使ってください。

タイルだけを先に取得するには`download_tiles()`を使います。返り値は画像のパスで、ラベルも一緒に取得します。

```python
paths = moon.dem.download_tiles(source="kaguya.tc.dtm_map_v2", region=region)
```

`moon.dem.download(source=...)`は1ファイルの製品用で、タイルの製品には使えません。

## 画素の位置

| `source` | タイルの最初の画素 | `metadata["pixel_registration"]` |
|---|---|---|
| `kaguya.tc.dtm_map_v2` | 中心がタイルの北端と西端の線の上 | `gridline` |
| `lro.lola.sldem2015_512ppd_tiles` | 端がタイルの北端と西端（中心は半画素内側） | `area` |

TC DTMのラベルは四隅の画素の中心の緯度・経度を書いています（配布元のLISMフォーマット説明書 1.3版）。
`dem.lat`・`dem.lon`はどちらの製品でも画素の中心です。
TC DTMでは領域の南端と東端の線上の画素を含めないので、タイルと同じ範囲の領域は、そのタイル1枚だけで読めます。
TC DTMのデータの無い画素（`DUMMY = -9999`）はNaNです。極に近いタイルでは画素の7割を超えることがあります。

## ファイルの置き場所

| `source` | Storeの場所 | 例 |
|---|---|---|
| `kaguya.tc.dtm_map_v2` | `raw/moon/darts-pds3/sln-l-tc-5-dtm-map-v2.0/lonNNN/data/` | `DTM_MAP_02_N03E000N00E003SC.img`と`.lbl`（北西の角、南東の角の順） |
| `lro.lola.sldem2015_512ppd_tiles` | `raw/moon/mit-imbrium/DATA/SLDEM2015/TILES/FLOAT_IMG/` | `SLDEM2015_512_00N_30N_000_045_FLOAT.IMG`と`.LBL`（南端、北端、西端、東端の順） |

配布元のディレクトリ構成のまま置くので、別の手段で取得したタイルも同じパスに置けば使えます。`path=`は使えません。

## 別のタイル製品を加える

製品を`sopran.bodies.moon.tiled.TiledSurfaceSource`で表し、`TILED_SURFACE_SOURCES`と`SURFACE_SOURCES["dem"]`に加えます。
決めるのは、配布元（`provider`、`base_url`）、全球の格子（`TileGrid`の解像度、タイルの大きさ、緯度の範囲）、タイルの範囲から配布元のパスを作る関数（`tile_files`）です。
画像の形式はラベルから読むので、PDS3の単純円筒図法の画像なら読み込みの処理は共通です。
`sopran-env-check --sources`は、各製品の最初のタイルのラベルへ接続を確かめます。

## 制約

- 実際のタイルで確かめたのは、経度0〜3度・緯度0〜3度のTC DTM（欠損の割合と標高の統計がラベルと一致）と、同じ領域のSLDEM2015です。ほかのタイルのラベルとの照合は、読み込むたびに行います。各製品の最初のラベルは`python -m pytest -m network tests/bodies/moon/test_moon_tiles.py`で確かめられます。
- TC DTMの位置はLOLAの座標に合わせ直されていません。3枚のタイルの6か所でSLDEM2015と比べると、同じ地形が水平に約30〜300 m、向きもタイルごとに違ってずれ、標高はTC DTMが14〜27 m高くなりました。LOLAやLROの観測と重ねるときは、SLDEM2015を使うか、位置を合わせ直してください。
- 対応するのはPDS3の単純円筒図法で、帯が1つ、行の前後に余分なバイトの無い画像です。極域の極ステレオ図法のタイル（KAGUYAの`...PS`）は未対応です。
- KAGUYA地形カメラのオルソ画像（TCO_MAP）など、標高以外のタイル製品はまだ入口がありません。
- 経度方向に360度を超える領域や、一度に全球を読む使い方は想定していません。

## 出典

- KAGUYA地形カメラのDTM：[SELENE DTMマップ（DARTS）](https://darts.isas.jaxa.jp/en/datasets/sln-l-tc-5-dtm-map-v2.0)。ISAS/JAXAの[データポリシー](https://www.isas.jaxa.jp/en/researchers/data-policy/)に従い、「We thank the SELENE(KAGUYA) TC team and the SELENE Data Archive for providing the SELENE(KAGUYA) data.」のような謝辞を求められています。
- SLDEM2015：Barker et al. (2016), Icarus 273, 346–355、[NASA PGDA](https://pgda.gsfc.nasa.gov/products/54)。
