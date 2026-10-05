# -*- coding: utf-8 -*-
"""PIT 股票池快照基础设施（Universe 治理第 1 批）。

设计原则
--------
1. **只读生产池**：本模块读 `universe.py`（`CANDIDATE_STOCKS` / `theme_tags_for`），
   **绝不回写**。`universe.py` 是生产配置，快照是它的历史留痕。
2. **不可变**：同日期快照若已存在 → 抛 `SnapshotAlreadyExists`，**禁止覆盖**。
   写入后 `chmod 444`。历史快照的字节永不修改；成员变动只能体现在**新快照**里。
3. **链式校验**：每个快照记录 `roster_hash` 与 `prev_snapshot_id` / `prev_roster_hash`，
   逐日可验证未被篡改。
4. **失败可见**：任何异常都不吞——落 `POOLSNAP-YYYYMMDD.FAILED` 占位文件并写入真实错误。

口径（对齐用户 D1-D10 决策）
---------------------------
- D4=a  industry 用东财行业（`panel_long.industry`），**非 PIT** → 落盘带
         `industry_source` + `industry_pit=false`。
- D7=a  `CORE` 永不自动授予 → `role_allowed` 只含 `SWING/TACTICAL/WATCH`。
- D8=a  流动性留痕门槛 `amount_20d_avg >= 5000 万元`。
- D10=a `universe.py` md5 前置校验：不符即报错。

单位
----
Tushare / 面板的 `amount` 单位是 **千元**（`AMOUNT_UNIT_SOURCE`）。
快照字段 `amount_20d_avg` 统一为 **人民币元**（`AMOUNT_UNIT_SNAPSHOT`），
换算：`mean(amount_千元, 最近 20 个交易日) * 1000`。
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
from typing import Any, Iterable, Mapping, Sequence

import pandas as pd

# ── 常量 ────────────────────────────────────────────────────────────

RULE_VERSION = "POOL_SNAPSHOT/v1"
SNAPSHOT_ID_PREFIX = "POOLSNAP-"
SNAPSHOT_SUFFIX = ".parquet"
FAILED_SUFFIX = ".FAILED"

#: ★ 池冻结是**双层**的（2026-10-05 裁决；依据见
#:   `control_plane/registry/POOL_HASH_RECONCILIATION_20261003.md`）：
#:   成分层 `MANAGED_ROSTER_HASH` —— **权威**，只吃成员代码集合，抗简称/注释/格式等行政性改字；
#:   文件层 `MANAGED_POOL_HASH`     —— **完整性**，吃整文件字节，对任何改动都敏感。
#:   ⇒ 文件层一变**不等于**池变了；必须先用 roster 层判定，再决定是「重钉」还是「人工对账」。
#:
#: `universe.py` 的受管 md5（D10=a）。任何校验都不得绕过这一条。
#: hash 沿革：
#:   `d68ea7bc…`（193 池）→ `82fb30ca…`（194，+300661.SZ）
#:   → `ede6b6f4…`（195，+603156.SH；2026-09-20）
#:   → `2611eea3…`（2026-10-03 **非成分改动**：300223.SZ 简称 北京君正→君正股份 + 一处注释；
#:      roster_hash 未变 = `a8e67446…` ⇒ 成分零变化）
#: 历史 hash `d68ea7bc…` 仅保留在 2026-09-19 冻结的 _BIAS_WARNING.md 与既有实验 manifest 中，两者不可互换。
MANAGED_POOL_HASH = "2611eea3595cd6cdae9288fba09731d3"

#: `universe.py` 成员集合的 SHA256（= `roster_hash(CANDIDATE_STOCKS 的代码)`）—— **成分层权威指纹**。
#: 2026-09-21 池定型为 195 起 = `a8e67446…`，必须与 PIT 链末条 `roster_hash` 逐字相同。
#: 简称 / 注释 / 格式等**非成分**改动不得改变本值；本值一变即为真池变更，必须走人工对账。
MANAGED_ROSTER_HASH = "a8e6744621180ae347419afe4b1b291487d64bde120338928c95e3057941f5e7"

#: 当前生产池规模。变更池子必须同步更新，否则 `load_universe_members` 报错。
EXPECTED_MEMBER_COUNT = 195

#: 自动许可的角色集合。**不含 CORE** —— CORE 只能由人工在 config/roles.json 授予（D7=a）。
ROLE_ALLOWED_AUTO: tuple[str, ...] = ("SWING", "TACTICAL", "WATCH")

#: 流动性留痕门槛（D8=a）：5000 万元。
LIQUIDITY_THRESHOLD_YUAN = 50_000_000.0

#: 行业口径（D4=a）：东财行业，来自 panel_long，**非 PIT**。
INDUSTRY_SOURCE = "panel_long.industry"
INDUSTRY_PIT = False

#: 单位声明。
AMOUNT_UNIT_SOURCE = "thousand_CNY"       # 面板 amount 的单位
AMOUNT_UNIT_SNAPSHOT = "CNY"              # 快照 amount_20d_avg 的单位
AMOUNT_LOOKBACK_DAYS = 20

#: 快照列顺序（权威 schema）。
SNAPSHOT_COLUMNS: tuple[str, ...] = (
    "as_of",
    "snapshot_id",
    "ts_code",
    "name",
    "active_from",
    "active_to",
    "status",
    "reason_in",
    "reason_out",
    "role_allowed",
    "theme_tags",
    "industry",
    "amount_20d_avg",
    "close",
    "roster_hash",
    "prev_snapshot_id",
    "prev_roster_hash",
    "saved_at",
    "rule_version",
    # 追加的审计元数据（任务 1.6 / 任务 2.2）
    "provenance",
    "membership_confidence",
    "industry_source",
    "industry_pit",
)

STATUS_ACTIVE = "ACTIVE"
STATUS_REMOVED = "REMOVED"
STATUS_SUSPENDED = "SUSPENDED"

REASON_IN_BASELINE = "CURRENT_POOL_BASELINE"
REASON_IN_NEW = "MANUAL_ADD"
REASON_IN_INHERITED = "INHERITED"
REASON_IN_LEGACY = "LEGACY_BACKFILL"

PROVENANCE_PRODUCTION = "UNIVERSE_PY_LIVE"
PROVENANCE_LEGACY = "LEGACY_SIGNAL_DEMO_ALL"

CONFIDENCE_LIVE = "LIVE_SNAPSHOT"
CONFIDENCE_LEGACY = "HISTORICAL_COMPLETE"


class PoolSnapshotError(RuntimeError):
    """快照基础设施的基类错误。"""


class SnapshotAlreadyExists(PoolSnapshotError):
    """同一日期快照已存在 —— 禁止覆盖。"""


class UniverseHashMismatch(PoolSnapshotError):
    """`universe.py` md5 与受管值不一致。"""


class ChainIntegrityError(PoolSnapshotError):
    """链式清单损坏或与快照不一致。"""


class MarketDataUnavailable(PoolSnapshotError):
    """行情/行业面板不可用。"""


# ── 路径 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PoolPaths:
    """快照基础设施的路径集合（可注入，便于隔离测试）。"""

    root: Path
    snapshot_dir: Path
    chain_path: Path
    changelog_path: Path

    def snapshot_file(self, as_of: str) -> Path:
        return self.snapshot_dir / f"{SNAPSHOT_ID_PREFIX}{_norm_date(as_of)}{SNAPSHOT_SUFFIX}"

    def failed_file(self, as_of: str) -> Path:
        return self.snapshot_dir / f"{SNAPSHOT_ID_PREFIX}{_norm_date(as_of)}{FAILED_SUFFIX}"


def project_root() -> Path:
    return Path(__file__).resolve().parent


def default_paths(root: Path | str | None = None) -> PoolPaths:
    r = Path(root).resolve() if root is not None else project_root()
    return PoolPaths(
        root=r,
        snapshot_dir=r / "data" / "pool_snapshots",
        chain_path=r / "output" / "research" / "pool_pit" / "chain.jsonl",
        changelog_path=r / "output" / "research" / "pool_pit" / "CHANGELOG.md",
    )


# ── 小工具 ──────────────────────────────────────────────────────────


def _norm_date(value: Any) -> str:
    """把各种日期写法归一为 `YYYYMMDD`。"""
    if isinstance(value, str):
        s = value.strip()
        if re.fullmatch(r"\d{8}", s):
            return s
        s2 = re.sub(r"[-/.]", "", s)
        if re.fullmatch(r"\d{8}", s2):
            return s2
        raise ValueError(f"无法解析日期: {value!r}")
    if isinstance(value, (_date, datetime)):
        return value.strftime("%Y%m%d")
    if hasattr(value, "strftime"):
        return value.strftime("%Y%m%d")
    raise ValueError(f"无法解析日期: {value!r}")


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def roster_hash(codes: Iterable[str]) -> str:
    """成员集合的 SHA256（排序后以 `,` 连接）—— 与顺序、重复无关。"""
    uniq = sorted({str(c).strip() for c in codes})
    return hashlib.sha256(",".join(uniq).encode("utf-8")).hexdigest()


def file_md5(path: Path | str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def membership_hash(codes: Sequence[str]) -> str:
    """保留给「完整成员名单」的 hash；当前与 `roster_hash` 同实现。"""
    return roster_hash(codes)


# ── universe.py 读取（只读） ────────────────────────────────────────


def load_universe_module(root: Path | str | None = None):
    """导入 `universe.py`。**只读**，不做任何写入。"""
    r = Path(root).resolve() if root is not None else project_root()
    if str(r) not in sys.path:
        sys.path.insert(0, str(r))
    try:
        import universe as _u  # type: ignore
    except Exception as exc:  # pragma: no cover - 环境损坏时才走到
        raise PoolSnapshotError(f"无法导入 universe.py（{type(exc).__name__}: {exc}）") from exc
    return _u


def universe_file_hash(root: Path | str | None = None) -> str:
    r = Path(root).resolve() if root is not None else project_root()
    return file_md5(r / "universe.py")


def assert_universe_hash(
    root: Path | str | None = None, *, expected: str | None = None
) -> str:
    """D10=a：`universe.py` md5 必须等于受管值，否则报错（绝不静默继续）。

    `expected=None` 时取 `MANAGED_POOL_HASH` 的**当前**值（便于测试注入）。
    """
    want = MANAGED_POOL_HASH if expected is None else expected
    got = universe_file_hash(root)
    if got != want:
        raise UniverseHashMismatch(
            f"universe.py hash 不匹配：期望 {want}，实际 {got}。"
            "池配置已变更 → 请先人工复核并更新 MANAGED_POOL_HASH 与 EXPECTED_MEMBER_COUNT。"
        )
    return got


def load_universe_members(root: Path | str | None = None) -> tuple[list[str], dict[str, str]]:
    """返回 `(codes, name_map)`。同时校验成员数 = `EXPECTED_MEMBER_COUNT`。"""
    u = load_universe_module(root)
    codes = [str(c) for c in u.CANDIDATE_TS_CODES]
    names = {str(k): str(v) for k, v in dict(u.STOCK_NAME_MAP).items()}
    if len(codes) != len(set(codes)):
        seen: set[str] = set()
        dup = sorted({c for c in codes if c in seen or seen.add(c)})  # type: ignore[func-returns-value]
        raise PoolSnapshotError(f"universe.py 存在重复代码: {dup}")
    if len(codes) != EXPECTED_MEMBER_COUNT:
        raise PoolSnapshotError(
            f"universe.py 成员数 {len(codes)} != 期望 {EXPECTED_MEMBER_COUNT}；"
            "池规模变更必须人工确认后同步 EXPECTED_MEMBER_COUNT。"
        )
    return codes, names


def theme_tags_for(codes: Iterable[str], root: Path | str | None = None) -> dict[str, list[str]]:
    u = load_universe_module(root)
    out: dict[str, list[str]] = {}
    for c in codes:
        try:
            out[str(c)] = [str(t) for t in u.theme_tags_for(str(c))]
        except Exception:
            out[str(c)] = []
    return out


def format_code_name(code: str, root: Path | str | None = None) -> str:
    u = load_universe_module(root)
    try:
        return str(u.format_code_name(code))
    except Exception:
        return str(code)


# ── 行情 / 行业上下文 ───────────────────────────────────────────────


def load_market_context(
    codes: Sequence[str],
    as_of: str,
    root: Path | str | None = None,
    *,
    panel_path: Path | str | None = None,
    require_exact_date: bool = False,
) -> pd.DataFrame:
    """读取 `close` / `amount_20d_avg`（**人民币元**）/ `industry`。

    返回列：`ts_code, close, amount_20d_avg, industry`。
    `amount_20d_avg` = 最近 `AMOUNT_LOOKBACK_DAYS` 个交易日 `amount`（千元）均值 × 1000。

    `require_exact_date=True` 时，`as_of` **必须**是面板里的交易日，否则报错。
    这是防止「把陈旧行情静默写成当日快照」——快照的 `as_of` 语义 = **行情数据日**。
    """
    r = Path(root).resolve() if root is not None else project_root()
    p = Path(panel_path) if panel_path is not None else (r / "data" / "all_a" / "panel_long.parquet")
    if not p.exists():
        raise MarketDataUnavailable(f"行情/行业面板不存在: {p}")
    d = pd.read_parquet(p, columns=["ts_code", "date", "close", "amount", "industry"])
    d["date"] = d["date"].astype(str)
    d = d[d["ts_code"].isin(set(codes))]
    if d.empty:
        raise MarketDataUnavailable(f"面板 {p} 与候选池无交集")
    target = _norm_date(as_of)
    keep_dates = sorted(d["date"].unique())
    if require_exact_date and target not in set(keep_dates):
        raise MarketDataUnavailable(
            f"{target} 不是面板交易日（面板最新 {keep_dates[-1]}）→ 拒绝用陈旧行情生成当日快照。"
            " 若确需使用较早行情，请显式传 require_exact_date=False / --allow-stale-data。"
        )
    upto = [x for x in keep_dates if x <= target]
    if not upto:
        raise MarketDataUnavailable(f"面板 {p} 在 {as_of} 之前无数据")
    window_dates = set(upto[-AMOUNT_LOOKBACK_DAYS:])
    last_date = upto[-1]

    w = d[d["date"].isin(window_dates)]
    agg = (
        w.groupby("ts_code", as_index=False)["amount"]
        .mean()
        .rename(columns={"amount": "amount_20d_avg"})
    )
    last = d[d["date"] == last_date][["ts_code", "close"]].drop_duplicates("ts_code")
    ind = d.dropna(subset=["industry"]).drop_duplicates("ts_code")[["ts_code", "industry"]]

    out = pd.DataFrame({"ts_code": list(codes)}).merge(agg, on="ts_code", how="left")
    out = out.merge(last, on="ts_code", how="left").merge(ind, on="ts_code", how="left")
    # 千元 → 元
    out["amount_20d_avg"] = out["amount_20d_avg"].astype("float64") * 1000.0
    out["close"] = out["close"].astype("float64")
    out["industry"] = out["industry"].fillna("未找到").astype(str)
    return out


# ── 链式清单 ────────────────────────────────────────────────────────


def read_chain(paths: PoolPaths) -> list[dict[str, Any]]:
    if not paths.chain_path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with open(paths.chain_path, encoding="utf-8") as fh:
        for ln, line in enumerate(fh, 1):
            s = line.strip()
            if not s:
                continue
            try:
                rows.append(json.loads(s))
            except json.JSONDecodeError as exc:
                raise ChainIntegrityError(f"{paths.chain_path}:{ln} 不是合法 JSON: {exc}") from exc
    return rows


def append_chain(record: Mapping[str, Any], paths: PoolPaths) -> None:
    """追加一行到链式清单。append-only，永远不重写既有行。"""
    paths.chain_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(dict(record), ensure_ascii=False, sort_keys=True)
    with open(paths.chain_path, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def chain_index(rows: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {str(r.get("snapshot_id")): r for r in rows}


# ── 构造快照 ────────────────────────────────────────────────────────


def build_snapshot(
    as_of: str,
    codes: Sequence[str],
    names: Mapping[str, str],
    tags: Mapping[str, Sequence[str]],
    market: pd.DataFrame,
    *,
    provenance: str = PROVENANCE_PRODUCTION,
    membership_confidence: str = CONFIDENCE_LIVE,
    prev_df: pd.DataFrame | None = None,
    prev_snapshot_id: str | None = None,
    prev_roster_hash: str | None = None,
    reason_in_override: str | None = None,
    saved_at: str | None = None,
) -> pd.DataFrame:
    """构造快照表（纯函数，不落盘）。

    `active_from` 只在成员**首次出现**时写入；继承自 `prev_df`。
    `reason_in`：
      - `reason_in_override` 给定 → 全部用该值（历史导入 = LEGACY_BACKFILL）
      - 无上一快照 → `CURRENT_POOL_BASELINE`
      - 成员不在上一快照 → `MANUAL_ADD`
      - 否则 → `INHERITED`
    """
    d = _norm_date(as_of)
    sid = f"{SNAPSHOT_ID_PREFIX}{d}"
    ts = saved_at or _now_iso()
    rh = roster_hash(codes)

    prev_active: dict[str, str] = {}
    prev_codes: set[str] = set()
    if prev_df is not None and not prev_df.empty:
        prev_codes = set(prev_df["ts_code"].astype(str))
        for row in prev_df.itertuples(index=False):
            af = getattr(row, "active_from", None)
            prev_active[str(row.ts_code)] = str(af) if af not in (None, "") else str(d)

    m = market.drop_duplicates("ts_code").set_index("ts_code")

    rows: list[dict[str, Any]] = []
    for c in codes:
        c = str(c)
        if reason_in_override is not None:
            reason = reason_in_override
        elif prev_df is None or prev_df.empty:
            reason = REASON_IN_BASELINE
        elif c not in prev_codes:
            reason = REASON_IN_NEW
        else:
            reason = REASON_IN_INHERITED

        active_from = prev_active.get(c, d)
        amount = float(m.at[c, "amount_20d_avg"]) if c in m.index and pd.notna(m.at[c, "amount_20d_avg"]) else float("nan")
        close = float(m.at[c, "close"]) if c in m.index and pd.notna(m.at[c, "close"]) else float("nan")
        industry = str(m.at[c, "industry"]) if c in m.index else "未找到"

        rows.append(
            {
                "as_of": d,
                "snapshot_id": sid,
                "ts_code": c,
                "name": names.get(c, c),
                "active_from": active_from,
                "active_to": None,
                "status": STATUS_ACTIVE,
                "reason_in": reason,
                "reason_out": None,
                "role_allowed": list(ROLE_ALLOWED_AUTO),
                "theme_tags": list(tags.get(c, [])),
                "industry": industry,
                "amount_20d_avg": amount,
                "close": close,
                "roster_hash": rh,
                "prev_snapshot_id": prev_snapshot_id,
                "prev_roster_hash": prev_roster_hash,
                "saved_at": ts,
                "rule_version": RULE_VERSION,
                "provenance": provenance,
                "membership_confidence": membership_confidence,
                "industry_source": INDUSTRY_SOURCE,
                "industry_pit": INDUSTRY_PIT,
            }
        )

    df = pd.DataFrame(rows)
    for col in SNAPSHOT_COLUMNS:
        if col not in df.columns:
            df[col] = None
    df = df[list(SNAPSHOT_COLUMNS)].sort_values("ts_code").reset_index(drop=True)
    df["amount_20d_avg"] = df["amount_20d_avg"].astype("float64")
    df["close"] = df["close"].astype("float64")
    df["industry_pit"] = df["industry_pit"].astype(bool)
    return df


# ── 落盘（不可变） ──────────────────────────────────────────────────


def _reserve_exclusive(path: Path) -> None:
    """以 `O_CREAT|O_EXCL` 原子占位；已存在则抛 `SnapshotAlreadyExists`。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError as exc:
        raise SnapshotAlreadyExists(
            f"快照已存在，禁止覆盖: {path}（如需修正请人工删除并留档，或改用其他日期）"
        ) from exc
    os.close(fd)


