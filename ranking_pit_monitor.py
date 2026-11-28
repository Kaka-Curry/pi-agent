# -*- coding: utf-8 -*-
"""PIT Ranking Snapshot 只读健康监控层（排序证据治理第 2 批）。

性质
----
**只读监控与报告基础设施。**

- ❌ 不修改生产打分 / 股票池 / 权重 / 角色 / 决策 / 交易逻辑
- ❌ 不运行回测 / 因子发现 / ML / 收益优化 / 个股推荐
- ❌ **不创建、修改、删除或回填** POOLSNAP / RANKSNAP，及其 `chain.jsonl`
- ❌ 不编辑任何 cron / launchd / systemd / shell profile / 调度文件

唯一写入目录
------------
`output/research/ranking_pit_monitor/`（按日期 append-only；同日日报已存在 → 拒绝覆盖）

产物
----
| 路径 | 说明 |
|---|---|
| `daily/RANKMON-YYYYMMDD.md` | 人类可读日报（**禁止覆盖历史**） |
| `daily/RANKMON-YYYYMMDD.json` | 同日机器可读报告 |
| `summary.csv` | 逐日一行汇总（append-only） |
| `alerts.jsonl` | 逐条 alert（append-only） |
| `README.md` | 说明（首次创建） |
| `manifest.json` | 输入 hash / 行数 / 日期 / 记忆限制 |
| `figures/` | 可选描述性图 |

关键口径
--------
- **交易日感知**：`trading_day_lag` 与 `calendar_lag_days` 都记录；严重度按任务规定用
  **日历年差**（0 正常 / 1 WARN / >1 CRITICAL），另发 `NON_TRADING_DAY_LAG`(INFO) 说明
  「差 1 日完全落在非交易日」——避免把周末误读为生产失败。
- **< 20 个快照不做 z-score**：只记录差异，不定义统计异常。
- **证据状态**：只允许 `PIT_GENERATED`；出现 `NON_PIT_CONFLICTING_HISTORY` 或 FAILED 文件 → CRITICAL。
"""

from __future__ import annotations

import hashlib
import json
import statistics
import sys
from dataclasses import dataclass, field
from datetime import date as _date
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

# ── 常量 ────────────────────────────────────────────────────────────

MONITOR_DIR_NAME = "ranking_pit_monitor"
DAILY_SUBDIR = "daily"
REPORT_PREFIX = "RANKMON-"

SOURCE_MANIFEST = "manifest"
SOURCE_DAILY = "daily"
SOURCE_SUMMARY = "summary"
SOURCE_ALERTS = "alerts"
SOURCE_README = "README"
SOURCE_FIGURES = "figures"

#: 生成延迟分级（按任务规定：日历年差）
LAG_OK = 0
LAG_WARN = 1
LAG_CRITICAL = 2

#: 滚动 z-score 解禁所需的历史快照数
ZSCORE_MIN_HISTORY = 20

#: PIT 证据天数里程碑
PIT_TARGETS = (60, 120, 250)

#: 未接入模块 → 必须为 null
NULL_MODULE_COLUMNS = (
    "serenity_score", "crowding_score", "regime_label",
    "action", "action_reason_codes", "inertia_penalty", "drawdown_penalty",
)

#: 已接入的分数与组件列
SCORE_FIELDS = ("score_v3", "launch", "reversal", "volume_rhythm", "factor")

#: 流动性门槛（与 PIT 池治理 D8 一致）
LIQUIDITY_THRESHOLD_YUAN = 50_000_000.0

#: alert 类别（最低必须覆盖清单）
ALERT_CATEGORIES: tuple[str, ...] = (
    "POOLSNAP_MISSING",
    "RANKSNAP_MISSING",
    "POOL_RANK_DATE_MISMATCH",
    "ROSTER_HASH_MISMATCH",
    "CHAIN_INVALID",
    "FILE_TAMPER_SUSPECTED",
    "GENERATED_LAG_WARN",
    "GENERATED_LAG_CRITICAL",
    "NON_TRADING_DAY_LAG",
    "RANK_GAP_OR_DUPLICATE",
    "SCORE_FIELD_MISSING",
    "MODULE_STATE_CHANGED",
    "VERSION_CHANGED",
    "VERSION_AND_DISTRIBUTION_CHANGE",
    "T1_TRADABILITY_PENDING",
    "NON_PIT_EVIDENCE_BLOCKED",
    "PIT_HISTORY_INSUFFICIENT",
    "PRODUCTION_OUTPUT_UNFROZEN",
    "MONITOR_BASELINE",
)

SEVERITIES = ("INFO", "WARN", "CRITICAL")

#: 只读输入白名单（监控**只**读这些）
ALLOWED_INPUTS: tuple[str, ...] = (
    "data/pool_snapshots",
    "data/ranking_snapshots",
    "output/research/pool_pit/chain.jsonl",
    "output/research/ranking_pit/chain.jsonl",
    "output/signal_demo_all.csv",
    "universe.py",
    "scoring_config.py",
    "scoring_v3.py",
    "scoring_common.py",
    "data/all_a/panel_all_a.parquet",
    "data/all_a/panel_long.parquet",
    "signal_demo.py",
)


class MonitorError(RuntimeError):
    """监控基础设施错误。"""


class ReportExists(MonitorError):
    """同日监控报告已存在 —— 禁止覆盖。"""


# ── 路径 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class MonitorPaths:
    root: Path
    out_dir: Path
    daily_dir: Path

    @property
    def summary(self) -> Path:
        return self.out_dir / "summary.csv"

    @property
    def alerts(self) -> Path:
        return self.out_dir / "alerts.jsonl"

    @property
    def readme(self) -> Path:
        return self.out_dir / "README.md"

    @property
    def manifest(self) -> Path:
        return self.out_dir / "manifest.json"

    @property
    def figures(self) -> Path:
        return self.out_dir / "figures"

    def report_md(self, as_of: str) -> Path:
        return self.daily_dir / f"{REPORT_PREFIX}{_norm_date(as_of)}.md"

    def report_json(self, as_of: str) -> Path:
        return self.daily_dir / f"{REPORT_PREFIX}{_norm_date(as_of)}.json"


def project_root() -> Path:
    return Path(__file__).resolve().parent


def default_paths(root: Path | str | None = None) -> MonitorPaths:
    r = Path(root).resolve() if root is not None else project_root()
    out = r / "output" / "research" / MONITOR_DIR_NAME
    return MonitorPaths(root=r, out_dir=out, daily_dir=out / DAILY_SUBDIR)


# ── 小工具 ──────────────────────────────────────────────────────────


