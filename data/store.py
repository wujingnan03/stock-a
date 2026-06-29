"""D6: Parquet 本地存储。

只负责"读写本地数据仓库"这一件事，不碰网络、不做取数编排（取数编排在 updater）。

落盘约定：
- 日线：按股票代码每只一个文件，`<root>/<paths.raw_daily>/<code>.parquet`。
- 概念当日涨跌幅榜：按交易日每天一份快照，`<root>/<paths.concept_rankings>/<YYYYMMDD>.parquet`。
- 数据快照：`<root>/<paths.snapshot>`（默认 data/data_snapshot.json）。

关键不变量：
- 幂等：同一 (code, date) 只保留一条，重复写入不产生重复行。
- 窗口覆盖：重拉最近一段时，新数据 fetched_at 更新，会覆盖旧行（复用 cleaner 的 latest 口径）。
- 原子写：先写临时文件再 os.replace，写中断不会留下半个文件、不破坏已有 Parquet。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

import pandas as pd

from config_loader import PROJECT_ROOT
from data.cleaner import clean_daily
from data.schema import empty_daily

# 概念榜快照标准列（与 data/providers/concept_provider.py 的 CONCEPT_RANKING_COLUMNS 一致）
CONCEPT_RANKING_COLUMNS = ["date", "concept_code", "concept_name", "pct_change", "rank"]

# 默认相对路径（缺省时使用，settings.paths 可覆盖）
DEFAULT_PATHS = {
    "raw_daily": "data/raw/daily",
    "concept_rankings": "data/raw/concepts/rankings",
    "snapshot": "data/data_snapshot.json",
    "runs": "data/processed/runs",
}
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _date_key(date) -> str:
    """把日期统一成文件名用的 'YYYYMMDD'。

    接受 Timestamp / date / datetime / '2024-01-03' / '20240103'。
    """
    if isinstance(date, (pd.Timestamp, dt.date, dt.datetime)):
        return pd.Timestamp(date).strftime("%Y%m%d")
    return str(date).strip().replace("-", "")


def _empty_concept_ranking() -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.Series(dtype="datetime64[ns]"),
        "concept_code": pd.Series(dtype="object"),
        "concept_name": pd.Series(dtype="object"),
        "pct_change": pd.Series(dtype="float64"),
        "rank": pd.Series(dtype="int64"),
    })


def _normalize_concept_ranking(df: pd.DataFrame) -> pd.DataFrame:
    """概念榜落盘前固定 schema：缺列报错，多余列丢弃，列序稳定。"""
    missing = [c for c in CONCEPT_RANKING_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"概念榜缺少必填列: {missing}")
    out = df[CONCEPT_RANKING_COLUMNS].copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    out["pct_change"] = pd.to_numeric(out["pct_change"], errors="coerce").astype("float64")
    out["rank"] = pd.to_numeric(out["rank"], errors="coerce").astype("Int64")
    return out.reset_index(drop=True)


def _atomic_write(path: Path, write_fn) -> Path:
    """原子写：在同目录写临时文件，成功后 os.replace 覆盖目标。

    write_fn(tmp_path) 负责把内容写到临时文件。写入异常时清理临时文件，
    保证目标文件要么是旧内容、要么是完整新内容，不会出现半截文件。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        write_fn(tmp)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return path