def _try_chmod_readonly(path: Path) -> str | None:
    """设只读；失败返回错误文本（调用方负责记录，绝不静默）。"""
    try:
        os.chmod(path, 0o444)
        return None
    except Exception as exc:  # pragma: no cover - 依赖文件系统
        return f"{type(exc).__name__}: {exc}"


def write_failed_marker(paths: PoolPaths, as_of: str, error: BaseException) -> Path:
    """写入 `.FAILED` 占位文件，包含真实错误（绝不静默跳过）。"""
    p = paths.failed_file(as_of)
    p.parent.mkdir(parents=True, exist_ok=True)
    body = (
        f"as_of={_norm_date(as_of)}\n"
        f"saved_at={_now_iso()}\n"
        f"rule_version={RULE_VERSION}\n"
        f"error_type={type(error).__name__}\n"
        f"error={error}\n"
    )
    p.write_text(body, encoding="utf-8")
    return p


def save_snapshot(df: pd.DataFrame, as_of: str, paths: PoolPaths) -> tuple[Path, str | None]:
    """原子写入 + 重读校验 + 设只读。返回 `(path, chmod_warning)`。"""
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


def validate_snapshot_file(path: Path, *, expected_count: int | None = None) -> dict[str, Any]:
    """重读快照并校验成员数与 `roster_hash` 自洽性。"""
    if not path.exists():
        raise ChainIntegrityError(f"快照不存在: {path}")
    df = pd.read_parquet(path)
    codes = [str(c) for c in df["ts_code"].tolist()]
    rh = roster_hash(codes)
    stored = set(df["roster_hash"].astype(str).unique())
    issues: list[str] = []
    if len(stored) != 1:
        issues.append(f"roster_hash 不唯一: {sorted(stored)}")
    elif rh not in stored:
        issues.append(f"roster_hash 不自洽: 重算 {rh} != 存储 {sorted(stored)}")
    if expected_count is not None and len(codes) != expected_count:
        issues.append(f"成员数 {len(codes)} != 期望 {expected_count}")
    return {
        "path": str(path),
        "n_members": len(codes),
        "roster_hash": rh,
        "stored_roster_hash": sorted(stored),
        "snapshot_id": str(df["snapshot_id"].iloc[0]) if len(df) else None,
        "issues": issues,
    }


