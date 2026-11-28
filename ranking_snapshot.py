# -*- coding: utf-8 -*-
"""PIT Ranking Snapshot 基础设施（排序证据治理第 1 批）。

目标
----
把「未来可接受的排序证据」限定为一种东西：

> 在信号日 **T 当时真实生成、可复现、绑定同日 PIT 池快照**、
> 且带输入 / 代码 / hash 证据的 **Ranking Snapshot**。

落盘
----
| 用途 | 路径 |
|---|---|
| 权威快照 | `data/ranking_snapshots/RANKSNAP-YYYYMMDD.parquet` |
| 审计链 | `output/research/ranking_pit/chain.jsonl` |
| 人类可读日志 | `output/research/ranking_pit/CHANGELOG.md` |

铁律
----
1. **只读生产**：本模块只**读** `output/signal_demo_all.csv`（由生产入口 `signal_demo.py` 生成）
   与 `data/pool_snapshots/POOLSNAP-*.parquet`，**绝不回写**。
2. **不重实现打分**：绝不重写 / 简化 / 近似 `score_v4`。缺字段就报错退出，**不填 0、不伪造**。
3. **不可变**：同日快照或 `.FAILED` 已存在 → 报错；禁止覆盖 / 补写 / 回填。
4. **失败可见**：任何异常落 `RANKSNAP-YYYYMMDD.FAILED`（含真实错误类别/信息/时间/输入 hash），
   不泄露 token/secret。
5. **null 不是 0**：未接入的模块（serenity / crowding / regime / action）一律 `null` +
   `module_status` / `action_status` 标注，**不得用 0 代替**。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date as _date
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd

# ── 常量 ────────────────────────────────────────────────────────────

RULE_VERSION = "RANKSNAP/v1"
SNAPSHOT_ID_PREFIX = "RANKSNAP-"
SNAPSHOT_SUFFIX = ".parquet"
FAILED_SUFFIX = ".FAILED"

#: 排序规则（写入 `rule_version` 说明，便于审计）
RANK_ORDER_RULE = "score_primary desc, tie-break ts_code asc, method=sort-stable"
RANK_SCOPE_RULE = "only eligible_asof==True rows receive rank 1..N (unique & contiguous)"

#: 证据状态：唯一可接受的取值。
EVIDENCE_STATUS_PIT = "PIT_GENERATED"

#: 未接入模块的状态（**不得用 0 代替 null**）
MODULE_STATUS = {
    "serenity": "NOT_INSTALLED",          # serenity_layer.py 存在，但无按日落盘产物 → 不接入
    "crowding": "NOT_INSTALLED",
    "regime": "NOT_AVAILABLE_READONLY",   # set_market_stance 需重跑上游管线
    "inertia_penalty": "NOT_EXPOSED",     # 惩罚在 blend 内部施加，未回写到产物列
    "drawdown_penalty": "NOT_EXPOSED",
}
ACTION_STATUS = "NOT_AVAILABLE"           # 项目 B 无 action_guide 可调用入口

#: 流动性留痕门槛（与 PIT 池治理 D8 一致）：5000 万元
LIQUIDITY_THRESHOLD_YUAN = 50_000_000.0
AMOUNT_LOOKBACK_DAYS = 20

#: 生产打分产物（只读消费）与生产入口（仅用于报错时提示）。
SCORE_OUTPUT_PATH = "output/signal_demo_all.csv"
PRODUCTION_ENTRY = "signal_demo.py"
INPUT_DATA_PATH = "data/input_data_with_factors.csv"
FACTOR_DATA_PATH = "data/all_a/panel_long.parquet"
CODE_FILES = ("signal_demo.py", "scoring_v4.py", "scoring_v3.py", "scoring_config.py", "scoring_common.py")

#: 快照契约列（顺序即落盘顺序）。
SNAPSHOT_COLUMNS: tuple[str, ...] = (
    "as_of", "snapshot_id", "pool_snapshot_id", "pool_roster_hash", "pool_membership_confidence",
    "ts_code", "name", "rank", "score_primary", "score_primary_col",
    "score_v4", "score_v3", "launch", "reversal", "volume_rhythm", "factor",
    "inertia_penalty", "drawdown_penalty", "serenity_score", "crowding_score", "regime_label",
    "action", "action_reason_codes",
    "eligible_asof", "liquid_enough", "amount_20d_avg", "close",
    "input_data_hash", "factor_data_hash", "config_hash", "code_hash", "roster_hash",
    "prev_snapshot_id", "prev_roster_hash", "saved_at", "rule_version", "evidence_status",
    # 审计元数据
    "module_status", "action_status", "rank_order_rule",
)

#: 必须非空（完整性校验）的列。
NONNULL_COLUMNS: tuple[str, ...] = (
    "as_of", "snapshot_id", "pool_snapshot_id", "pool_roster_hash", "ts_code", "name",
    "score_primary", "score_primary_col", "score_v4", "score_v3", "eligible_asof", "close",
    "input_data_hash", "factor_data_hash", "config_hash", "code_hash", "roster_hash",
    "saved_at", "rule_version", "evidence_status", "module_status", "action_status",
)

#: 生产打分产物里必须存在的列（缺任一 → 失败，绝不伪造）。
REQUIRED_SCORE_COLS: tuple[str, ...] = (
    "trade_date", "ts_code", "name", "close",
    "score_v4", "score_v3", "score_v3_launch", "score_v3_reversal", "score_v3_rhythm",
    "score_v2_factor", "score_eligible_new",
)


class RankingSnapshotError(RuntimeError):
    """RANKSNAP 基础设施基类错误。"""


class SnapshotAlreadyExists(RankingSnapshotError):
    """同日快照或 .FAILED 已存在 —— 禁止覆盖/补写/回填。"""


class PoolSnapshotMissing(RankingSnapshotError):
    """同日 POOLSNAP 缺失或无效。"""


class PoolRosterMismatch(RankingSnapshotError):
    """RANKSNAP 成员与 POOLSNAP 不一致。"""


class ScoreOutputUnavailable(RankingSnapshotError):
    """生产打分产物缺失 / 陈旧 / 缺字段 —— 无真实全截面 score_v4。"""


class NotATradingDay(RankingSnapshotError):
    """目标日不是交易日（数据未更新）。"""


class ChainIntegrityError(RankingSnapshotError):
    """链式清单损坏或与快照不一致。"""


# ── 路径 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class RankPaths:
    root: Path
    snapshot_dir: Path
    chain_path: Path
    changelog_path: Path
    pool_snapshot_dir: Path

    def snapshot_file(self, as_of: str) -> Path:
        return self.snapshot_dir / f"{SNAPSHOT_ID_PREFIX}{_norm_date(as_of)}{SNAPSHOT_SUFFIX}"

    def failed_file(self, as_of: str) -> Path:
        return self.snapshot_dir / f"{SNAPSHOT_ID_PREFIX}{_norm_date(as_of)}{FAILED_SUFFIX}"

    def pool_file(self, as_of: str) -> Path:
        return self.pool_snapshot_dir / f"POOLSNAP-{_norm_date(as_of)}.parquet"


def project_root() -> Path:
    return Path(__file__).resolve().parent


def default_paths(root: Path | str | None = None) -> RankPaths:
    r = Path(root).resolve() if root is not None else project_root()
    return RankPaths(
        root=r,
        snapshot_dir=r / "data" / "ranking_snapshots",
        chain_path=r / "output" / "research" / "ranking_pit" / "chain.jsonl",
        changelog_path=r / "output" / "research" / "ranking_pit" / "CHANGELOG.md",
        pool_snapshot_dir=r / "data" / "pool_snapshots",
    )


# ── 小工具 ──────────────────────────────────────────────────────────


def _norm_date(v: Any) -> str:
    if isinstance(v, str):
        s = v.strip()
        if re.fullmatch(r"\d{8}", s):
            return s
        s2 = re.sub(r"[-/.]", "", s)
        if re.fullmatch(r"\d{8}", s2):
            return s2
        raise ValueError(f"无法解析日期: {v!r}")
    if isinstance(v, (_date, datetime)):
        return v.strftime("%Y%m%d")
    if hasattr(v, "strftime"):
        return v.strftime("%Y%m%d")
    raise ValueError(f"无法解析日期: {v!r}")


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def roster_hash(codes: Sequence[str]) -> str:
    """成员集合 SHA256（排序后 `,` 连接）。与 `pool_snapshot.roster_hash` 同实现。"""
    uniq = sorted({str(c).strip() for c in codes})
    return hashlib.sha256(",".join(uniq).encode("utf-8")).hexdigest()


def file_md5(path: Path | str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def combined_code_hash(root: Path | str | None = None) -> tuple[str, dict[str, str]]:
    """代码指纹：对 `CODE_FILES` 的 md5 再取一次 md5。"""
    r = Path(root).resolve() if root is not None else project_root()
    per: dict[str, str] = {}
    for name in CODE_FILES:
        p = r / name
        if p.exists():
            per[name] = file_md5(p)
    blob = "|".join(f"{k}:{v}" for k, v in sorted(per.items()))
    return hashlib.md5(blob.encode("utf-8")).hexdigest(), per


def primary_score_col() -> str:
    """从生产配置读 PRIMARY_SCORE_COL（只读导入，用于校验字段一致性）。"""
    r = project_root()
    if str(r) not in sys.path:
        sys.path.insert(0, str(r))
    from scoring_config import PRIMARY_SCORE_COL  # noqa: PLC0415

    return str(PRIMARY_SCORE_COL)


# ── 上游读取 ────────────────────────────────────────────────────────


def read_pool_snapshot(as_of: str, paths: RankPaths) -> pd.DataFrame:
    p = paths.pool_file(as_of)
    if not p.exists():
        raise PoolSnapshotMissing(
            f"同日 POOLSNAP 缺失: {p} → RANKSNAP 必须失败（不得绕过）。"
            f" 请先运行: python scripts/snapshot_pool.py daily --as-of {_norm_date(as_of)}"
        )
    try:
        df = pd.read_parquet(p)
    except Exception as exc:
        raise PoolSnapshotMissing(f"POOLSNAP 读取失败: {p}: {type(exc).__name__}: {exc}") from exc
    if df.empty or "ts_code" not in df.columns or "roster_hash" not in df.columns:
        raise PoolSnapshotMissing(f"POOLSNAP 结构无效（缺 ts_code / roster_hash）: {p}")
    # 自洽校验
    rh = roster_hash(df["ts_code"].astype(str))
    stored = set(df["roster_hash"].astype(str).unique())
    if stored != {rh}:
        raise PoolSnapshotMissing(f"POOLSNAP roster_hash 不自洽: 重算 {rh} != 存储 {sorted(stored)}")
    return df


def load_score_output(paths: RankPaths, *, score_path: Path | str | None = None) -> pd.DataFrame:
    """只读加载生产全截面打分产物。"""
    p = Path(score_path) if score_path is not None else (paths.root / SCORE_OUTPUT_PATH)
    if not p.exists():
        raise ScoreOutputUnavailable(
            f"生产全截面打分产物缺失: {p} → 无真实 score_v4 可用。"
            f" 请先运行生产入口 `{PRODUCTION_ENTRY}`（本模块不重实现打分）。"
        )
    df = pd.read_csv(p)
    missing = [c for c in REQUIRED_SCORE_COLS if c not in df.columns]
    if missing:
        raise ScoreOutputUnavailable(
            f"{p} 缺少必需列 {missing} → 无真实全截面 score_v4/组件。"
            f" 缺失入口/组件: {', '.join(missing)}；不得重写、简化或近似 score_v4。"
        )
    return df


def load_liquidity(as_of: str, codes: Sequence[str], paths: RankPaths,
                   *, panel_path: Path | str | None = None) -> pd.DataFrame:
    """`amount_20d_avg`（**人民币元**）与 `close`。面板 amount 单位=千元 → ×1000。"""
    p = Path(panel_path) if panel_path is not None else (paths.root / FACTOR_DATA_PATH)
    if not p.exists():
        raise ScoreOutputUnavailable(f"因子面板缺失: {p}")
    d = pd.read_parquet(p, columns=["ts_code", "date", "close", "amount"])
    d["date"] = d["date"].astype(str)
    d = d[d["ts_code"].isin(set(codes))]
    if d.empty:
        raise ScoreOutputUnavailable(f"因子面板 {p} 与候选池无交集")
    target = _norm_date(as_of)
    dates = sorted(d["date"].unique())
    upto = [x for x in dates if x <= target]
    if not upto:
        raise ScoreOutputUnavailable(f"因子面板在 {target} 之前无数据")
    if target not in set(dates):
        raise NotATradingDay(
            f"{target} 不是交易日（因子面板最新 {dates[-1]}）→ 数据未更新，RANKSNAP 必须失败。"
        )
    w = d[d["date"].isin(set(upto[-AMOUNT_LOOKBACK_DAYS:]))]
    agg = (w.groupby("ts_code", as_index=False)["amount"].mean()
           .rename(columns={"amount": "amount_20d_avg"}))
    last = d[d["date"] == target][["ts_code", "close"]].drop_duplicates("ts_code")
    out = pd.DataFrame({"ts_code": list(codes)}).merge(agg, on="ts_code", how="left")
    out = out.merge(last, on="ts_code", how="left")
    out["amount_20d_avg"] = out["amount_20d_avg"].astype("float64") * 1000.0
    return out


# ── 构造 ────────────────────────────────────────────────────────────


def build_ranking_snapshot(
    as_of: str,
    pool_df: pd.DataFrame,
    score_df: pd.DataFrame,
    liq: pd.DataFrame,
    *,
    paths: RankPaths,
    prev_snapshot_id: str | None = None,
    prev_roster_hash: str | None = None,
    saved_at: str | None = None,
) -> pd.DataFrame:
    """构造 RANKSNAP 表（纯函数，不落盘）。"""
    d = _norm_date(as_of)
    sid = f"{SNAPSHOT_ID_PREFIX}{d}"
    ts = saved_at or _now_iso()

    pool_codes = [str(c) for c in pool_df["ts_code"].astype(str)]
    pool_rh = str(pool_df["roster_hash"].astype(str).iloc[0])
    pool_conf = str(pool_df["membership_confidence"].astype(str).iloc[0])
    pool_sid = str(pool_df["snapshot_id"].astype(str).iloc[0])

    # ── 打分日必须与目标日一致（产物 trade_date 可能是 'YYYY-MM-DD'，统一归一）──
    raw_dates = sorted({str(x) for x in score_df["trade_date"].astype(str).unique()})
    score_dates = sorted({_norm_date(x) for x in raw_dates})
    if score_dates != [d]:
        raise ScoreOutputUnavailable(
            f"生产打分产物的 trade_date={score_dates} 与目标 as_of={d} 不一致 → "
            f"数据未更新或产物陈旧，RANKSNAP 必须失败（不得用旧 CSV 代替）。"
        )

    sc = score_df.drop_duplicates("ts_code").set_index("ts_code")
    rows: list[dict[str, Any]] = []
    missing_from_score: list[str] = []
    for c in pool_codes:
        if c not in sc.index:
            missing_from_score.append(c)
    if missing_from_score:
        raise PoolRosterMismatch(
            f"POOLSNAP 成员在打分产物中缺失 {len(missing_from_score)} 只: "
            f"{missing_from_score[:10]}{'...' if len(missing_from_score) > 10 else ''} → "
            f"绝不生成部分 score_v4 快照。"
        )

    liq_i = liq.drop_duplicates("ts_code").set_index("ts_code")
    for c in pool_codes:
        srow = sc.loc[c]
        from scoring_config import PRIMARY_SCORE_COL, V3_SCORE_COL

        prim = float(pd.to_numeric(pd.Series([srow.get(PRIMARY_SCORE_COL)]), errors="coerce").iloc[0])
        legacy = float(pd.to_numeric(pd.Series([srow.get(V3_SCORE_COL)]), errors="coerce").iloc[0])
        elig = bool(srow.get("score_eligible_new"))
        amt = (float(liq_i.at[c, "amount_20d_avg"])
               if c in liq_i.index and pd.notna(liq_i.at[c, "amount_20d_avg"]) else float("nan"))
        rows.append({
            "as_of": d,
            "snapshot_id": sid,
            "pool_snapshot_id": pool_sid,
            "pool_roster_hash": pool_rh,
            "pool_membership_confidence": pool_conf,
            "ts_code": c,
            "name": str(srow.get("name") or c),
            "rank": None,                                # 稍后统一分配
            "score_primary": prim,
            "score_primary_col": primary_score_col(),
            "score_v4": prim,
            "score_v3": legacy,
            "launch": _num(srow.get("score_v3_launch")),
            "reversal": _num(srow.get("score_v3_reversal")),
            "volume_rhythm": _num(srow.get("score_v3_rhythm")),
            "factor": _num(srow.get("score_v2_factor")),
            "inertia_penalty": None,                     # NOT_EXPOSED
            "drawdown_penalty": None,                    # NOT_EXPOSED
            "serenity_score": None,                      # NOT_INSTALLED
            "crowding_score": None,                      # NOT_INSTALLED
            "regime_label": None,                        # NOT_AVAILABLE_READONLY
            "action": None,                              # NOT_AVAILABLE
            "action_reason_codes": None,
            "eligible_asof": elig,
            "liquid_enough": bool(pd.notna(amt) and amt >= LIQUIDITY_THRESHOLD_YUAN),
            "amount_20d_avg": amt,
            "close": float(pd.to_numeric(pd.Series([srow.get("close")]), errors="coerce").iloc[0]),
            "input_data_hash": _maybe_md5(paths.root / INPUT_DATA_PATH),
            "factor_data_hash": _maybe_md5(paths.root / FACTOR_DATA_PATH),
            "config_hash": _maybe_md5(paths.root / "scoring_config.py"),
            "code_hash": combined_code_hash(paths.root)[0],
            "roster_hash": roster_hash(pool_codes),
            "prev_snapshot_id": prev_snapshot_id,
            "prev_roster_hash": prev_roster_hash,
            "saved_at": ts,
            "rule_version": f"{RULE_VERSION} | {RANK_ORDER_RULE} | {RANK_SCOPE_RULE}",
            "evidence_status": EVIDENCE_STATUS_PIT,
            "module_status": ";".join(f"{k}:{v}" for k, v in MODULE_STATUS.items()),
            "action_status": ACTION_STATUS,
            "rank_order_rule": RANK_ORDER_RULE,
        })

    df = pd.DataFrame(rows)

    # ── rank：只对 eligible 行分配，1..N 唯一且连续 ──
    el = df[df["eligible_asof"]].copy()
    el = el.sort_values(["score_primary", "ts_code"], ascending=[False, True], kind="mergesort")
    el["rank"] = range(1, len(el) + 1)
    df["rank"] = df["ts_code"].map(dict(zip(el["ts_code"], el["rank"])))
    df["rank"] = pd.to_numeric(df["rank"], errors="coerce")

    for col in SNAPSHOT_COLUMNS:
        if col not in df.columns:
            df[col] = None
    df = df[list(SNAPSHOT_COLUMNS)].sort_values(
        ["rank", "ts_code"], na_position="last", kind="mergesort").reset_index(drop=True)
    df["eligible_asof"] = df["eligible_asof"].astype(bool)
    df["liquid_enough"] = df["liquid_enough"].astype(bool)
    for col in ("score_primary", "score_v4", "score_v3", "launch", "reversal", "volume_rhythm", "factor",
                "amount_20d_avg", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    return df


def _num(v: Any) -> float:
    try:
        x = float(v)
        return x if pd.notna(x) else float("nan")
    except Exception:
        return float("nan")


def _maybe_md5(p: Path) -> str | None:
    return file_md5(p) if p.exists() else None


# ── 落盘 ────────────────────────────────────────────────────────────


def _reserve_exclusive(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError as exc:
        raise SnapshotAlreadyExists(f"快照已存在，禁止覆盖/补写/回填: {path}") from exc
    os.close(fd)


def _try_chmod_readonly(path: Path) -> str | None:
    try:
        os.chmod(path, 0o444)
        return None
    except Exception as exc:  # pragma: no cover
        return f"{type(exc).__name__}: {exc}"


def write_failed_marker(paths: RankPaths, as_of: str, error: BaseException, *,
                        extra: Mapping[str, Any] | None = None) -> Path:
    """落 `.FAILED` 留痕。**不含任何 token/secret**（只写白名单字段）。"""
    p = paths.failed_file(as_of)
    p.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "as_of": _norm_date(as_of),
        "saved_at": _now_iso(),
        "rule_version": RULE_VERSION,
        "error_type": type(error).__name__,
        "error_message": _scrub(str(error)),
        "pool_snapshot_path": str(paths.pool_file(as_of)),
        "pool_snapshot_exists": paths.pool_file(as_of).exists(),
        "score_output_path": SCORE_OUTPUT_PATH,
        "score_output_exists": (paths.root / SCORE_OUTPUT_PATH).exists(),
    }
    if extra:
        body.update({k: v for k, v in extra.items() if k in
                     ("input_data_hash", "factor_data_hash", "config_hash", "code_hash",
                      "pool_roster_hash", "score_output_trade_date")})
    p.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        os.chmod(p, 0o444)
    except Exception:
        pass
    return p


_SECRET_RE = re.compile(r"(?i)(token|secret|password|api[_-]?key)\s*[=:]\s*\S+")


def _scrub(text: str) -> str:
    return _SECRET_RE.sub(r"\1=***", text)


def save_snapshot(df: pd.DataFrame, as_of: str, paths: RankPaths) -> tuple[Path, str | None]:
    target = paths.snapshot_file(as_of)
    _reserve_exclusive(target)
    try:
        df.to_parquet(target, index=False)
    except Exception:
        try:
            target.unlink()
        finally:
            raise
    warn = _try_chmod_readonly(target)
    return target, warn


# ── 校验 ────────────────────────────────────────────────────────────


def validate_snapshot_file(path: Path, *, pool_df: pd.DataFrame | None = None) -> dict[str, Any]:
    """重读并校验成员 / roster hash / rank / 字段一致性 / 完整性。"""
    if not path.exists():
        raise ChainIntegrityError(f"快照不存在: {path}")
    df = pd.read_parquet(path)
    issues: list[str] = []
    codes = [str(c) for c in df["ts_code"]]
    rh = roster_hash(codes)

    stored = set(df["roster_hash"].astype(str).unique())
    if stored != {rh}:
        issues.append(f"roster_hash 不自洽: 重算 {rh} != 存储 {sorted(stored)}")
    if "pool_roster_hash" in df.columns:
        prh = set(df["pool_roster_hash"].astype(str).unique())
        if prh != {rh}:
            issues.append(f"pool_roster_hash 与自身 roster_hash 不一致: {sorted(prh)} vs {rh}")

    # 与 POOLSNAP 成员比对
    if pool_df is not None:
        pc = set(pool_df["ts_code"].astype(str))
        if pc != set(codes):
            issues.append(
                f"成员与 POOLSNAP 不一致: RANKSNAP={len(set(codes))} POOLSNAP={len(pc)} "
                f"缺={sorted(pc - set(codes))[:5]} 多={sorted(set(codes) - pc)[:5]}"
            )

    # rank：eligible 行必须 1..N 唯一连续
    el = df[df["eligible_asof"].astype(bool)]
    rk = pd.to_numeric(el["rank"], errors="coerce")
    if rk.isna().any():
        issues.append(f"eligible 行存在 rank 为空: {int(rk.isna().sum())}")
    else:
        got = sorted(rk.astype(int).tolist())
        want = list(range(1, len(got) + 1))
        if got != want:
            issues.append(f"rank 非 1..N 唯一连续: n={len(got)} min={min(got) if got else None} "
                          f"max={max(got) if got else None} dup={len(got) - len(set(got))}")
    if df[~df["eligible_asof"].astype(bool)]["rank"].notna().any():
        issues.append("非 eligible 行不得有 rank")

    # score_primary_col 与实际字段一致
    try:
        want_col = primary_score_col()
    except Exception:
        want_col = None
    cols = set(df["score_primary_col"].astype(str).unique())
    legacy_schema = "score_v4" not in df.columns and cols == {"score_v3"}
    if want_col and cols != {want_col} and not legacy_schema:
        issues.append(f"score_primary_col={sorted(cols)} 与生产 PRIMARY_SCORE_COL={want_col} 不一致")
    if "score_primary" in df.columns and "score_v4" in df.columns:
        bad = int((df["score_primary"] - df["score_v4"]).abs().gt(1e-12).sum())
        if bad:
            issues.append(f"score_primary 与 score_v4 不一致行数={bad}")
    elif legacy_schema and "score_primary" in df.columns and "score_v3" in df.columns:
        bad = int((df["score_primary"] - df["score_v3"]).abs().gt(1e-12).sum())
        if bad:
            issues.append(f"legacy score_primary 与 score_v3 不一致行数={bad}")

    # 完整性（历史 v3-primary 快照允许缺 score_v4）
    nonnull_cols = [c for c in NONNULL_COLUMNS if not (legacy_schema and c == "score_v4")]
    for col in nonnull_cols:
        if col not in df.columns:
            issues.append(f"缺完整性字段 {col}")
            continue
        n = int(df[col].isna().sum())
        if n:
            issues.append(f"完整性字段 {col} 有 {n} 行为空")

    # null 不得被 0 代替
    for col, mod in (("serenity_score", "serenity"), ("crowding_score", "crowding"),
                     ("regime_label", "regime"), ("action", "action"),
                     ("inertia_penalty", "inertia_penalty"), ("drawdown_penalty", "drawdown_penalty")):
        if col in df.columns and df[col].notna().any():
            issues.append(f"{col} 应为 null（{mod} 未接入），实际有非空值")

    return {
        "path": str(path),
        "snapshot_id": str(df["snapshot_id"].iloc[0]) if len(df) else None,
        "n_members": len(codes),
        "n_ranked": int(len(el)),
        "roster_hash": rh,
        "evidence_status": str(df["evidence_status"].iloc[0]) if len(df) else None,
        "pool_snapshot_id": str(df["pool_snapshot_id"].iloc[0]) if len(df) else None,
        "issues": issues,
    }


def read_chain(paths: RankPaths) -> list[dict[str, Any]]:
    if not paths.chain_path.exists():
        return []
    out = []
    with open(paths.chain_path, encoding="utf-8") as fh:
        for ln, line in enumerate(fh, 1):
            s = line.strip()
            if not s:
                continue
            try:
                out.append(json.loads(s))
            except json.JSONDecodeError as exc:
                raise ChainIntegrityError(f"{paths.chain_path}:{ln} 非法 JSON: {exc}") from exc
    return out


def append_chain(record: Mapping[str, Any], paths: RankPaths) -> None:
    paths.chain_path.parent.mkdir(parents=True, exist_ok=True)
    with open(paths.chain_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(dict(record), ensure_ascii=False, sort_keys=True) + "\n")


def validate_chain(paths: RankPaths, *, pool_check: bool = True) -> dict[str, Any]:
    """只读校验：自身 hash、引用 pool hash、prev 链、重复日期、mtime、文件 hash。"""
    rows = read_chain(paths)
    issues: list[str] = []
    seen: dict[str, int] = {}
    prev: Mapping[str, Any] | None = None
    for r in rows:
        sid = str(r.get("snapshot_id"))
        seen[sid] = seen.get(sid, 0) + 1
        if seen[sid] > 1:
            issues.append(f"[{sid}] 链中重复 snapshot_id")
        if prev is None:
            if r.get("prev_roster_hash") not in (None, ""):
                issues.append(f"[{sid}] 首个快照不应有 prev_roster_hash")
        else:
            if r.get("prev_snapshot_id") != prev.get("snapshot_id"):
                issues.append(f"[{sid}] prev_snapshot_id 断链")
            if r.get("prev_roster_hash") != prev.get("roster_hash"):
                issues.append(f"[{sid}] prev_roster_hash 与上一快照不一致")
        fp = Path(str(r.get("path", "")))
        if not fp.exists():
            issues.append(f"[{sid}] 快照文件缺失: {fp}")
        else:
            pool_df = None
            if pool_check:
                pf = paths.pool_file(str(r.get("as_of")))
                if pf.exists():
                    try:
                        pool_df = pd.read_parquet(pf)
                    except Exception as exc:
                        issues.append(f"[{sid}] 无法读 POOLSNAP: {exc}")
                else:
                    issues.append(f"[{sid}] 引用 POOLSNAP 缺失: {pf}")
            try:
                v = validate_snapshot_file(fp, pool_df=pool_df)
            except Exception as exc:
                issues.append(f"[{sid}] 读取失败: {type(exc).__name__}: {exc}")
            else:
                issues.extend(f"[{sid}] {x}" for x in v["issues"])
                if v["roster_hash"] != r.get("roster_hash"):
                    issues.append(f"[{sid}] 文件 roster_hash 与链不一致")
                if r.get("pool_roster_hash") not in (None, v["roster_hash"]):
                    issues.append(f"[{sid}] 链 pool_roster_hash 与文件不一致")
                try:
                    if file_md5(fp) != r.get("file_md5"):
                        issues.append(f"[{sid}] 文件 md5 与链不一致（疑似事后改写）")
                except Exception:
                    pass
                try:
                    mt = datetime.fromtimestamp(fp.stat().st_mtime, tz=timezone.utc)
                    sa = datetime.fromisoformat(str(r.get("saved_at")).replace("Z", "+00:00")).astimezone(timezone.utc)
                    if (mt - sa).total_seconds() > 3600:
                        issues.append(f"[{sid}] 文件 mtime 晚于 saved_at 超过 1h")
                except Exception:
                    pass
        prev = r
    return {"n_snapshots": len(rows), "issues": issues, "ok": not issues}


# ── 顶层编排 ────────────────────────────────────────────────────────


def latest_pool_snapshot_date(paths: RankPaths) -> str | None:
    """取 PIT 池链上最新 as_of（RANKSNAP 默认目标日）。"""
    ch = paths.root / "output" / "research" / "pool_pit" / "chain.jsonl"
    if not ch.exists():
        return None
    last = None
    with open(ch, encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if s:
                try:
                    last = json.loads(s)
                except json.JSONDecodeError:
                    continue
    return str(last["as_of"]) if last else None


def create_ranking_snapshot(
    as_of: str,
    paths: RankPaths,
    *,
    score_path: Path | str | None = None,
    chain_check: bool = True,
) -> dict[str, Any]:
    """建立当日 RANKSNAP。失败 → `.FAILED` 留痕 + 抛异常（绝不静默、绝不伪造）。"""
    d = _norm_date(as_of)
    if paths.snapshot_file(d).exists():
        raise SnapshotAlreadyExists(f"同日 RANKSNAP 已存在，禁止覆盖: {paths.snapshot_file(d)}")
    if paths.failed_file(d).exists():
        raise SnapshotAlreadyExists(
            f"同日 .FAILED 已存在，禁止补写/回填: {paths.failed_file(d)}"
            f"（如需重跑请人工删除留痕并记录原因）"
        )
    extra: dict[str, Any] = {}
    try:
        pool_df = read_pool_snapshot(d, paths)
        score_df = load_score_output(paths, score_path=score_path)
        extra["score_output_trade_date"] = sorted(
            {_norm_date(str(x)) for x in score_df["trade_date"].astype(str).unique()})
        liq = load_liquidity(d, [str(c) for c in pool_df["ts_code"]], paths)

        chain = read_chain(paths)
        prev = chain[-1] if chain else None
        if prev is not None and str(prev.get("as_of", "")) >= d:
            raise ChainIntegrityError(
                f"链必须先于 {d}：最新链条目 as_of={prev.get('as_of')} → 禁止回填/乱序"
            )

        df = build_ranking_snapshot(
            d, pool_df, score_df, liq, paths=paths,
            prev_snapshot_id=(str(prev["snapshot_id"]) if prev else None),
            prev_roster_hash=(str(prev["roster_hash"]) if prev else None),
        )
        path, chmod_warn = save_snapshot(df, d, paths)

        v = validate_snapshot_file(path, pool_df=pool_df)
        if v["issues"]:
            raise ChainIntegrityError(f"写入后校验失败: {v['issues']}")

        if chain_check:
            # 写入前把已存在的链先验一遍（排除历史问题被算到本次头上）
            pre = validate_chain(paths)
            if pre["issues"]:
                raise ChainIntegrityError(f"写入前链校验失败: {pre['issues']}")

        record = {
            "snapshot_id": f"{SNAPSHOT_ID_PREFIX}{d}",
            "as_of": d,
            "pool_snapshot_id": str(pool_df["snapshot_id"].astype(str).iloc[0]),
            "pool_roster_hash": str(pool_df["roster_hash"].astype(str).iloc[0]),
            "n_members": int(v["n_members"]),
            "n_ranked": int(v["n_ranked"]),
            "roster_hash": v["roster_hash"],
            "prev_snapshot_id": (str(prev["snapshot_id"]) if prev else None),
            "prev_roster_hash": (str(prev["roster_hash"]) if prev else None),
            "score_output_path": SCORE_OUTPUT_PATH,
            "score_output_trade_date": extra["score_output_trade_date"],
            "input_data_hash": _maybe_md5(paths.root / INPUT_DATA_PATH),
            "factor_data_hash": _maybe_md5(paths.root / FACTOR_DATA_PATH),
            "config_hash": _maybe_md5(paths.root / "scoring_config.py"),
            "code_hash": combined_code_hash(paths.root)[0],
            "code_files": combined_code_hash(paths.root)[1],
            "evidence_status": EVIDENCE_STATUS_PIT,
            "rule_version": RULE_VERSION,
            "rank_order_rule": RANK_ORDER_RULE,
            "saved_at": _now_iso(),
            "path": str(path),
            "file_md5": file_md5(path),
            "chmod_warning": chmod_warn,
            "generated_lag_days": _lag_days(d),
        }
        append_chain(record, paths)
        append_changelog(paths, record)
        return record
    except SnapshotAlreadyExists:
        raise
    except Exception as exc:
        write_failed_marker(paths, d, exc, extra=extra)
        raise


def _lag_days(as_of: str) -> int:
    try:
        d0 = datetime.strptime(_norm_date(as_of), "%Y%m%d").date()
        return (datetime.now().astimezone().date() - d0).days
    except Exception:
        return -1


# ── 日志 ────────────────────────────────────────────────────────────

CHANGELOG_HEADER = """# PIT Ranking Snapshot · 变更日志