def _norm_date(v: Any) -> str:
    if isinstance(v, str):
        s = v.strip().replace("-", "").replace("/", "").replace(".", "")
        if len(s) == 8 and s.isdigit():
            return s
        raise ValueError(f"无法解析日期: {v!r}")
    if isinstance(v, (_date, datetime)):
        return v.strftime("%Y%m%d")
    if hasattr(v, "strftime"):
        return v.strftime("%Y%m%d")
    raise ValueError(f"无法解析日期: {v!r}")


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _md5(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as fh:
        for c in iter(lambda: fh.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def _fp(p: Path) -> dict:
    st = p.stat()
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns}


def roster_hash(codes: Sequence[str]) -> str:
    uniq = sorted({str(c).strip() for c in codes})
    return hashlib.sha256(",".join(uniq).encode("utf-8")).hexdigest()


def alert_id(as_of: str, category: str, message: str) -> str:
    """确定性 alert id（同一 (as_of, category, message) 恒等）。"""
    h = hashlib.sha1(f"{as_of}|{category}|{message}".encode("utf-8")).hexdigest()[:12]
    return f"ALERT-{_norm_date(as_of)}-{category}-{h}"


def make_alert(as_of: str, severity: str, category: str, message: str,
               evidence: Mapping[str, Any] | None = None,
               suggested_manual_check: str = "",
               created_at: str | None = None) -> dict:
    assert severity in SEVERITIES, severity
    return {
        "alert_id": alert_id(as_of, category, message),
        "as_of": _norm_date(as_of),
        "severity": severity,
        "category": category,
        "message": message,
        "evidence": dict(evidence or {}),
        "suggested_manual_check": suggested_manual_check,
        "created_at": created_at or _now(),
    }


def _read_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    with open(p, encoding="utf-8") as fh:
        for ln, line in enumerate(fh, 1):
            s = line.strip()
            if not s:
                continue
            try:
                out.append(json.loads(s))
            except json.JSONDecodeError as exc:
                raise MonitorError(f"{p}:{ln} 非法 JSON: {exc}") from exc
    return out


# ── 输入读取（全部只读） ────────────────────────────────────────────


def list_snapshots(root: Path, kind: str) -> list[tuple[str, Path]]:
    """`kind ∈ {'POOLSNAP','RANKSNAP'}` → [(YYYYMMDD, path)] 升序。"""
    if kind == "POOLSNAP":
        d = root / "data" / "pool_snapshots"
    elif kind == "RANKSNAP":
        d = root / "data" / "ranking_snapshots"
    else:
        raise MonitorError(f"未知快照类型 {kind}")
    out: list[tuple[str, Path]] = []
    if not d.exists():
        return out
    for p in sorted(d.glob(f"{kind}-*.parquet")):
        stem = p.stem.split("-", 1)[1]
        if len(stem) == 8 and stem.isdigit():
            out.append((stem, p))
    return out


def list_failed_markers(root: Path, kind: str) -> list[Path]:
    d = (root / "data" / "pool_snapshots") if kind == "POOLSNAP" else (root / "data" / "ranking_snapshots")
    return sorted(d.glob(f"{kind}-*.FAILED")) if d.exists() else []


def read_chain_file(root: Path, which: str) -> list[dict]:
    p = (root / "output" / "research" / "pool_pit" / "chain.jsonl" if which == "pool"
         else root / "output" / "research" / "ranking_pit" / "chain.jsonl")
    return _read_jsonl(p)


def load_trade_days(root: Path, *, panel: Path | None = None) -> list[str]:
    """交易日历（来自 PIT 因子面板，只读）。"""
    p = panel or (root / "data" / "all_a" / "panel_long.parquet")
    if not p.exists():
        return []
    d = pd.read_parquet(p, columns=["date"])
    return sorted({str(x) for x in d["date"].astype(str).unique()})


def trading_day_lag(as_of: str, generated_on: str, trade_days: Sequence[str]) -> int:
    """`generated_on` 相对 `as_of` 跨过的**交易日**数（0 = 当天或全部落在非交易日）。"""
    a = _norm_date(as_of)
    g = _norm_date(generated_on)
    if g <= a:
        return 0
    return sum(1 for t in trade_days if a < t <= g)


def load_snapshot(p: Path) -> pd.DataFrame:
    return pd.read_parquet(p)


def load_universe_tags(root: Path) -> dict[str, list[str]]:
    r = str(root)
    if r not in sys.path:
        sys.path.insert(0, r)
    try:
        import universe as u  # noqa: PLC0415

        return {str(c): [str(t) for t in u.theme_tags_for(str(c))] for c in u.CANDIDATE_TS_CODES}
    except Exception:
        return {}


def load_industry(root: Path, as_of: str, codes: Sequence[str]) -> dict[str, str]:
    p = root / "data" / "all_a" / "panel_long.parquet"
    if not p.exists():
        return {}
    d = pd.read_parquet(p, columns=["ts_code", "date", "industry"])
    d["date"] = d["date"].astype(str)
    d = d[(d["date"] == _norm_date(as_of)) & (d["ts_code"].isin(set(codes)))]
    return {str(r.ts_code): str(r.industry) for r in d.itertuples(index=False) if pd.notna(r.industry)}


def load_market_snapshot(root: Path, as_of: str, codes: Sequence[str]) -> pd.DataFrame:
    """只读 `panel_all_a`：`circ_mv`（万元）/ `amount`（千元）/ `close`。

    仅用于**流动性描述**；金额单位原样保留并在报告中标注。
    """
    p = root / "data" / "all_a" / "panel_all_a.parquet"
    if not p.exists():
        return pd.DataFrame(columns=["ts_code", "circ_mv", "amount", "close"])
    d = pd.read_parquet(p, columns=["ts_code", "trade_date", "circ_mv", "amount", "close"])
    d = d[(d["trade_date"].astype(str) == _norm_date(as_of)) & (d["ts_code"].isin(set(codes)))]
    return d.drop_duplicates("ts_code")


def source_hashes(root: Path) -> dict[str, str | None]:
    out = {}
    for n in ("universe.py", "scoring_config.py", "scoring_v3.py", "scoring_common.py", "signal_demo.py"):
        p = root / n
        out[n] = _md5(p) if p.exists() else None
    return out


# ── 统计 ────────────────────────────────────────────────────────────


def describe_series(s: pd.Series) -> dict[str, Any]:
    v = pd.to_numeric(s, errors="coerce")
    ok = v.dropna()
    n = int(len(v))
    if ok.empty:
        return {"count": 0, "n_total": n, "missing_rate": 1.0 if n else None}
    q = ok.quantile([0.05, 0.25, 0.5, 0.75, 0.95])
    return {
        "count": int(ok.size), "n_total": n,
        "missing_rate": round(1.0 - ok.size / n, 6) if n else None,
        "min": float(ok.min()), "p05": float(q.loc[0.05]), "p25": float(q.loc[0.25]),
        "median": float(q.loc[0.5]), "p75": float(q.loc[0.75]), "p95": float(q.loc[0.95]),
        "max": float(ok.max()), "mean": float(ok.mean()),
        "std": float(ok.std(ddof=1)) if ok.size > 1 else None,
    }


def hhi(counts: Mapping[str, int]) -> float:
    tot = sum(counts.values())
    if not tot:
        return float("nan")
    return float(sum((c / tot) ** 2 for c in counts.values()))


def _value_counts(items: Sequence[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for x in items:
        out[str(x)] = out.get(str(x), 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


# ── 各监控块 ────────────────────────────────────────────────────────


def check_chain(root: Path, which: str, as_of: str) -> tuple[dict, list[dict]]:
    """链完整性（只读）。返回 (摘要, alerts)。"""
    alerts: list[dict] = []
    rows = read_chain_file(root, which)
    ids: dict[str, int] = {}
    issues: list[str] = []
    prev = None
    for r in rows:
        sid = str(r.get("snapshot_id"))
        ids[sid] = ids.get(sid, 0) + 1
        if ids[sid] > 1:
            issues.append(f"重复 snapshot_id: {sid}")
        if prev is None:
            if r.get("prev_roster_hash") not in (None, ""):
                issues.append(f"{sid} 首个快照不应有 prev_roster_hash")
        else:
            if r.get("prev_snapshot_id") != prev.get("snapshot_id"):
                issues.append(f"{sid} prev_snapshot_id 断链")
            if r.get("prev_roster_hash") != prev.get("roster_hash"):
                issues.append(f"{sid} prev_roster_hash 与上一快照不一致")
        fp = Path(str(r.get("path", "")))
        if not fp.exists():
            issues.append(f"{sid} 快照文件缺失")
        else:
            if r.get("file_md5"):
                if _md5(fp) != r["file_md5"]:
                    issues.append(f"{sid} 文件 md5 与链不一致")
                    alerts.append(make_alert(
                        as_of, "CRITICAL", "FILE_TAMPER_SUSPECTED",
                        f"{which} 链条目 {sid} 的文件 md5 与链记录不一致（疑似被改写）",
                        {"snapshot_id": sid, "path": str(fp), "chain_md5": r["file_md5"]},
                        "人工比对文件字节与链记录；不要修改链"))
            try:
                mt = datetime.fromtimestamp(fp.stat().st_mtime, tz=timezone.utc)
                sa = datetime.fromisoformat(str(r.get("saved_at")).replace("Z", "+00:00")).astimezone(timezone.utc)
                if (mt - sa).total_seconds() > 3600:
                    issues.append(f"{sid} 文件 mtime 晚于 saved_at 超过 1h")
                    alerts.append(make_alert(
                        as_of, "CRITICAL", "FILE_TAMPER_SUSPECTED",
                        f"{which} 链条目 {sid} 的文件 mtime 晚于 saved_at 超过 1 小时",
                        {"snapshot_id": sid, "mtime": mt.isoformat(), "saved_at": sa.isoformat()},
                        "检查是否有事后改写"))
            except Exception:
                pass
        prev = r
    if issues:
        alerts.append(make_alert(
            as_of, "CRITICAL", "CHAIN_INVALID",
            f"{which} chain 校验发现 {len(issues)} 项问题",
            {"which": which, "issues": issues[:20], "n_issues": len(issues)},
            "人工核查 chain 与快照文件；**不要**自动修复链"))
    return {"which": which, "n_entries": len(rows), "n_issues": len(issues),
            "issues": issues, "ok": not issues}, alerts


def check_pair(root: Path, as_of: str, paths: MonitorPaths) -> tuple[dict, list[dict]]:
    """POOLSNAP / RANKSNAP 配对与证据状态（块 1、8）。"""
    d = _norm_date(as_of)
    alerts: list[dict] = []
    info: dict[str, Any] = {"as_of": d}

    pool_p = root / "data" / "pool_snapshots" / f"POOLSNAP-{d}.parquet"
    rank_p = root / "data" / "ranking_snapshots" / f"RANKSNAP-{d}.parquet"
    info["pool_snapshot_exists"] = pool_p.exists()
    info["rank_snapshot_exists"] = rank_p.exists()

    if not pool_p.exists():
        alerts.append(make_alert(d, "CRITICAL", "POOLSNAP_MISSING",
                                 f"缺少同日 POOLSNAP: POOLSNAP-{d}.parquet",
                                 {"path": str(pool_p), "as_of": d},
                                 "先运行 scripts/snapshot_pool.py daily；监控不创建快照"))
    if not rank_p.exists():
        alerts.append(make_alert(d, "CRITICAL", "RANKSNAP_MISSING",
                                 f"缺少同日 RANKSNAP: RANKSNAP-{d}.parquet",
                                 {"path": str(rank_p), "as_of": d},
                                 "先运行 scripts/snapshot_ranking.py daily；监控不创建快照"))

    info["pool_failed_markers"] = [str(x) for x in list_failed_markers(root, "POOLSNAP")]
    info["rank_failed_markers"] = [str(x) for x in list_failed_markers(root, "RANKSNAP")]
    # POOLSNAP 的 .FAILED 是「池快照建失败」的留痕，**不在排序证据链内** → advisory WARN。
    # RANKSNAP 的 .FAILED 会直接阻断排序证据 → 由 evidence_milestones 发 CRITICAL。
    if info["pool_failed_markers"]:
        alerts.append(make_alert(
            d, "WARN", "NON_PIT_EVIDENCE_BLOCKED",
            f"存在 {len(info['pool_failed_markers'])} 个 POOLSNAP .FAILED 留痕"
            f"（不进入排序证据链，仅提示）",
            {"pool_failed_markers": info["pool_failed_markers"][:10],
             "in_ranking_chain": False},
            "确认这些日期的失败原因是否已解决；**不得**把 FAILED 当作证据，"
            "也**不要**删除留痕（保留审计痕迹）"))

    if pool_p.exists() and rank_p.exists():
        pool = load_snapshot(pool_p)
        rank = load_snapshot(rank_p)
        info["pool_members"] = int(len(pool))
        info["rank_rows"] = int(len(rank))
        pc, rc = set(pool["ts_code"].astype(str)), set(rank["ts_code"].astype(str))
        prh = str(pool["roster_hash"].astype(str).iloc[0])
        rrh = str(rank["roster_hash"].astype(str).iloc[0])
        rr_prh = str(rank["pool_roster_hash"].astype(str).iloc[0])
        info.update({"pool_roster_hash": prh, "rank_roster_hash": rrh,
                     "rank_pool_roster_hash": rr_prh,
                     "recomputed_roster_hash": roster_hash(rc),
                     "members_equal": pc == rc})
        if pc != rc:
            alerts.append(make_alert(
                d, "CRITICAL", "POOL_RANK_DATE_MISMATCH",
                f"POOLSNAP 与 RANKSNAP 成员集不一致（池 {len(pc)} vs 排序 {len(rc)}）",
                {"missing_in_rank": sorted(pc - rc)[:10], "extra_in_rank": sorted(rc - pc)[:10]},
                "检查两个业务日是否错位；不要修改快照"))
        if not (prh == rrh == rr_prh == roster_hash(rc)):
            alerts.append(make_alert(
                d, "CRITICAL", "ROSTER_HASH_MISMATCH",
                "roster hash 不一致（pool vs rank vs 重算）",
                {"pool": prh, "rank": rrh, "rank_pool_ref": rr_prh, "recomputed": roster_hash(rc)},
                "人工核查 roster；不要自动修复"))
        ev = set(rank["evidence_status"].astype(str).unique())
        info["evidence_status"] = sorted(ev)
        if ev != {"PIT_GENERATED"}:
            alerts.append(make_alert(
                d, "CRITICAL", "NON_PIT_EVIDENCE_BLOCKED",
                f"evidence_status 非 PIT_GENERATED: {sorted(ev)}",
                {"evidence_status": sorted(ev), "ref": "SCORE_HISTORY_EVIDENCE_WARNING.md"},
                "阻断该快照的一切研究引用"))
    return info, alerts


def check_lag(root: Path, as_of: str, trade_days: Sequence[str]) -> tuple[dict, list[dict]]:
    """时点与生成延迟（块 2）。"""
    d = _norm_date(as_of)
    alerts: list[dict] = []
    rows = read_chain_file(root, "ranking")
    rec = next((r for r in rows if str(r.get("as_of")) == d), None)
    info: dict[str, Any] = {"as_of": d}
    if not rec:
        return info, alerts
    cal = int(rec.get("generated_lag_days", -1))
    saved = str(rec.get("saved_at", ""))
    saved_day = saved[:10].replace("-", "") if saved else ""
    tlag = trading_day_lag(d, saved_day, trade_days) if saved_day else -1
    info.update({"saved_at": saved, "generated_lag_days_calendar": cal,
                 "trading_day_lag": tlag, "generated_on": saved_day})
    if cal >= LAG_CRITICAL:
        alerts.append(make_alert(
            d, "CRITICAL", "GENERATED_LAG_CRITICAL",
            f"生成延迟 {cal} 日（≥{LAG_CRITICAL}）→ 可能非当日真实生成",
            {"calendar_lag_days": cal, "trading_day_lag": tlag, "saved_at": saved},
            "核查该 RANKSNAP 是否真为当时生成；必要时作废并重建"))
    elif cal == LAG_WARN:
        alerts.append(make_alert(
            d, "WARN", "GENERATED_LAG_WARN",
            f"生成延迟 {cal} 日（{LAG_WARN}=WARN）",
            {"calendar_lag_days": cal, "trading_day_lag": tlag, "saved_at": saved},
            "若延迟全部落在非交易日可接受（见 INFO 告警）"))
    if cal >= 1 and tlag == 0:
        alerts.append(make_alert(
            d, "INFO", "NON_TRADING_DAY_LAG",
            f"日历延迟 {cal} 日，但跨过的交易日 = 0 → 完全落在周末/节假日，非生产失败",
            {"calendar_lag_days": cal, "trading_day_lag": tlag, "generated_on": saved_day},
            "无需处理；仅在日历延迟 ≥2 且交易日延迟 ≥1 时才需人工核查"))
    return info, alerts


def check_cross_section(root: Path, as_of: str) -> tuple[dict, list[dict]]:
    """截面完整性（块 3）。"""
    d = _norm_date(as_of)
    alerts: list[dict] = []
    p = root / "data" / "ranking_snapshots" / f"RANKSNAP-{d}.parquet"
    if not p.exists():
        return {"as_of": d, "available": False}, alerts
    df = load_snapshot(p)
    info: dict[str, Any] = {"as_of": d, "available": True, "n_rows": int(len(df))}

    el = df[df["eligible_asof"].astype(bool)]
    rk = pd.to_numeric(el["rank"], errors="coerce")
    info.update({"n_eligible": int(len(el)), "n_ranked": int(rk.notna().sum())})
    if rk.isna().any():
        alerts.append(make_alert(
            d, "CRITICAL", "RANK_GAP_OR_DUPLICATE",
            f"eligible 行有 {int(rk.isna().sum())} 个 rank 为空",
            {"n_null_rank": int(rk.isna().sum())},
            "检查 rank 分配规则"))
    else:
        got = sorted(rk.astype(int).tolist())
        want = list(range(1, len(got) + 1))
        dups = len(got) - len(set(got))
        if got != want or dups:
            alerts.append(make_alert(
                d, "CRITICAL", "RANK_GAP_OR_DUPLICATE",
                f"rank 非 1..N 唯一连续（n={len(got)} dup={dups}）",
                {"n": len(got), "duplicates": dups,
                 "first_gap": next((i + 1 for i, v in enumerate(got) if v != i + 1), None)},
                "检查 rank 分配与并列规则"))
    if df[~df["eligible_asof"].astype(bool)]["rank"].notna().any():
        alerts.append(make_alert(
            d, "CRITICAL", "RANK_GAP_OR_DUPLICATE",
            "非 eligible 行存在 rank（违反 rank_scope_rule）",
            {"n_non_eligible_with_rank": int(df[~df["eligible_asof"].astype(bool)]["rank"].notna().sum())},
            "检查 rank 覆盖规则"))

    # score_primary_col 一致性
    try:
        r = str(root)
        if r not in sys.path:
            sys.path.insert(0, r)
        from scoring_config import PRIMARY_SCORE_COL  # noqa: PLC0415

        want_col = str(PRIMARY_SCORE_COL)
    except Exception:
        want_col = None
    cols = sorted(set(df["score_primary_col"].astype(str)))
    legacy_schema = "score_v4" not in df.columns and cols == ["score_v3"]
    info["score_primary_col"] = cols
    info["primary_score_col_expected"] = want_col
    info["schema"] = "LEGACY_V3_PRIMARY" if legacy_schema else "V4_PRIMARY"
    if want_col and cols != [want_col] and not legacy_schema:
        alerts.append(make_alert(
            d, "CRITICAL", "SCORE_FIELD_MISSING",
            f"score_primary_col={cols} 与生产 PRIMARY_SCORE_COL={want_col} 不一致",
            {"actual": cols, "expected": want_col}, "检查配置漂移"))
    if "score_v4" in df.columns:
        bad = int((pd.to_numeric(df["score_primary"], errors="coerce")
                   - pd.to_numeric(df["score_v4"], errors="coerce")).abs().gt(1e-12).sum())
        if bad:
            alerts.append(make_alert(
                d, "CRITICAL", "SCORE_FIELD_MISSING",
                f"score_primary 与 score_v4 不一致行数={bad}",
                {"n_mismatch": bad}, "检查字段映射"))
    elif legacy_schema:
        bad = int((pd.to_numeric(df["score_primary"], errors="coerce")
                   - pd.to_numeric(df["score_v3"], errors="coerce")).abs().gt(1e-12).sum())
        if bad:
            alerts.append(make_alert(
                d, "CRITICAL", "SCORE_FIELD_MISSING",
                f"legacy score_primary 与 score_v3 不一致行数={bad}",
                {"n_mismatch": bad}, "检查字段映射"))

    # 关键列缺失率
    miss = {c: float(df[c].isna().mean()) for c in
            ("score_v4", "score_v3", "launch", "reversal", "volume_rhythm", "factor",
             "close", "amount_20d_avg", "eligible_asof") if c in df.columns}
    info["missing_rate"] = {k: round(v, 6) for k, v in miss.items()}
    for c, v in miss.items():
        if c in ("close", "eligible_asof") and v > 0:
            alerts.append(make_alert(
                d, "CRITICAL", "SCORE_FIELD_MISSING",
                f"关键列 {c} 缺失率 {v:.4f}", {"column": c, "missing_rate": v}, "检查上游输入"))
        elif c in SCORE_FIELDS and v > 0.05:
            alerts.append(make_alert(
                d, "WARN", "SCORE_FIELD_MISSING",
                f"分数列 {c} 缺失率 {v:.4f} (>5%)", {"column": c, "missing_rate": v}, "检查上游"))

    # 未接入模块必须为 null
    nonnull_mods = {}
    for c in NULL_MODULE_COLUMNS:
        if c in df.columns:
            n = int(df[c].notna().sum())
            if n:
                nonnull_mods[c] = n
    info["null_module_columns"] = NULL_MODULE_COLUMNS
    info["module_status"] = sorted(set(df.get("module_status", pd.Series([""])).astype(str)))
    info["action_status"] = sorted(set(df.get("action_status", pd.Series([""])).astype(str)))
    if nonnull_mods:
        alerts.append(make_alert(
            d, "WARN", "MODULE_STATE_CHANGED",
            f"未接入模块列出现非空值: {list(nonnull_mods)}",
            {"nonnull_counts": nonnull_mods,
             "module_status": info["module_status"], "action_status": info["action_status"]},
            "确认是否有人接入了新模块；**本监控不解释、不使用这些值**"))
    return info, alerts


def score_drift(root: Path, as_of: str, history_days: Sequence[str]) -> tuple[dict, list[dict]]:
    """分数与组件漂移（块 4）。"""
    d = _norm_date(as_of)
    alerts: list[dict] = []
    p = root / "data" / "ranking_snapshots" / f"RANKSNAP-{d}.parquet"
    if not p.exists():
        return {"as_of": d, "available": False}, alerts
    df = load_snapshot(p)
    dist = {c: describe_series(df[c]) for c in SCORE_FIELDS if c in df.columns}
    el = df[df["eligible_asof"].astype(bool)]
    top10 = el.nsmallest(10, "rank")
    dist_top10 = {c: describe_series(top10[c]) for c in SCORE_FIELDS if c in top10.columns}
    info = {"as_of": d, "distributions": dist, "top10": dist_top10,
            "top10_threshold_score_v3": (float(top10["score_v3"].min()) if "score_v3" in top10 and len(top10) else None)}

    prev_days = [x for x in history_days if x < d]
    info["history_days_available"] = len(history_days)
    info["zscore_enabled"] = len(history_days) >= ZSCORE_MIN_HISTORY
    info["zscore_min_history"] = ZSCORE_MIN_HISTORY
    if prev_days:
        pd_day = max(prev_days)
        pp = root / "data" / "ranking_snapshots" / f"RANKSNAP-{pd_day}.parquet"
        if pp.exists():
            prev = load_snapshot(pp)
            delta = {}
            for c in SCORE_FIELDS:
                if c in df.columns and c in prev.columns:
                    m_new = pd.to_numeric(df[c], errors="coerce").mean()
                    m_old = pd.to_numeric(prev[c], errors="coerce").mean()
                    delta[c] = {"prev_as_of": pd_day, "abs_change": float(m_new - m_old),
                                "mean_prev": float(m_old), "mean_new": float(m_new)}
            info["vs_previous"] = delta
            info["vs_previous_as_of"] = pd_day
    info["note"] = ("历史 < %d 个 RANKSNAP → 只记录差异，**不定义统计异常**，不发 z-score 告警"
                    % ZSCORE_MIN_HISTORY) if not info["zscore_enabled"] else "已启用滚动 z-score"
    return info, alerts


def top10_concentration(root: Path, as_of: str) -> tuple[dict, list[dict]]:
    """Top-10 集中度与流动性（块 5）。只描述，不给交易结论。"""
    d = _norm_date(as_of)
    alerts: list[dict] = []
    p = root / "data" / "ranking_snapshots" / f"RANKSNAP-{d}.parquet"
    if not p.exists():
        return {"as_of": d, "available": False}, alerts
    df = load_snapshot(p)
    el = df[df["eligible_asof"].astype(bool)]
    top10 = el.nsmallest(10, "rank")
    codes = top10["ts_code"].astype(str).tolist()
    tags = load_universe_tags(root)
    ind = load_industry(root, d, el["ts_code"].astype(str).tolist())

    t_tags: list[str] = []
    for c in codes:
        t_tags.extend(tags.get(c, []))
    tag_counts = _value_counts(t_tags) if t_tags else {}
    ind_counts = _value_counts([ind.get(c, "未找到") for c in codes])
    pool_ind_counts = _value_counts([ind.get(c, "未找到") for c in el["ts_code"].astype(str)])

    info: dict[str, Any] = {
        "as_of": d, "available": True, "top10_codes": codes,
        "theme_tag_counts": tag_counts, "theme_tag_hhi": hhi(tag_counts) if tag_counts else None,
        "industry_counts": ind_counts, "industry_hhi": hhi(ind_counts),
        "pool_industry_hhi": hhi(pool_ind_counts),
        "industry_source": "panel_long.industry",
        "industry_flag": "INDUSTRY_NON_PIT",
    }
    mkt = load_market_snapshot(root, d, codes)
    pmkt = load_market_snapshot(root, d, el["ts_code"].astype(str).tolist())
    mkt_i = mkt.set_index("ts_code") if len(mkt) else None
    info["market_data_source"] = "panel_all_a.parquet"

    def _stat(series: pd.Series) -> dict | None:
        v = pd.to_numeric(series, errors="coerce").dropna()
        if v.empty:
            return None
        return {"mean": float(v.mean()), "median": float(v.median()),
                "min": float(v.min()), "max": float(v.max()), "n": int(v.size)}

    if mkt_i is not None:
        for c, label in (("circ_mv", "circ_mv_wan"), ("amount", "amount_qian")):
            if c in mkt_i.columns:
                st = _stat(mkt_i.loc[[x for x in codes if x in mkt_i.index], c])
                if st:
                    info[f"top10_{label}"] = st
    if "amount_20d_avg" in top10.columns:
        st = _stat(top10["amount_20d_avg"])
        if st:
            info["top10_amount_20d_avg_yuan"] = st
    if "amount_20d_avg" in top10.columns:
        low = top10[pd.to_numeric(top10["amount_20d_avg"], errors="coerce") < LIQUIDITY_THRESHOLD_YUAN]
        info["top10_below_liquidity_threshold_n"] = int(len(low))
        info["top10_below_liquidity_codes"] = low["ts_code"].astype(str).tolist()
        info["liquidity_threshold_yuan"] = LIQUIDITY_THRESHOLD_YUAN
    if len(pmkt) and "circ_mv" in pmkt.columns:
        pv = pd.to_numeric(pmkt["circ_mv"], errors="coerce").dropna()
        tv = pd.to_numeric(
            pmkt[pmkt["ts_code"].isin(codes)]["circ_mv"], errors="coerce").dropna()
        info["pool_circ_mv_median_wan"] = float(pv.median()) if len(pv) else None
        info["top10_circ_mv_median_wan"] = float(tv.median()) if len(tv) else None
        info["top10_vs_pool_circ_mv_median_ratio"] = (
            float(tv.median() / pv.median()) if len(pv) and pv.median() else None)
    if len(pmkt) and "amount" in pmkt.columns:
        info["pool_amount_median_qian"] = float(
            pd.to_numeric(pmkt["amount"], errors="coerce").median())
        info["top10_amount_median_qian"] = float(
            pd.to_numeric(pmkt[pmkt["ts_code"].isin(codes)]["amount"], errors="coerce").median())
    info["descriptive_only"] = "只描述，禁止给出应买/卖/减仓/加仓结论"
    return info, alerts


def t1_tradability(root: Path, as_of: str, trade_days: Sequence[str]) -> tuple[dict, list[dict]]:
    """T+1 可交易性观察（块 6）。不含收益/胜率/回测。"""
    d = _norm_date(as_of)
    alerts: list[dict] = []
    p = root / "data" / "ranking_snapshots" / f"RANKSNAP-{d}.parquet"
    if not p.exists():
        return {"as_of": d, "available": False, "status": "PENDING_T1_DATA"}, alerts
    nxt = [t for t in trade_days if t > d]
    if not nxt:
        alerts.append(make_alert(
            d, "INFO", "T1_TRADABILITY_PENDING",
            "T+1 行情尚未落库 → PENDING_T1_DATA（非失败）",
            {"as_of": d, "latest_trade_day": trade_days[-1] if trade_days else None},
            "下一个交易日行情落库后再看"))
        return {"as_of": d, "status": "PENDING_T1_DATA",
                "latest_trade_day": trade_days[-1] if trade_days else None}, alerts

    t1 = nxt[0]
    df = load_snapshot(p)
    el = df[df["eligible_asof"].astype(bool)]
    top10 = el.nsmallest(10, "rank")
    codes = top10["ts_code"].astype(str).tolist()
    panel_p = root / "data" / "all_a" / "panel_all_a.parquet"
    if not panel_p.exists():
        return {"as_of": d, "status": "PENDING_T1_DATA", "reason": "panel_all_a 缺失"}, alerts
    px = pd.read_parquet(panel_p, columns=["ts_code", "trade_date", "open", "pre_close", "close"])
    px = px[px["trade_date"].astype(str).isin([d, t1]) & px["ts_code"].isin(codes)]

    def limit_pct(code: str) -> float:
        c = str(code)
        if c[:3] in ("300", "301") or c[:3] in ("688", "689"):
            return 0.20
        if c[0] in ("8", "4") or c.startswith("92"):
            return 0.30
        return 0.10

    rows = []
    for c in codes:
        sub = px[px["ts_code"] == c].copy()
        sub["_d"] = sub["trade_date"].astype(str)
        sub = sub.set_index("_d")
        has_t1 = t1 in sub.index
        if not has_t1:
            rows.append({"ts_code": c, "has_t1_row": False, "buyable": None, "reason": "NO_T1_ROW(停牌/退市?)"})
            continue
        o = float(sub.at[t1, "open"])
        pc = float(sub.at[t1, "pre_close"])
        lim = limit_pct(c)
        one_word_lu = (pc > 0) and (o >= pc * (1 + lim) * 0.995)
        rows.append({"ts_code": c, "has_t1_row": True, "t1_open": o, "t1_pre_close": pc,
                     "one_word_limitup": bool(one_word_lu), "buyable": bool(not one_word_lu),
                     "limit_rule": lim})
    n_ok = sum(1 for r in rows if r.get("buyable"))
    info = {"as_of": d, "status": "OBSERVED", "t1_date": t1, "n_top10": len(codes),
            "n_t1_has_row": sum(1 for r in rows if r["has_t1_row"]),
            "n_buyable": n_ok, "expected_fill_rate": n_ok / len(codes) if codes else None,
            "rows": rows,
            "limit_rule_note": "300/301/688/689→20%；8x/4x/920x→30%；其余 10%；容差 0.995",
            "excluded": "本块不生成收益、胜率、回测或排名绩效"}
    return info, alerts


def version_drift(root: Path, history_days: Sequence[str], as_of: str,
                  dist_now: Mapping[str, Any] | None = None) -> tuple[dict, list[dict]]:
    """版本与输入漂移（块 7）。hash 变化只标记，不自动判错。"""
    d = _norm_date(as_of)
    alerts: list[dict] = []
    rows = read_chain_file(root, "ranking")
    rows = sorted(rows, key=lambda r: str(r.get("as_of")))
    keys = ("input_data_hash", "factor_data_hash", "config_hash", "code_hash")
    changes: list[dict] = []
    for k in keys:
        seq = [(str(r.get("as_of")), r.get(k)) for r in rows if r.get(k)]
        if not seq:
            continue
        base = seq[0][1]
        for day, val in seq[1:]:
            if val != base:
                changes.append({"field": k, "old": base, "new": val, "first_changed_as_of": day})
                base = val
    info = {"as_of": d, "n_chain_entries": len(rows), "hash_fields": list(keys),
            "changes": changes, "current_hashes": source_hashes(root)}
    for ch in changes:
        alerts.append(make_alert(
            d, "WARN", "VERSION_CHANGED",
            f"{ch['field']} 于 {ch['first_changed_as_of']} 发生变化",
            ch, "人工确认是否为预期改动；**本监控不自动判错**"))
    if changes and dist_now:
        alerts.append(make_alert(
            d, "WARN", "VERSION_AND_DISTRIBUTION_CHANGE",
            f"检测到 {len(changes)} 项版本 hash 变化，且同日存在分数分布记录 → 需人工解释",
            {"changes": changes, "score_distributions": dist_now},
            "对比变化前后分布；不要自动归因"))
    return info, alerts


def evidence_milestones(root: Path, as_of: str) -> tuple[dict, list[dict]]:
    """证据状态与禁止信号（块 8）。"""
    d = _norm_date(as_of)
    alerts: list[dict] = []
    rows = read_chain_file(root, "ranking")
    pit_days = sorted({str(r.get("as_of")) for r in rows
                       if str(r.get("evidence_status")) == "PIT_GENERATED"})
    n = len(pit_days)
    info = {
        "as_of": d,
        "pit_evidence_days_accumulated": n,
        "pit_evidence_dates": pit_days,
        "days_to_60": max(0, 60 - n),
        "days_to_120": max(0, 120 - n),
        "days_to_250": max(0, 250 - n),
        "targets": list(PIT_TARGETS),
        "blocked_until_250": n < 250,
        "prohibited_now": [
            "因子发现", "IC / ICIR / 显著性检验", "权重优化", "生产调权",
            "任何『排序 alpha』表述",
        ] if n < 250 else [],
        "rule": "未达 250 日 → 禁止因子发现、IC/ICIR、权重优化与生产调权；只可描述性监控",
    }
    if n < 250:
        alerts.append(make_alert(
            d, "INFO", "PIT_HISTORY_INSUFFICIENT",
            f"PIT 证据仅 {n} 日（<250）→ 只可描述性监控，禁止 alpha 结论",
            {"pit_evidence_days": n, "days_to_250": max(0, 250 - n)},
            "继续每日积累；不要在此阶段做因子/权重研究"))
    bad = [str(r.get("as_of")) for r in rows
           if str(r.get("evidence_status")) not in ("PIT_GENERATED", "")]
    failed = list_failed_markers(root, "RANKSNAP")
    if bad:
        alerts.append(make_alert(
            d, "CRITICAL", "NON_PIT_EVIDENCE_BLOCKED",
            f"ranking 链中存在非 PIT_GENERATED 条目: {bad}",
            {"bad_as_of": bad}, "阻断相关快照的一切研究引用"))
    if failed:
        alerts.append(make_alert(
            d, "CRITICAL", "NON_PIT_EVIDENCE_BLOCKED",
            f"存在 RANKSNAP FAILED 留痕 {len(failed)} 个 → 不得作为输入",
            {"failed": [str(x) for x in failed]},
            "确认失败原因；不得把 FAILED 当证据"))
    return info, alerts


def check_production_unfrozen(root: Path, as_of: str) -> tuple[dict, list[dict]]:
    """检查最新生产打分输出是否**尚未**被冻结（只读，仅提示）。"""
    d = _norm_date(as_of)
    alerts: list[dict] = []
    p = root / "output" / "signal_demo_all.csv"
    if not p.exists():
        return {"as_of": d, "score_output_exists": False}, alerts
    try:
        td = sorted({_norm_date(str(x)) for x in
                     pd.read_csv(p, usecols=["trade_date"])["trade_date"].astype(str).unique()})
    except Exception as exc:
        return {"as_of": d, "score_output_exists": True, "error": f"{type(exc).__name__}: {exc}"}, alerts
    frozen = list_snapshots(root, "RANKSNAP")
    frozen_days = {x for x, _ in frozen}
    info = {"as_of": d, "score_output_exists": True, "score_output_trade_date": td,
            "frozen_rank_days": sorted(frozen_days),
            "unfrozen": [x for x in td if x not in frozen_days]}
    for x in info["unfrozen"]:
        if x >= d:
            alerts.append(make_alert(
                d, "INFO", "PRODUCTION_OUTPUT_UNFROZEN",
                f"生产打分输出（trade_date={x}）尚未冻结为 RANKSNAP",
                {"score_output_trade_date": x, "as_of": d},
                "若为当日新产物 → 按次序运行 scripts/snapshot_ranking.py daily"))
    return info, alerts


# ── 编排 ────────────────────────────────────────────────────────────


def collect(root: Path | str | None = None, as_of: str | None = None) -> dict:
    """只读收集全部监控结果（不写任何文件）。"""
    r = Path(root).resolve() if root is not None else project_root()
    paths = default_paths(r)
    pool_days = list_snapshots(r, "POOLSNAP")
    rank_days = list_snapshots(r, "RANKSNAP")
    if as_of is None:
        if not rank_days:
            raise MonitorError("没有可用 RANKSNAP，无法确定目标日；请指定 --as-of")
        as_of = rank_days[-1][0]
    d = _norm_date(as_of)

    trade_days = load_trade_days(r)
    alerts: list[dict] = []

    chain_pool, a1 = check_chain(r, "pool", d)
    chain_rank, a2 = check_chain(r, "ranking", d)
    pair, a3 = check_pair(r, d, paths)
    lag, a4 = check_lag(r, d, trade_days)
    cs, a5 = check_cross_section(r, d)
    drift, a6 = score_drift(r, d, [x for x, _ in rank_days])
    conc, a7 = top10_concentration(r, d)
    t1, a8 = t1_tradability(r, d, trade_days)
    ver, a9 = version_drift(r, [x for x, _ in rank_days], d, drift.get("distributions"))
    ev, a10 = evidence_milestones(r, d)
    prod, a11 = check_production_unfrozen(r, d)
    for lst in (a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11):
        alerts.extend(lst)

    alerts.append(make_alert(
        d, "INFO", "MONITOR_BASELINE",
        "只读监控完成：未创建/修改/删除/回填任何 POOLSNAP 或 RANKSNAP",
        {"pool_snapshots": len(pool_days), "rank_snapshots": len(rank_days),
         "trade_days_known": len(trade_days)},
        "无"))

    sev = {s: 0 for s in SEVERITIES}
    for a in alerts:
        sev[a["severity"]] = sev.get(a["severity"], 0) + 1

    inputs = {}
    for rel in ("data/pool_snapshots", "data/ranking_snapshots"):
        p = r / rel
        inputs[rel] = {"n_files": len(list(p.glob("*.parquet"))) if p.exists() else 0}
    for rel in ("output/research/pool_pit/chain.jsonl", "output/research/ranking_pit/chain.jsonl",
                "output/signal_demo_all.csv"):
        p = r / rel
        inputs[rel] = {**_fp(p), "md5": _md5(p)} if p.exists() else {"missing": True}

    return {
        "as_of": d,
        "generated_at": _now(),
        "monitor_rule_version": "RANKMON/v1",
        "severity_counts": sev,
        "alerts": sorted(alerts, key=lambda x: (SEVERITIES.index(x["severity"]), x["category"])),
        "chain_pool": chain_pool, "chain_rank": chain_rank,
        "pair": pair, "lag": lag, "cross_section": cs, "score_drift": drift,
        "top10": conc, "t1": t1, "version_drift": ver, "evidence": ev,
        "production_output": prod,
        "inputs": inputs,
        "source_hashes": source_hashes(r),
        "prohibitions": [
            "本监控不回测、不做因子发现、不训练 ML、不推荐个股",
            "未满 250 个 PIT 证据日 → 禁止 IC/ICIR/权重优化/生产调权",
            "本监控不创建/修改/删除/回填 POOLSNAP 与 RANKSNAP",
        ],
        "memory_limit_note": (
            f"score_drift 的 z-score 需 ≥{ZSCORE_MIN_HISTORY} 个 RANKSNAP 历史；"
            f"当前 {drift.get('history_days_available', 0)} 个 → "
            f"{'已启用' if drift.get('zscore_enabled') else '未启用（只记录差异，不定义统计异常）'}"
        ),
    }


def render_markdown(rep: Mapping[str, Any]) -> str:
    d = rep["as_of"]
    sev = rep["severity_counts"]
    L: list[str] = []
    add = L.append
    add(f"# RANKMON-{d} · PIT Ranking Snapshot 健康监控")
    add("")
    add(f"> 只读监控 · 生成于 `{rep['generated_at']}` · 规则版本 `{rep['monitor_rule_version']}`")
    add("> **本报告不创建/修改/删除/回填任何 POOLSNAP 或 RANKSNAP；不回测、不做因子发现、不推荐个股。**")
    add("")
    add(f"**Alerts**: CRITICAL **{sev.get('CRITICAL', 0)}** | WARN **{sev.get('WARN', 0)}** | "
        f"INFO **{sev.get('INFO', 0)}**")
    add("")
    ev = rep["evidence"]
    add("## 0. PIT 证据计数（唯一合法排序证据）")
    add("")
    add("```")
    add(f"PIT evidence days accumulated = {ev['pit_evidence_days_accumulated']}")
    add(f"days to 60  = {ev['days_to_60']}")
    add(f"days to 120 = {ev['days_to_120']}")
    add(f"days to 250 = {ev['days_to_250']}")
    add("```")
    add("")
    add("> **未达 250 日 → 禁止因子发现、IC/ICIR、权重优化与生产调权。** 只可描述性监控。")
    add("")

    add("## 1. 证据链完整性")
    add("")
    add(f"- POOLSNAP 链：`{rep['chain_pool']['n_entries']}` 条，问题 `{rep['chain_pool']['n_issues']}` 项")
    add(f"- RANKSNAP 链：`{rep['chain_rank']['n_entries']}` 条，问题 `{rep['chain_rank']['n_issues']}` 项")
    p = rep["pair"]
    add(f"- POOLSNAP 存在：`{p.get('pool_snapshot_exists')}` / RANKSNAP 存在：`{p.get('rank_snapshot_exists')}`")
    if p.get("pool_roster_hash"):
        add(f"- roster_hash 三方一致：pool=`{p.get('pool_roster_hash')}`")
        add(f"  rank=`{p.get('rank_roster_hash')}` rank.pool_ref=`{p.get('rank_pool_roster_hash')}` "
            f"重算=`{p.get('recomputed_roster_hash')}`")
        add(f"- 成员集一致：`{p.get('members_equal')}`（pool {p.get('pool_members')} / rank {p.get('rank_rows')}）")
        add(f"- evidence_status：`{p.get('evidence_status')}`")
    add("")

    add("## 2. 时点与生成延迟")
    add("")
    lag = rep["lag"]
    if lag.get("saved_at"):
        add(f"- as_of `{lag['as_of']}` → saved_at `{lag['saved_at']}`（生成日 `{lag.get('generated_on')}`）")
        add(f"- **日历年差 = {lag.get('generated_lag_days_calendar')}**；"
            f"**跨过交易日 = {lag.get('trading_day_lag')}**")
        add("- 分级：0 正常 / 1 WARN / >1 CRITICAL（按日历年差）；"
            "若跨过交易日为 0 → 另发 INFO 说明全落在非交易日，**非生产失败**")
    else:
        add("- 未在 ranking 链中找到该日记录")
    add("")

    add("## 3. 截面完整性")
    add("")
    cs = rep["cross_section"]
    if cs.get("available"):
        add(f"- 总行数 `{cs['n_rows']}` / eligible `{cs['n_eligible']}` / ranked `{cs['n_ranked']}`")
        add(f"- `score_primary_col` = `{cs.get('score_primary_col')}`（期望 `{cs.get('primary_score_col_expected')}`）")
        add(f"- 关键列缺失率：`{cs.get('missing_rate')}`")
        add(f"- 未接入模块列（必须 null）：`{cs.get('null_module_columns')}`")
        add(f"- `module_status` = `{cs.get('module_status')}`")
        add(f"- `action_status` = `{cs.get('action_status')}`")
    else:
        add("- 快照不可用")
    add("")

    add("## 4. 分数与组件漂移")
    add("")
    sd = rep["score_drift"]
    add(f"- 历史快照数 `{sd.get('history_days_available')}`；z-score "
        f"{'**已启用**' if sd.get('zscore_enabled') else '**未启用**'}（门槛 {sd.get('zscore_min_history')}）")
    add(f"- Top-10 `score_v3` 入选阈值 = `{sd.get('top10_threshold_score_v3')}`")
    add("")
    add("| 字段 | count | 缺失率 | min | P25 | 中位 | P75 | max | mean | std |")
    add("|---|---|---|---|---|---|---|---|---|---|")
    for c, s in (sd.get("distributions") or {}).items():
        if not s.get("count"):
            continue
        add(f"| `{c}` | {s['count']} | {s.get('missing_rate')} | {s['min']:.4f} | {s['p25']:.4f} | "
            f"{s['median']:.4f} | {s['p75']:.4f} | {s['max']:.4f} | {s['mean']:.4f} | "
            f"{(s.get('std') or float('nan')):.4f} |")
    add("")
    if sd.get("vs_previous"):
        add(f"与上一快照（`{sd.get('vs_previous_as_of')}`）的均值变化：")
        add("")
        add("| 字段 | 绝对变化 | 旧均值 | 新均值 |")
        add("|---|---|---|---|")
        for c, v in sd["vs_previous"].items():
            add(f"| `{c}` | {v['abs_change']:+.6f} | {v['mean_prev']:.6f} | {v['mean_new']:.6f} |")
    else:
        add("- 无上一快照可比（首个）")
    add("")
    add(f"> {sd.get('note')}")
    add("")

    add("## 5. Top-10 集中度与流动性（只描述）")
    add("")
    tc = rep["top10"]
    if tc.get("available"):
        add(f"- Top-10：`{tc['top10_codes']}`")
        add(f"- 主题标签频次：`{tc.get('theme_tag_counts')}`（HHI `{tc.get('theme_tag_hhi')}`）")
        add(f"- 行业频次：`{tc.get('industry_counts')}`（HHI `{tc.get('industry_hhi')}`；"
            f"全池 HHI `{tc.get('pool_industry_hhi')}`）")
        add(f"- 行业口径：`{tc.get('industry_source')}`（**`{tc.get('industry_flag')}`**）")
        for k in ("top10_circ_mv_wan", "top10_amount_qian", "top10_amount_20d_avg_yuan"):
            if k in tc:
                v = tc[k]
                add(f"- {k}：均值 `{v['mean']:.2f}` / 中位 `{v['median']:.2f}` / 最小 `{v['min']:.2f}`")
        add(f"- 低于 5,000 万 `amount_20d_avg` 的只数：**{tc.get('top10_below_liquidity_threshold_n')}**")
        add(f"- 与全池比较（流通市值中位比）：`{tc.get('top10_vs_pool_circ_mv_median_ratio')}`")
        add("")
        add(f"> {tc.get('descriptive_only')}")
    add("")

    add("## 6. T+1 可交易性观察")
    add("")
    t1 = rep["t1"]
    add(f"- 状态：**`{t1.get('status')}`**")
    if t1.get("status") == "PENDING_T1_DATA":
        add(f"- 最新交易日 `{t1.get('latest_trade_day')}` → T+1 行情尚未落库，"
            f"**PENDING_T1_DATA 不是失败**")
    elif t1.get("status") == "OBSERVED":
        add(f"- T+1 日 `{t1.get('t1_date')}`；有行情 `{t1.get('n_t1_has_row')}/{t1.get('n_top10')}`；"
            f"可买入 `{t1.get('n_buyable')}`；预计可成交率 `{t1.get('expected_fill_rate')}`")
        add(f"- 涨跌停规则：{t1.get('limit_rule_note')}")
        add(f"- 说明：{t1.get('excluded')}")
    add("")

    add("## 7. 版本与输入漂移")
    add("")
    vd = rep["version_drift"]
    add(f"- 链条目 `{vd.get('n_chain_entries')}`；当前 hash：`{vd.get('current_hashes')}`")
    if vd.get("changes"):
        add("")
        add("| 字段 | 旧值 | 新值 | 首次变化日 |")
        add("|---|---|---|---|")
        for ch in vd["changes"]:
            add(f"| `{ch['field']}` | `{ch['old']}` | `{ch['new']}` | {ch['first_changed_as_of']} |")
        add("")
        add("> hash 变化**默认只标记 `VERSION_CHANGED`，不自动判错**。")
    else:
        add("- 无 hash 变化")
    add("")

    add("## 8. 证据状态与禁止信号")
    add("")
    add(f"- 只允许 `evidence_status = PIT_GENERATED`；当前 `{p.get('evidence_status')}`")
    add(f"- 生产输出未冻结日：`{rep.get('production_output', {}).get('unfrozen')}`")
    add("")
    add("**禁止事项（当前阶段）**：")
    for x in ev.get("prohibited_now") or []:
        add(f"- ❌ {x}")
    if not ev.get("prohibited_now"):
        add("- （已达 250 日）")
    add("")

    add("## 9. Alerts")
    add("")
    add("| severity | category | message | suggested_manual_check |")
    add("|---|---|---|---|")
    for a in rep["alerts"]:
        add(f"| **{a['severity']}** | `{a['category']}` | {a['message']} | {a['suggested_manual_check']} |")
    add("")
    add("## 10. 只读声明")
    add("")
    for x in rep["prohibitions"]:
        add(f"- {x}")
    add(f"- 记忆限制：{rep['memory_limit_note']}")
    add("")
    add("---")
    add("")
    add(f"*输入只读清单与哈希见 `RANKMON-{d}.json` 与 `manifest.json`。*")
    add("")
    return "\n".join(L)


# ── 写入（唯一目录、append-only） ───────────────────────────────────


def write_report(rep: Mapping[str, Any], paths: MonitorPaths) -> dict:
    """写日报（拒绝覆盖同日）。同时追加 summary / alerts；刷新 manifest。"""
    d = rep["as_of"]
    md, js = paths.report_md(d), paths.report_json(d)
    if md.exists() or js.exists():
        raise ReportExists(f"同日监控报告已存在，禁止覆盖: {md if md.exists() else js}")
    paths.daily_dir.mkdir(parents=True, exist_ok=True)
    md.write_text(render_markdown(rep), encoding="utf-8")
    js.write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    # summary.csv（append-only，按 as_of 去重）
    row = {
        "as_of": d,
        "generated_at": rep["generated_at"],
        "n_alerts_critical": rep["severity_counts"].get("CRITICAL", 0),
        "n_alerts_warn": rep["severity_counts"].get("WARN", 0),
        "n_alerts_info": rep["severity_counts"].get("INFO", 0),
        "pool_snapshot_exists": rep["pair"].get("pool_snapshot_exists"),
        "rank_snapshot_exists": rep["pair"].get("rank_snapshot_exists"),
        "members_equal": rep["pair"].get("members_equal"),
        "roster_hash": rep["pair"].get("pool_roster_hash"),
        "n_rows": rep["cross_section"].get("n_rows"),
        "n_eligible": rep["cross_section"].get("n_eligible"),
        "n_ranked": rep["cross_section"].get("n_ranked"),
        "generated_lag_days_calendar": rep["lag"].get("generated_lag_days_calendar"),
        "trading_day_lag": rep["lag"].get("trading_day_lag"),
        "evidence_status": ",".join(rep["pair"].get("evidence_status") or []),
        "pit_evidence_days": rep["evidence"].get("pit_evidence_days_accumulated"),
        "days_to_250": rep["evidence"].get("days_to_250"),
        "t1_status": rep["t1"].get("status"),
        "chain_pool_issues": rep["chain_pool"].get("n_issues"),
        "chain_rank_issues": rep["chain_rank"].get("n_issues"),
    }
    if paths.summary.exists():
        cur = pd.read_csv(paths.summary)
        if str(d) in set(cur["as_of"].astype(str)):
            raise ReportExists(f"summary.csv 已含 as_of={d}（append-only，不重复写）")
        cur = pd.concat([cur, pd.DataFrame([row])], ignore_index=True)
    else:
        cur = pd.DataFrame([row])
    cur.to_csv(paths.summary, index=False)

    with open(paths.alerts, "a", encoding="utf-8") as fh:
        for a in rep["alerts"]:
            fh.write(json.dumps(a, ensure_ascii=False, sort_keys=True) + "\n")

    ensure_readme(paths)
    write_manifest(paths, rep)
    return {"report_md": str(md), "report_json": str(js),
            "summary": str(paths.summary), "alerts": str(paths.alerts)}


README_BODY = """# PIT Ranking Snapshot 只读健康监控层

**唯一写入目录**：`output/research/ranking_pit_monitor/`（按日期 append-only）

## 产物

| 路径 | 说明 |
|---|---|
| `daily/RANKMON-YYYYMMDD.md` | 人类可读日报（**禁止覆盖历史**） |
| `daily/RANKMON-YYYYMMDD.json` | 同日机器可读报告 |
| `summary.csv` | 逐日一行汇总（append-only） |
| `alerts.jsonl` | 逐条 alert（append-only） |
| `manifest.json` | 输入 hash / 行数 / 日期 / 记忆限制 |
| `README.md` | 本文件 |

## 运行

```bash
cd "/Users/kaka/stock 0518/adaptive_factor_search"
/Users/kaka/miniconda3/bin/python3 scripts/monitor_ranking_pit.py daily
/Users/kaka/miniconda3/bin/python3 scripts/monitor_ranking_pit.py daily --as-of YYYYMMDD
/Users/kaka/miniconda3/bin/python3 scripts/monitor_ranking_pit.py validate
/Users/kaka/miniconda3/bin/python3 scripts/monitor_ranking_pit.py status
```

## 铁律

- **只读**。不创建 / 修改 / 删除 / 回填 POOLSNAP 与 RANKSNAP，不碰两条 `chain.jsonl`。
- 不回测、不做因子发现、不训练 ML、不做收益优化、不推荐个股。
- 不编辑任何 cron / launchd / systemd / shell profile。
- 同日日报已存在 → **拒绝覆盖**。
- 引用日无快照 → 输出报告 + CRITICAL alert，**但不创建也不修复** RANKSNAP。

## 关键口径

| 项 | 规则 |
|---|---|
| 生成延迟分级 | 日历年差：0 正常 / 1 WARN / >1 CRITICAL；跨过交易日=0 时另发 INFO 说明全落在非交易日 |
| 交易日判定 | 来自 `data/all_a/panel_long.parquet` 的 `date`；**不用系统运行日替代行情 as_of** |
| z-score | 历史 < 20 个 RANKSNAP → **只记录差异，不定义统计异常** |
| 未接入模块 | `serenity/crowding/regime/action/inertia/drawdown` 必须为 `null`；出现非空只发 `MODULE_STATE_CHANGED`，**不解释、不使用** |
| hash 变化 | 只标记 `VERSION_CHANGED`，**不自动判为错误**；伴随分布变化时标 `VERSION_AND_DISTRIBUTION_CHANGE` 等人工解释 |
| 证据状态 | 只允许 `PIT_GENERATED`；`NON_PIT_CONFLICTING_HISTORY` / FAILED 混入 → **CRITICAL** |
| PIT 计数 | `PIT evidence days accumulated = N`；`days to 60/120/250 = max(0, target−N)`；**未达 250 日禁止 alpha 研究** |

## Alert 契约

```json
{"alert_id": "...", "as_of": "YYYYMMDD", "severity": "INFO|WARN|CRITICAL",
 "category": "...", "message": "...", "evidence": {...},
 "suggested_manual_check": "...", "created_at": "..."}
```
"""


def ensure_readme(paths: MonitorPaths) -> None:
    if paths.readme.exists():
        return
    paths.out_dir.mkdir(parents=True, exist_ok=True)
    paths.readme.write_text(README_BODY, encoding="utf-8")


def write_manifest(paths: MonitorPaths, rep: Mapping[str, Any]) -> None:
    paths.out_dir.mkdir(parents=True, exist_ok=True)
    prev = {}
    if paths.manifest.exists():
        try:
            prev = json.loads(paths.manifest.read_text(encoding="utf-8"))
        except Exception:
            prev = {}
    days = sorted(prev.get("monitored_days", []))
    if rep["as_of"] not in days:
        days.append(rep["as_of"])
    payload = {
        "monitor": "ranking_pit_monitor",
        "rule_version": rep["monitor_rule_version"],
        "out_dir": "output/research/ranking_pit_monitor",
        "write_scope": "ONLY output/research/ranking_pit_monitor/",
        "monitored_days": sorted(days),
        "n_monitored_days": len(days),
        "latest_as_of": rep["as_of"],
        "generated_at": rep["generated_at"],
        "inputs": rep["inputs"],
        "source_hashes": rep["source_hashes"],
        "memory_limits": {
            "zscore_min_history": ZSCORE_MIN_HISTORY,
            "zscore_enabled": bool(rep["score_drift"].get("zscore_enabled")),
            "history_days_available": rep["score_drift"].get("history_days_available"),
            "lag_semantics": "日历年差分级；另记 trading_day_lag 区分非交易日",
        },
        "evidence": {k: rep["evidence"][k] for k in
                     ("pit_evidence_days_accumulated", "days_to_60", "days_to_120", "days_to_250")
                     if k in rep["evidence"]},
        "prohibitions": rep["prohibitions"],
        "alert_categories_supported": list(ALERT_CATEGORIES),
        "read_only_inputs_allowlist": list(ALLOWED_INPUTS),
        "reproduce": f"python scripts/monitor_ranking_pit.py daily --as-of {rep['as_of']}",
        "note": "本 manifest 由监控自身维护；不覆盖历史日报。",
    }
    paths.manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


# ── 只读命令 ────────────────────────────────────────────────────────


def validate_only(root: Path | str | None = None) -> dict:
    """只读校验：文件存在性 / 链一致性 / 日期与 hash 配对。**无任何写入**。"""
    r = Path(root).resolve() if root is not None else project_root()
    issues: list[str] = []
    pool_days = [x for x, _ in list_snapshots(r, "POOLSNAP")]
    rank_days = [x for x, _ in list_snapshots(r, "RANKSNAP")]
    for d in rank_days:
        if d not in pool_days:
            issues.append(f"RANKSNAP-{d} 无对应 POOLSNAP")
        pp = r / "data" / "pool_snapshots" / f"POOLSNAP-{d}.parquet"
        rp = r / "data" / "ranking_snapshots" / f"RANKSNAP-{d}.parquet"
        if pp.exists() and rp.exists():
            a = load_snapshot(pp)
            b = load_snapshot(rp)
            if set(a["ts_code"].astype(str)) != set(b["ts_code"].astype(str)):
                issues.append(f"{d} 成员集不一致")
            if str(a["roster_hash"].astype(str).iloc[0]) != str(b["roster_hash"].astype(str).iloc[0]):
                issues.append(f"{d} roster_hash 不一致")
    cp = read_chain_file(r, "pool")
    cr = read_chain_file(r, "ranking")
    for which, rows in (("pool", cp), ("ranking", cr)):
        ids = [str(x.get("snapshot_id")) for x in rows]
        if len(ids) != len(set(ids)):
            issues.append(f"{which} chain 有重复 snapshot_id")
        for x in rows:
            fp = Path(str(x.get("path", "")))
            if not fp.exists():
                issues.append(f"{which} chain 引用缺失文件 {fp}")
            elif x.get("file_md5") and _md5(fp) != x["file_md5"]:
                issues.append(f"{which} chain {x.get('snapshot_id')} file_md5 不一致")
    return {"ok": not issues, "issues": issues,
            "n_pool_snapshots": len(pool_days), "n_rank_snapshots": len(rank_days),
            "pool_chain_entries": len(cp), "rank_chain_entries": len(cr),
            "wrote_anything": False}


def status(root: Path | str | None = None) -> dict:
    """只读状态汇总。"""
    r = Path(root).resolve() if root is not None else project_root()
    paths = default_paths(r)
    rank_days = [x for x, _ in list_snapshots(r, "RANKSNAP")]
    pool_days = [x for x, _ in list_snapshots(r, "POOLSNAP")]
    ev = evidence_milestones(r, rank_days[-1] if rank_days else "19700101")[0]
    alerts: list[dict] = []
    if paths.alerts.exists():
        alerts = _read_jsonl(paths.alerts)
    unresolved = {}
    for sev in SEVERITIES:
        unresolved[sev] = sum(1 for a in alerts
                              if a.get("severity") == sev and a.get("as_of") in set(rank_days))
    monitored = []
    if paths.summary.exists():
        monitored = sorted(pd.read_csv(paths.summary)["as_of"].astype(str).tolist())
    return {
        "latest_pool_snapshot": pool_days[-1] if pool_days else None,
        "latest_rank_snapshot": rank_days[-1] if rank_days else None,
        "n_pool_snapshots": len(pool_days),
        "n_rank_snapshots": len(rank_days),
        "pool_chain_entries": len(read_chain_file(r, "pool")),
        "rank_chain_entries": len(read_chain_file(r, "ranking")),
        "pit_evidence_days": ev["pit_evidence_days_accumulated"],
        "days_to_60": ev["days_to_60"], "days_to_120": ev["days_to_120"], "days_to_250": ev["days_to_250"],
        "blocked_until_250": ev["blocked_until_250"],
        "monitored_days": monitored,
        "n_monitored_days": len(monitored),
        "unresolved_alerts_for_live_days": unresolved,
        "alert_history_total": len(alerts),
        "failed_markers": [str(p) for p in (list_failed_markers(r, "POOLSNAP")
                                            + list_failed_markers(r, "RANKSNAP"))],
        "out_dir": str(paths.out_dir),
        "chain_pool": str(r / "output" / "research" / "pool_pit" / "chain.jsonl"),
        "chain_rank": str(r / "output" / "research" / "ranking_pit" / "chain.jsonl"),
    }