def validate_chain(paths: PoolPaths, *, expected_count: int | None = None) -> dict[str, Any]:
    """只读校验：链式 hash、成员数、重复快照、文件 mtime。"""
    rows = read_chain(paths)
    issues: list[str] = []
    seen_ids: dict[str, int] = {}
    prev: Mapping[str, Any] | None = None
    for i, r in enumerate(rows):
        sid = str(r.get("snapshot_id"))
        seen_ids[sid] = seen_ids.get(sid, 0) + 1
        # 1. 重复 snapshot_id
        if seen_ids[sid] > 1:
            issues.append(f"[{sid}] 链中存在重复 snapshot_id")
        # 2. 前向链接
        if prev is None:
            if r.get("prev_roster_hash") not in (None, ""):
                issues.append(f"[{sid}] 首个快照不应有 prev_roster_hash")
        else:
            if r.get("prev_snapshot_id") != prev.get("snapshot_id"):
                issues.append(
                    f"[{sid}] prev_snapshot_id={r.get('prev_snapshot_id')!r} != 上一快照 {prev.get('snapshot_id')!r}"
                )
            if r.get("prev_roster_hash") != prev.get("roster_hash"):
                issues.append(f"[{sid}] prev_roster_hash 与上一快照 roster_hash 不一致")
        # 3. 快照文件自洽
        fp = Path(str(r.get("path", "")))
        if not fp.exists():
            issues.append(f"[{sid}] 快照文件缺失: {fp}")
        else:
            try:
                v = validate_snapshot_file(fp, expected_count=expected_count)
            except Exception as exc:
                issues.append(f"[{sid}] 读取失败: {type(exc).__name__}: {exc}")
            else:
                issues.extend(f"[{sid}] {x}" for x in v["issues"])
                if v["roster_hash"] != r.get("roster_hash"):
                    issues.append(f"[{sid}] 文件 roster_hash 与链不一致")
                if r.get("n_members") is not None and int(r["n_members"]) != v["n_members"]:
                    issues.append(f"[{sid}] 链 n_members={r['n_members']} != 文件 {v['n_members']}")
                # 4. mtime 不得超过 saved_at 太多（防事后改写）
                try:
                    mt = datetime.fromtimestamp(fp.stat().st_mtime, tz=timezone.utc)
                    sa = datetime.fromisoformat(str(r.get("saved_at")).replace("Z", "+00:00")).astimezone(timezone.utc)
                    if mt > sa.astimezone(timezone.utc) and (mt - sa).total_seconds() > 3600:
                        issues.append(f"[{sid}] 文件 mtime 晚于 saved_at 超过 1h，疑似事后改写")
                except Exception:
                    pass
        prev = r
    return {"n_snapshots": len(rows), "issues": issues, "ok": not issues}