> **append-only**。历史 RANKSNAP 的字节永不修改；任何变动只体现在新快照里。

- 规则版本：`{rule_version}`
- 排序规则：`{rank_order}`
- 覆盖规则：`{rank_scope}`
- 权威快照目录：`data/ranking_snapshots/`
- 审计链：`output/research/ranking_pit/chain.jsonl`
- 生产打分来源（只读）：`{score_output}` ← 由生产入口 `{entry}` 生成
- 证据状态：`{evidence}`（唯一可接受值）
- 未接入模块：`{modules}`
- action：`{action_status}`（项目 B 无 action guide 可调用入口）

---

## 快照记录
"""


def ensure_changelog(paths: RankPaths) -> None:
    if paths.changelog_path.exists():
        return
    paths.changelog_path.parent.mkdir(parents=True, exist_ok=True)
    paths.changelog_path.write_text(
        CHANGELOG_HEADER.format(
            rule_version=RULE_VERSION, rank_order=RANK_ORDER_RULE, rank_scope=RANK_SCOPE_RULE,
            score_output=SCORE_OUTPUT_PATH, entry=PRODUCTION_ENTRY,
            evidence=EVIDENCE_STATUS_PIT,
            modules="; ".join(f"{k}={v}" for k, v in MODULE_STATUS.items()),
            action_status=ACTION_STATUS,
        ),
        encoding="utf-8",
    )


def append_changelog(paths: RankPaths, record: Mapping[str, Any]) -> None:
    ensure_changelog(paths)
    lines = [
        f"\n### {record['snapshot_id']}",
        f"- as_of：`{record['as_of']}`",
        f"- pool_snapshot_id：`{record['pool_snapshot_id']}`",
        f"- n_members / n_ranked：**{record['n_members']} / {record['n_ranked']}**",
        f"- roster_hash：`{record['roster_hash']}`",
        f"- prev_snapshot_id：`{record.get('prev_snapshot_id') or '（首个快照）'}`",
        f"- 打分产物：`{record.get('score_output_path')}` trade_date=`{record.get('score_output_trade_date')}`",
        f"- input_data_hash：`{record.get('input_data_hash')}`",
        f"- config_hash：`{record.get('config_hash')}`",
        f"- code_hash：`{record.get('code_hash')}`",
        f"- evidence_status：`{record.get('evidence_status')}`",
        f"- file_md5：`{record.get('file_md5')}`",
        f"- saved_at：`{record.get('saved_at')}`",
        f"- generated_lag_days：`{record.get('generated_lag_days')}`（0 = 数据日当天生成）",
        f"- 未接入模块：`{'; '.join(f'{k}={v}' for k, v in MODULE_STATUS.items())}`",
        f"- action：**null**（`action_status={ACTION_STATUS}`，未模拟）",
    ]
    if record.get("chmod_warning"):
        lines.append(f"- ⚠️ 只读权限设置失败：`{record['chmod_warning']}`")
    with open(paths.changelog_path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