class ParquetStore:
    """本地 Parquet 数据仓库读写。

    构造：
    - root: 仓库根目录（生产为项目根；测试传 tmp_path）。
    - paths: 相对 root 的子路径覆盖（缺省用 DEFAULT_PATHS），通常来自 settings.paths。
    """

    def __init__(self, *, root: str | Path | None = None, paths: dict | None = None) -> None:
        self.root = Path(root) if root is not None else Path(PROJECT_ROOT)
        p = {**DEFAULT_PATHS, **(paths or {})}
        self.daily_dir = self.root / p["raw_daily"]
        self.concept_dir = self.root / p["concept_rankings"]
        self.snapshot_path = self.root / p["snapshot"]
        self.runs_dir = self.root / p["runs"]

    @classmethod
    def from_settings(cls, settings: dict | None = None, *, root: str | Path | None = None) -> "ParquetStore":
        """从全局配置构造：读取 settings.paths，root 缺省为项目根。"""
        paths = (settings or {}).get("paths", {}) if isinstance(settings, dict) else {}
        return cls(root=root, paths=paths)

    # ---- 日线 ----
    def daily_path(self, code: str) -> Path:
        return self.daily_dir / f"{code}.parquet"

    def read_daily(self, code: str) -> pd.DataFrame:
        """读单只股票日线；文件不存在时返回带标准列的空表。"""
        path = self.daily_path(code)
        if not path.exists():
            return empty_daily()
        return pd.read_parquet(path)

    def list_daily_codes(self) -> list[str]:
        """列出本地已落盘的股票代码。"""
        if not self.daily_dir.exists():
            return []
        return sorted(path.stem for path in self.daily_dir.glob("*.parquet"))

    def last_date(self, code: str) -> pd.Timestamp | None:
        """返回某股票本地已有的最后交易日；无数据返回 None。"""
        df = self.read_daily(code)
        if len(df) == 0:
            return None
        date = pd.to_datetime(df["date"], errors="coerce").dropna()
        return None if len(date) == 0 else date.max()

    def write_daily(self, df: pd.DataFrame, *, replace: bool = False) -> list[str]:
        """写入日线，返回写入的股票代码列表。

        默认与本地已有数据合并后经 clean_daily 去重（同 (code,date) 保留 fetched_at 最新），
        因此重复写入幂等、重拉最近窗口会覆盖旧行。空输入不创建文件。

        replace=True 时整段替换：不与旧数据合并，直接用 df 覆盖该股票文件。
        用于"整段重拉重锚"场景（换源/改复权口径/qfq 锚漂移），避免旧锚行残留。
        """
        if df is None or len(df) == 0:
            return []
        written: list[str] = []
        for code, group in df.groupby("code"):
            if replace:
                combined = group
            else:
                existing = self.read_daily(code)
                combined = group if len(existing) == 0 else pd.concat([existing, group], ignore_index=True)
            cleaned = clean_daily(combined)
            self._write_parquet(self.daily_path(code), cleaned)
            written.append(str(code))
        return written

    # ---- 概念当日榜 ----
    def concept_ranking_path(self, date) -> Path:
        return self.concept_dir / f"{_date_key(date)}.parquet"

    def read_concept_ranking(self, date) -> pd.DataFrame:
        """读某交易日概念榜快照；不存在返回空表。"""
        path = self.concept_ranking_path(date)
        if not path.exists():
            return _empty_concept_ranking()
        return pd.read_parquet(path)

    def list_concept_ranking_dates(self) -> list[pd.Timestamp]:
        """列出本地概念榜快照日期。"""
        if not self.concept_dir.exists():
            return []
        dates: list[pd.Timestamp] = []
        for path in self.concept_dir.glob("*.parquet"):
            parsed = pd.to_datetime(path.stem, format="%Y%m%d", errors="coerce")
            if not pd.isna(parsed):
                dates.append(pd.Timestamp(parsed))
        return sorted(dates)

    def read_concept_rankings_until(self, date, *, limit: int) -> pd.DataFrame:
        """读取截至 date 的最近 limit 个概念榜快照并合并。"""
        end = pd.Timestamp(date)
        dates = [d for d in self.list_concept_ranking_dates() if d <= end]
        selected = dates[-int(limit):]
        frames = [self.read_concept_ranking(d) for d in selected]
        frames = [df for df in frames if df is not None and len(df) > 0]
        if not frames:
            return _empty_concept_ranking()
        return pd.concat(frames, ignore_index=True)

    def write_concept_ranking(self, df: pd.DataFrame, date) -> Path | None:
        """落盘某交易日概念榜快照（按交易日整文件覆盖，幂等）。空输入不写。"""
        if df is None or len(df) == 0:
            return None
        path = self.concept_ranking_path(date)
        self._write_parquet(path, _normalize_concept_ranking(df))
        return path

    # ---- 数据快照 ----
    def write_snapshot(self, snapshot: dict) -> Path:
        """写 data_snapshot.json（原子写）。"""
        def _w(tmp: Path) -> None:
            tmp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

        return _atomic_write(self.snapshot_path, _w)

    def read_snapshot(self) -> dict | None:
        if not self.snapshot_path.exists():
            return None
        return json.loads(self.snapshot_path.read_text(encoding="utf-8"))

    # ---- 策略运行结果 ----
    def run_result_path(self, run_id: str) -> Path:
        run_id = str(run_id)
        if not _RUN_ID_RE.fullmatch(run_id):
            raise ValueError(f"非法 run_id: {run_id}")
        path = (self.runs_dir / f"{run_id}.json").resolve()
        runs_dir = self.runs_dir.resolve()
        if path.parent != runs_dir:
            raise ValueError(f"非法 run_id: {run_id}")
        return path

    def write_run_result(self, run_id: str, payload: dict) -> Path:
        """写入一次 screen 运行结果。"""
        path = self.run_result_path(run_id)

        def _w(tmp: Path) -> None:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        return _atomic_write(path, _w)

    def read_run_result(self, run_id: str) -> dict:
        """读取一次 screen 运行结果；文件不存在时抛 FileNotFoundError。"""
        path = self.run_result_path(run_id)
        if not path.exists():
            raise FileNotFoundError(f"run 结果不存在: {run_id}")
        return json.loads(path.read_text(encoding="utf-8"))

    def latest_run_id(self) -> str | None:
        """返回最近一次 run 的 id（按文件修改时间排序，跨策略也准确）。"""
        if not self.runs_dir.exists():
            return None
        files = list(self.runs_dir.glob("*.json"))
        if not files:
            return None
        return max(files, key=lambda p: p.stat().st_mtime).stem

    # ---- 内部 ----
    @staticmethod
    def _write_parquet(path: Path, df: pd.DataFrame) -> Path:
        return _atomic_write(path, lambda tmp: df.to_parquet(tmp, index=False))