# ── 顶层编排 ────────────────────────────────────────────────────────


def create_snapshot(
    as_of: str,
    paths: PoolPaths,
    *,
    market: pd.DataFrame | None = None,
    provenance: str = PROVENANCE_PRODUCTION,
    membership_confidence: str = CONFIDENCE_LIVE,
    reason_in_override: str | None = None,
    members: Sequence[str] | None = None,
    expected_count: int | None = None,
    check_hash: bool = True,
    require_exact_date: bool = True,
    update_changelog: bool = True,
) -> dict[str, Any]:
    """新建一个快照（天级）。同日期已存在 → `SnapshotAlreadyExists`。

    `members` 为 `None` 时用生产池（并校验 193）；给定则用给定名单（历史导入用）。
    """
    d = _norm_date(as_of)
    target = paths.snapshot_file(d)
    if target.exists():
        raise SnapshotAlreadyExists(f"快照已存在，禁止覆盖: {target}")

    try:
        pool_hash = assert_universe_hash(paths.root) if check_hash else universe_file_hash(paths.root)
        if members is None:
            codes, names = load_universe_members(paths.root)
        else:
            codes = [str(c) for c in members]
            if len(codes) != len(set(codes)):
                raise PoolSnapshotError(f"成员名单存在重复: {d}")
            # 名称仍取自 universe.py（只读），不在名单内的回退为代码本身
            u = load_universe_module(paths.root)
            full_names = {str(k): str(v) for k, v in dict(u.STOCK_NAME_MAP).items()}
            names = {c: full_names.get(c, c) for c in codes}
        exp = expected_count if expected_count is not None else len(codes)
        tags = theme_tags_for(codes, paths.root)
        mkt = market if market is not None else load_market_context(
            codes, d, paths.root, require_exact_date=require_exact_date
        )

        chain = read_chain(paths)
        prev = chain[-1] if chain else None
        prev_df = None
        if prev is not None:
            pp = Path(str(prev.get("path")))
            if pp.exists():
                prev_df = pd.read_parquet(pp)

        df = build_snapshot(
            d,
            codes,
            names,
            tags,
            mkt,
            provenance=provenance,
            membership_confidence=membership_confidence,
            prev_df=prev_df,
            prev_snapshot_id=(str(prev["snapshot_id"]) if prev else None),
            prev_roster_hash=(str(prev["roster_hash"]) if prev else None),
            reason_in_override=reason_in_override,
        )

        path, chmod_warn = save_snapshot(df, d, paths)

        v = validate_snapshot_file(path, expected_count=exp)
        if v["issues"]:
            raise ChainIntegrityError(f"写入后校验失败: {v['issues']}")
        if v["roster_hash"] != roster_hash(codes):
            raise ChainIntegrityError("写入后 roster_hash 与当前池不一致")

        prev_codes = set(prev_df["ts_code"].astype(str)) if prev_df is not None and not prev_df.empty else set()
        cur_codes = set(map(str, codes))
        prior_failed = paths.failed_file(d)
        record = {
            "snapshot_id": f"{SNAPSHOT_ID_PREFIX}{d}",
            "as_of": d,
            "n_members": int(v["n_members"]),
            "roster_hash": v["roster_hash"],
            "prev_snapshot_id": (str(prev["snapshot_id"]) if prev else None),
            "prev_roster_hash": (str(prev["roster_hash"]) if prev else None),
            "pool_hash": pool_hash,
            "provenance": provenance,
            "membership_confidence": membership_confidence,
            "rule_version": RULE_VERSION,
            "saved_at": _now_iso(),
            "path": str(path),
            "chmod_warning": chmod_warn,
            "added": sorted(cur_codes - prev_codes),
            "removed": sorted(prev_codes - cur_codes),
            # 同日曾失败过则留痕，让 FAILED 残留可自解释
            "prior_failed_marker": str(prior_failed) if prior_failed.exists() else None,
        }
        append_chain(record, paths)

        if update_changelog:
            append_changelog(paths, record, warn=chmod_warn)
        return record
    except SnapshotAlreadyExists:
        raise
    except Exception as exc:
        write_failed_marker(paths, d, exc)
        raise


