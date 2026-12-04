# 収録していないデータを使う

SOPRANが収録していないミッションのデータも、自分のスクリプトからStoreに置き、SOPRANの配列・保存・照合・作図で扱えます。
このページは、その2つの段階（Storeだけを使う、データ源として登録する）を、手で入手した日別CSVの磁場を例に示します。
後でSOPRANに収録するときは、同じモジュールを`src/sopran/missions/`へ移せば済む形にしてあります（[データ源を追加する](../development/extending.md)）。

## 段階1: Storeに置いて読む

元ファイルは収録済みのミッションと同じく`raw/<mission>/<provider>/<provider_path>`に置きます。`provider_path`は配布元でのパスです。
`spn.ArchiveFiles`がこの場所を決め、HTTPSで取れる配布元ならベースURLを、取れない配布元なら空文字列を渡します。

```python
files = spn.ArchiveFiles(store, "my_mission", "team", "")      # 手で入手する配布元
files = spn.ArchiveFiles(store, "my_mission", "nasa-spdf", "https://spdf.gsfc.nasa.gov/pub/data/my_mission/")
```

手で入手したファイルは`import_file()`でStoreへ写します。一時ファイルに書いてから置き換え、付属JSONにチェックサムを記録します。
元のファイルは変更せず、その場所も記録しません。同じ場所に別の内容のファイルがあれば、`overwrite=True`を付けない限り`FileExistsError`になります。

```python
files.import_file("~/Downloads/mag_20200101.csv", "mag/2020/mag_20200101.csv")
```

ベースURLが空の配布元では、Storeに無いファイルを`plan()`は`manual`、`resolve()`は理由`manual_acquisition`で返します。
ベースURLがあれば、`resolve()`がダウンロード方針に従って取得します。

| 呼び出し | 返り値 |
|---|---|
| `files.planned(provider_path, time=...)` | `PlannedFile`（`local`・`shared`・`remote`・`manual`） |
| `files.resolve(provider_path, download=...)` | `FileResult`。`path`が`None`なら`missing_unit(time)`が欠測の理由を返す |
| `files.import_file(source, provider_path)` | Storeの中の`Path` |
| `store.import_raw_file(source, mission=, provider=, provider_path=)` | `RawFileRecord`（`ArchiveFiles`を使わない場合） |

読み込みは自分のreaderで`xarray.DataArray`を作り、`spn.SopranArray`に包みます。スキーマ（`spn.VariableSchema`）に単位・座標系・時刻の意味を書くと、
[配列の操作](arrays.md)・[作図](plotting.md)・[照合](matching.md)・[保存](store.md)が収録済みのデータと同じように動きます。
`files=`に読んだ元ファイルを渡すと、保存したデータセットの来歴にStoreからの相対パスで残り、`store.verify_dataset()`で入力まで確かめられます。

```python
array = spn.SopranArray("magnetic_field", time, FIELD, (path,), xr=data)
array.write_parquet(store, mission="my_mission", instrument="mag")   # normalized/my_mission/mag/magnetic_field
```

ここまでで、データ源の登録は要りません。

## 段階2: データ源として登録する

繰り返し使うなら、ミッション・機器・エンドポイントのクラスを書いて`spn.register_source()`で登録します。
登録すると`spn.my_mission`・`view.my_mission`・`case.my_mission`・`spn.load("my_mission.mag.magnetic_field", time)`が、
収録済みのミッションと同じく期間・Store・ダウンロード方針を`View`から受け取ります。

次のモジュールは、日別CSVを読むエンドポイントを1つ持つデータ源の全体です。

```python
# my_mission.py
from __future__ import annotations

import pandas as pd
import xarray as xr

import sopran as spn
from sopran.core.config import resolve_download_mode

FIELD = spn.VariableSchema(
    "magnetic_field",
    ("time", "component"),
    "nT",
    frame="MSO",
    description="Magnetometer 1-minute averages.",
    time_scale="UTC",
    time_reference="interval_center",
    integration_seconds=60.0,
)
MAG = spn.InstrumentSchema("my_mission", "mag", (FIELD,))


def daily_file(label: str) -> str:
    """Path of one day's file at the provider: mag/2020/mag_20200101.csv."""
    return f"mag/{label[:4]}/mag_{label.replace('-', '')}.csv"


class MagneticField(spn.Documented):
    title = "My mission MAG magnetic field"
    description = "1-minute magnetic field vectors (nT, MSO) from daily CSV files."
    example_code = 'b = spn.my_mission.mag.magnetic_field.load(spn.day("2020-01-01"))'

    def __init__(self, mission: MyMission) -> None:
        self.mission = mission

    def schema(self) -> spn.VariableSchema:
        return FIELD

    def plan(self, time: spn.TimeRange | None = None) -> spn.LoadPlan:
        time = time or self.mission.time
        if time is None:
            return spn.LoadPlan("my_mission.mag.magnetic_field", notes=("Give a time range.",))
        files = tuple(
            self.mission.files.planned(daily_file(label), time=spn.day(label))
            for label in time.days()
        )
        return spn.LoadPlan("my_mission.mag.magnetic_field", time, files)

    def load(
        self, time: spn.TimeRange | None = None, *, missing: str = "empty"
    ) -> spn.SopranArray:
        time = time or self.mission.time
        if time is None:
            raise ValueError("Give a time range, e.g. load(spn.day('2020-01-01'))")
        frames, paths, units = [], [], []
        for label in time.days():
            result = self.mission.files.resolve(daily_file(label), download=self.mission.download)
            if result.path is None:
                units.append(result.missing_unit(spn.day(label)))
                continue
            frames.append(pd.read_csv(result.path, parse_dates=["time"]))
            paths.append(result.path)
        table = pd.concat(frames) if frames else pd.DataFrame(columns=["time", "bx", "by", "bz"])
        start, stop = (pd.Timestamp(edge).tz_convert(None) for edge in (time.start, time.stop))
        table = table[(table.time >= start) & (table.time < stop)]  # half-open [start, stop)
        data = xr.DataArray(
            table[["bx", "by", "bz"]].to_numpy(dtype=float),
            dims=FIELD.dims,
            coords={"time": table.time.to_numpy(dtype="datetime64[ns]"), "component": ["x", "y", "z"]},
            attrs={"units": FIELD.units, "frame": FIELD.frame},
        )
        availability = spn.Availability(time, tuple(units))
        availability.report(missing, label="my_mission.mag.magnetic_field")
        return spn.SopranArray(
            FIELD.name, time, FIELD, tuple(paths), xr=data, availability=availability
        )


class Mag(spn.Documented):
    title = "My mission MAG"
    description = "Fluxgate magnetometer."
    example_code = "spn.my_mission.mag.magnetic_field.info()"

    def __init__(self, mission: MyMission) -> None:
        self.magnetic_field = MagneticField(mission)

    def schema(self) -> spn.InstrumentSchema:
        return MAG


class MyMission(spn.Documented):
    title = "My mission"
    description = "Data from a mission that SOPRAN does not ship."
    example_code = "spn.my_mission.endpoints()"

    def __init__(
        self,
        *,
        store: spn.Store | None = None,
        download: str | None = None,
        time: spn.TimeRange | None = None,
    ) -> None:
        self.store = store or spn.Store()
        self.download = resolve_download_mode(download)
        self.time = time
        # An empty base URL: files come by hand and are placed with import_file().
        self.files = spn.ArchiveFiles(self.store, "my_mission", "team", "")
        self.mag = Mag(self)

    @classmethod
    def from_view(cls, view: spn.View) -> MyMission:
        return cls(store=view.project.store, download=view.context.download, time=view.time)

    def endpoints(self) -> dict[str, MagneticField]:
        return {"mag.magnetic_field": self.mag.magnetic_field}


spn.register_source("my_mission", MyMission.from_view)
```

使う側では、このモジュールをimportすると登録が済みます。

```python
import sopran as spn
import my_mission

spn.config.use(store="/path/to/sopran_data")
spn.my_mission.files.import_file("mag_20200101.csv", my_mission.daily_file("2020-01-01"))

field = spn.view(time=spn.day("2020-01-01")).my_mission.mag.magnetic_field.load()
field.plot()
```

### 守ること

| 項目 | 内容 |
|---|---|
| 探索の手段 | 各階層に`info()`・`guide()`・`example()`、機器とエンドポイントに`schema()`、エンドポイントに`plan()`と`load()`、データ源に`endpoints()`。`spn.Documented`を継承すると、`title`・`description`・`example_code`（と任意の`docs_url`）から最初の3つを作る |
| `plan()` | 引数なしでも`LoadPlan`を返し、配布元へ問い合わせない |
| `load()` | `time`を省いたら`View`の期間を使う。データの無い日を`spn.Availability`に理由つきで残し、測定の欠損はNaNにする |
| 契約の確認 | `sopran.core.contract.contract_problems("my_mission", source)`が空のリストを返す |

`register_source()`には`MyMission.from_view`のような関数か、`"my_mission:MyMission.from_view"`のような文字列を渡します。
文字列は最初に使われたときにimportされます。登録はそのPythonプロセスの中だけで有効なので、別のプロセスやバッチジョブでは先頭でモジュールをimportします。
同じ名前に別のファクトリーを登録すると`ValueError`になり、収録済みのデータ源と名前が重なったことが分かります。

## 制約

- 登録をプロセスをまたいで残す仕組み（entry pointや設定ファイル）はありません。
- データセットIDは`<mission>.<instrument>.<product>`で、収録済みのデータ源と同じ名前空間です。後で同じ名前のミッションが収録されると、`normalized/`などのデータセットが重なり得ます。
- `guide()`は日本語と英語で同じ文を返します。