# ── 变更日志 ────────────────────────────────────────────────────────


CHANGELOG_HEADER = """# PIT 股票池快照 · 变更日志

> **append-only**。历史快照的字节永不修改；成员变动只能体现在新快照里。
> 本文件由 `pool_snapshot.py` 维护，请勿手工重写历史段落。

- 规则版本：`{rule_version}`
- 受管 `universe.py` md5：`{pool_hash}`
- 权威快照目录：`data/pool_snapshots/`
- 链式清单：`output/research/pool_pit/chain.jsonl`
- 流动性留痕门槛（D8）：`amount_20d_avg >= 5,000 万元`
- 角色许可：`{roles}` —— **CORE 只能人工授予（D7=a），系统不自动授予**
- 行业口径（D4）：`{industry_source}`，**`industry_pit = false`（非 PIT）**
- 金额单位：快照 `amount_20d_avg` 为**人民币元**（源面板为千元，已 ×1000）
"""


def ensure_changelog(paths: PoolPaths, *, pool_hash: str | None = None) -> None:
    if paths.changelog_path.exists():
        return
    paths.changelog_path.parent.mkdir(parents=True, exist_ok=True)
    paths.changelog_path.write_text(
        CHANGELOG_HEADER.format(
            rule_version=RULE_VERSION,
            pool_hash=pool_hash or (universe_file_hash(paths.root) if (paths.root / "universe.py").exists() else "未知"),
            roles=", ".join(ROLE_ALLOWED_AUTO),
            industry_source=INDUSTRY_SOURCE,
        )
        + "\n---\n\n## 快照记录\n",
        encoding="utf-8",
    )


def append_changelog(paths: PoolPaths, record: Mapping[str, Any], *, warn: str | None = None) -> None:
    ensure_changelog(paths, pool_hash=str(record.get("pool_hash") or "") or None)
    lines = [
        f"\n### {record['snapshot_id']}",
        f"- as_of：`{record['as_of']}`",
        f"- 成员数：**{record['n_members']}**",
        f"- roster_hash：`{record['roster_hash']}`",
        f"- prev_snapshot_id：`{record.get('prev_snapshot_id') or '（首个快照）'}`",
        f"- prev_roster_hash：`{record.get('prev_roster_hash') or '（首个快照）'}`",
        f"- provenance：`{record.get('provenance')}`",
        f"- membership_confidence：`{record.get('membership_confidence')}`",
        f"- pool_hash：`{record.get('pool_hash')}`",
        f"- saved_at：`{record.get('saved_at')}`",
    ]
    added = record.get("added") or []
    removed = record.get("removed") or []
    lines.append(f"- 新增成员（{len(added)}）：{', '.join(added) if added else '（无）'}")
    lines.append(f"- 移出成员（{len(removed)}）：{', '.join(removed) if removed else '（无）'}")
    if record.get("prior_failed_marker"):
        lines.append(f"- 同日曾失败留痕：`{record['prior_failed_marker']}`（本次已成功建快照）")
    if warn:
        lines.append(f"- ⚠️ **只读权限设置失败**：`{warn}`（文件仍已写入，但可被覆写，请人工处理）")
    if record.get("no_full_roster_periods"):
        lines.append("- 无完整名单时期：见文末「规模历史」段")
    with open(paths.changelog_path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


SIZE_HISTORY_HEADER = """
---

## 规模历史（无完整成员名单的时期）

> 此段记录**只有规模、没有成员名单**的日期。按 D9=a：**不得近似猜测成员**。

### 2026-05-23 ~ 2026-08-18 — `INCOMPLETE_MEMBERSHIP`

来源：`output/_archive/recap/<YYYYMMDD>/daily_recap_*.md` 的「股票池 N 只」行。

| 日期 | 池规模 |
|---|---|
{rows}

### 2026-05-23 之前 — `NO_RECORD`

`daily_recap` 归档起点为 **2026-05-23**。在此之前（2022-01-04 ~ 2026-05-22，
全 A 面板 1,143 个交易日中的 1,059 日 / **92.7%**）**没有任何池成员记录**。
→ 该窗口不得用于任何 PIT 陈述。
"""


def append_size_history(paths: PoolPaths, sizes: Mapping[str, int]) -> None:
    """在 CHANGELOG 追加「规模历史」段（**仅 `INCOMPLETE_MEMBERSHIP` 区间**）。

    幂等：已存在则跳过。
    """
    ensure_changelog(paths)
    text = paths.changelog_path.read_text(encoding="utf-8")
    if "## 规模历史" in text:
        return
    lo, hi = NO_ROSTER_RANGE
    inc = {d: n for d, n in sizes.items() if lo <= d <= hi}
    rows = "\n".join(f"| {d} | {n} |" for d, n in sorted(inc.items()))
    with open(paths.changelog_path, "a", encoding="utf-8") as fh:
        fh.write(SIZE_HISTORY_HEADER.format(rows=rows))


def rebuild_changelog(paths: PoolPaths, *, sizes: Mapping[str, int] | None = None) -> Path:
    """从 `chain.jsonl` **重建** CHANGELOG。

    快照记录是链清单的派生视图（`added`/`removed` 已入链），因此重建是**无损**的。
    仅用于修复/迁移；正常运行只走 append 路径，不改历史。
    """
    rows = read_chain(paths)
    if paths.changelog_path.exists():
        paths.changelog_path.unlink()
    ensure_changelog(paths, pool_hash=(str(rows[0].get("pool_hash")) if rows else None))
    for r in rows:
        append_changelog(paths, r)
    if sizes is None:
        sizes = parse_pool_size_history(paths.root)
    if sizes:
        append_size_history(paths, sizes)
    return paths.changelog_path


# ── 只读历史导入（任务 2） ──────────────────────────────────────────

#: 历史完整名单来源（`output/_archive/dated/signal_demo_all_<YYYYMMDD>.csv`）。
LEGACY_SOURCE_GLOB = "output/_archive/dated/signal_demo_all_*.csv"
LEGACY_SOURCE_TAG = "LEGACY_SIGNAL_DEMO_ALL"

#: 有完整名单的日期下界（含）。
LEGACY_DATE_MIN = "20260819"
#: 有完整名单的日期上界（含）。
LEGACY_DATE_MAX = "20260918"

#: **明令禁止导入成员**的区间（只有规模、没有名单）。
NO_ROSTER_RANGE = ("20260523", "20260818")


class IncompleteLegacyRoster(PoolSnapshotError):
    """历史名单不完整 —— 按 D9=a 禁止导入成员。"""


def discover_legacy_rosters(
    root: Path | str | None = None,
    *,
    source_glob: str | None = None,
) -> dict[str, list[str]]:
    """发现**确实有完整 `ts_code` 成员名单**的历史快照：`{YYYYMMDD: [codes]}`。

    - 只接受 `LEGACY_DATE_MIN <= 日期 <= LEGACY_DATE_MAX`
    - 落在 `NO_ROSTER_RANGE`（2026-05-23 ~ 2026-08-18）的一律**跳过**
    - 缺少 `ts_code` 列、或名单为空的文件**跳过**（不猜测）
    """
    r = Path(root).resolve() if root is not None else project_root()
    pat = source_glob or LEGACY_SOURCE_GLOB
    out: dict[str, list[str]] = {}
    for p in sorted(r.glob(pat)):
        m = re.search(r"(\d{8})", p.stem)
        if not m:
            continue
        d = m.group(1)
        if not (LEGACY_DATE_MIN <= d <= LEGACY_DATE_MAX):
            continue
        if NO_ROSTER_RANGE[0] <= d <= NO_ROSTER_RANGE[1]:
            continue
        try:
            df = pd.read_csv(p, usecols=lambda c: str(c).lower() in ("ts_code", "code"))
        except Exception as exc:
            raise IncompleteLegacyRoster(f"{p} 读取失败: {type(exc).__name__}: {exc}") from exc
        if df.shape[1] != 1:
            continue
        codes = sorted({str(x).strip() for x in df.iloc[:, 0].dropna() if str(x).strip()})
        if not codes:
            continue
        out[d] = codes
    return out


def parse_pool_size_history(root: Path | str | None = None) -> dict[str, int]:
    """从 `output/_archive/recap/<YYYYMMDD>/daily_recap_*.md` 解析「股票池 N 只」。"""
    r = Path(root).resolve() if root is not None else project_root()
    sizes: dict[str, int] = {}
    for p in sorted(r.glob("output/_archive/recap/*/daily_recap*.md")):
        m = re.search(r"daily_recap_(\d{8})", p.name)
        if not m or "latest" in p.name:
            continue
        d = m.group(1)
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        mm = re.search(r"股票池 (\d+) 只", txt)
        if not mm:
            continue
        # 同日多文件取最后一次出现的值（按文件名排序，后者优先）
        sizes[d] = int(mm.group(1))
    return sizes


def import_legacy_snapshots(
    paths: PoolPaths,
    *,
    source_glob: str | None = None,
    dry_run: bool = False,
    update_changelog: bool = True,
    market: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """一次性只读导入历史完整名单（任务 2）。

    与生产路径**共用同一** `roster_hash` / 链式校验 / 只读保护机制。
    已导入的日期会被跳过（幂等），但**已有同日期快照不会被覆盖**。
    """
    assert_universe_hash(paths.root)
    rosters = discover_legacy_rosters(paths.root, source_glob=source_glob)
    imported: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for d in sorted(rosters):
        codes = rosters[d]
        target = paths.snapshot_file(d)
        if target.exists():
            skipped.append({"as_of": d, "reason": "SNAPSHOT_ALREADY_EXISTS"})
            continue
        chain = read_chain(paths)
        prev = chain[-1] if chain else None
        # 链必须按日期递进
        if prev is not None and str(prev.get("as_of", "")) >= d:
            skipped.append({"as_of": d, "reason": "CHAIN_OUT_OF_ORDER"})
            continue
        if dry_run:
            imported.append({"as_of": d, "n_members": len(codes), "dry_run": True})
            continue
        rec = create_snapshot(
            d,
            paths,
            members=codes,
            market=market,
            provenance=PROVENANCE_LEGACY,
            membership_confidence=CONFIDENCE_LEGACY,
            reason_in_override=REASON_IN_LEGACY,
            update_changelog=update_changelog,
        )
        imported.append(rec)

    if update_changelog and not dry_run:
        append_size_history(paths, parse_pool_size_history(paths.root))
    return {
        "imported": imported,
        "skipped": skipped,
        "n_imported": len(imported),
        "source": LEGACY_SOURCE_TAG,
        "excluded_range": list(NO_ROSTER_RANGE) + ["原因: 无完整名单，D9=a 禁止近似猜测"],
    }
