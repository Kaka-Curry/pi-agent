# -*- coding: utf-8 -*-
"""最新快照发布器 · DAILY-SCORE-LATEST-MANIFEST-PUBLISHER-20260922

把当日已生成的最终产物「指针化」到 ``output/latest/``，消除人工复制
候选 / 评分 / 排名文件的操作。

设计边界（硬约束）
------------------
1. **只读发布**：只读当日已存在的最终文件，**不生成**任何评分、不跑模型、不写回主链。
2. **不产生交易指令**，**不调用 Hermes**，不改持仓 / 交易 / 股票池 / 评分权重 /
   PIT 冻结文件 / Hermes 门控 / 配置 / 调度。
3. **不删除、不覆盖、不改写历史日期快照**：历史版本进
   ``output/latest/history/<asof>/``（只增不删），当日日期产物一律不动。
4. 发布失败时**不覆盖**最后一个 SUCCESS 的 latest 指针。

四个角色（role）与当日真实产物
------------------------------
| role | 主源（当日有日期） | 备选源（降级） |
|---|---|---|
| ``candidate_report`` | ``output/recap/candidate_ml_<d>.md`` | ``output/signal_demo_top10.csv`` |
| ``ranking_snapshot`` | ``data/ranking_snapshots/RANKSNAP-<d>.parquet`` | — |
| ``score_snapshot``   | ``output/recap/scores_all_<d>.csv`` | ``output/signal_demo_all.csv`` |
| ``run_audit``        | ``output/sanity_check/sanity_<d>.json`` | — |

任何日度评分链都可通过 ``--role NAME=PATH`` 覆盖角色路径接入本发布器。

发布前校验（任一硬项不过即拒绝发布）
------------------------------------
V1 ``as_of`` 为本次有效交易日（交易日历优先；缺失时由当日行情快照反证）
V2 行情时间戳为当日收盘后（``output/technicals/technicals_<d>.csv`` mtime > 15:00；
   ``output/daily_summary_<d>.md`` 等可作次级证据）
V3 模型 / 权重 / 股票池 / 风控规则 四项版本齐全
V4 评分与候选行数 > 0
V5 每个目标文件存在、可读取、SHA-256 自洽（可选 ``--expect-sha`` 上游声明值比对）
V6 四个角色指向互不相同的文件，且每个文件的日期证据 == ``as_of``
V7 ``run_audit``（sanity）的 WARN 项 → 降级项（caveat）
V8 ``run_audit`` 的 FAIL 项按**降级白名单**裁决（见下节）

降级白名单（run_audit FAIL 的裁决口径）
---------------------------------------
白名单来自**配置文件**，不硬编码在脚本里（默认 ``data/latest_snapshot_policy.json``；
可用 ``--policy PATH`` 或环境变量 ``LATEST_SNAPSHOT_POLICY`` 指向别处）::

    {"policy_version": "LATEST_SNAPSHOT_POLICY/v1",
     "safe_degrade_allowlist": ["C2"], ...}

裁决规则：

- FAIL id **全部 ∈** 白名单 → 允许发布，``status=DEGRADED``，caveat
  ``V7_RUN_AUDIT_FAIL_ALLOWLISTED`` 内**逐条列出 FAIL 明细**（id / title / detail）。
- **存在** FAIL id ∉ 白名单（如 C1 / C3 / C6 / C9 / C10 / C11 / C14 / C15 等核心链检查）
  → 拒绝发布，``status=FAILED``，``output/latest/`` **保留上一次成功的快照**。
- ``--strict`` / ``LATEST_SNAPSHOT_STRICT=1`` → **忽略白名单**，任何 FAIL 都拒发。
- 白名单文件缺失 / 不可读 / JSON 非法 / ``safe_degrade_allowlist`` 缺失或类型错误
  → 拒绝发布（``V8_POLICY_UNREADABLE``，fail-closed），**绝不静默当作"无白名单"放行**。
- sanity 的 ``items`` 缺失，或 ``n_fail`` 与 ``items`` 中 FAIL 明细数不一致
  → 拒绝发布（``V8_AUDIT_FAIL_IDS_UNVERIFIABLE`` / ``V8_AUDIT_FAIL_COUNT_MISMATCH``）：
  枚举不全就无法证明"全部命中白名单"。

生效的白名单版本回显在 manifest 的 ``degrade_policy`` 字段：``policy_version`` +
``allowlist_version``（= ``<policy_version>@<配置文件 sha256 前 12>``）+ ``file_sha256``
+ 生效列表。**任何一次策略编辑都会改变 ``allowlist_version``**。

原子发布
--------
``.latest_score_manifest.tmp`` → ``flush`` + ``os.fsync`` → ``os.replace``。
附属指针 ``latest_candidate_report.md`` / ``latest_ranking_snapshot.parquet`` /
``latest_score_snapshot.csv`` / ``latest_run_audit.json`` 走同一原子通道
（``copy`` 默认，``symlink`` 可选）。目录本身 fsync（失败不阻塞）。

失败处理
--------
不覆盖最后 SUCCESS 的 latest；写 ``output/audit/daily_publish_<asof>.json``，
状态为 ``FAILED`` / ``STALE`` / ``DEGRADED``，含原因、时间与输入文件哈希。
``entries`` 追加式保留历史，不覆盖既往记录。

状态机
------
``SUCCESS``          全部硬校验通过且无降级项 → 已发布
``DEGRADED``         硬校验全部通过，且降级项在允许范围内 → **照常发布**并在 manifest 标注
                     （run_audit 存在 FAIL 时，须其 FAIL id **全部命中**降级白名单才落到这一档）
``IDEMPOTENT_NOOP``  同 as_of 且四个源哈希全同 → 不重写，保留原 published_at
``FAILED``           硬校验失败，或 run_audit 存在**非白名单 FAIL**，或白名单策略不可读，
                     或（``--strict`` 下）存在任何降级项 → 未发布
``STALE``            ``as_of`` 不是最近一个已完成交易日 → 未发布

用法
----
    python scripts/publish_latest_score_snapshot.py --as-of 20260922
    python scripts/publish_latest_score_snapshot.py --as-of 20260922 --dry-run
    python scripts/publish_latest_score_snapshot.py --as-of 20260922 --strict
    python scripts/publish_latest_score_snapshot.py --as-of 20260922 --policy data/latest_snapshot_policy.json
    python scripts/publish_latest_score_snapshot.py --as-of 20260922 --role run_audit=/tmp/x.json

退出码：0 = 已发布或幂等无操作；2 = 未发布（FAILED / STALE / dry-run 校验未全通过）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import date as _date
from datetime import datetime, time as _dtime
from pathlib import Path

# ── 常量 ────────────────────────────────────────────────────────────────────

PUBLISHER_VERSION = "PUBLISH_SCORE_SNAPSHOT/v1"

ROLE_CANDIDATE = "candidate_report"
ROLE_RANKING = "ranking_snapshot"
ROLE_SCORE = "score_snapshot"
ROLE_AUDIT = "run_audit"
ROLES = (ROLE_CANDIDATE, ROLE_RANKING, ROLE_SCORE, ROLE_AUDIT)

#: 角色 → 主源 / 备选源（``{d}`` 为 as_of）。主源缺失即降级，记 DEGRADED 类 caveat。
ROLE_SOURCES: dict[str, dict[str, tuple[str, ...]]] = {
    ROLE_CANDIDATE: {
        "primary": ("output/recap/candidate_ml_{d}.md",),
        "alias": ("output/signal_demo_top10.csv",),
    },
    ROLE_RANKING: {
        "primary": ("data/ranking_snapshots/RANKSNAP-{d}.parquet",),
        "alias": (),
    },
    ROLE_SCORE: {
        "primary": ("output/recap/scores_all_{d}.csv",),
        "alias": ("output/signal_demo_all.csv",),
    },
    ROLE_AUDIT: {
        "primary": ("output/sanity_check/sanity_{d}.json",),
        "alias": (),
    },
}

#: ``latest_*`` 附属指针的文件名（扩展名跟随源文件真实类型）。
LATEST_FILENAMES = {
    ROLE_CANDIDATE: "latest_candidate_report.md",
    ROLE_RANKING: "latest_ranking_snapshot.parquet",
    ROLE_SCORE: "latest_score_snapshot.csv",
    ROLE_AUDIT: "latest_run_audit.json",
}

MANIFEST_NAME = "latest_score_manifest.json"
MANIFEST_TMP_NAME = ".latest_score_manifest.tmp"
HISTORY_DIRNAME = "history"
AUDIT_PREFIX = "daily_publish_"

#: 「行情时间戳为当日收盘后」的收盘时刻（A 股收盘 15:00）。
MARKET_CLOSE = _dtime(15, 0)

#: 行情快照候选（用于 V2；按优先级）。
MARKET_SNAPSHOT_PATTERNS = (
    "output/technicals/technicals_{d}.csv",
    "output/recap/scores_all_{d}.csv",
    "output/recap/daily_recap_{d}.md",
)

#: 交易日历目录自动探测（本地只读；找不到则不阻断，改由行情快照反证并在 manifest 披露）。
TRADE_CAL_DIR_CANDIDATES = (
    "/Users/kaka/stock-selector/data_cache/trade_cal",
)

#: 有日期后缀的产物族（用于判定最近一个已完成交易日 → STALE 检查）。
LATEST_ASOF_PATTERNS = (
    "data/ranking_snapshots/RANKSNAP-{d}.parquet",
    "output/sanity_check/sanity_{d}.json",
    "output/recap/scores_all_{d}.csv",
    "output/technicals/technicals_{d}.csv",
)
_DIGITS8_RE = re.compile(r"(20\d{6})")

#: 版本来源（只读）。
WEIGHTS_SOURCE = "scoring_config.py"
WEIGHT_PARAM_NAMES = ("V3_W_LAUNCH", "V3_W_REVERSAL", "V3_W_RHYTHM", "V3_W_FACTOR",
                      "V3_W_VOLUME_RHYTHM")
POOL_SNAPSHOT_DIR = "data/pool_snapshots"
UNIVERSE_SOURCE = "WATCH_POOL.txt"
RISK_RULE_SOURCES = ("ranking_snapshot.py", "pool_snapshot.py", "holdings_guardian.py")

# ── 降级白名单策略（配置文件，不硬编码） ────────────────────────────────────

#: 默认策略文件（相对项目根；可用 --policy / LATEST_SNAPSHOT_POLICY 覆盖）。
POLICY_REL_PATH = "data/latest_snapshot_policy.json"
POLICY_ENV_VAR = "LATEST_SNAPSHOT_POLICY"
POLICY_ALLOWLIST_KEY = "safe_degrade_allowlist"
POLICY_VERSION_KEY = "policy_version"
POLICY_VERSION_FALLBACK = "UNVERSIONED"
#: run_audit FAIL 明细在 caveat / manifest 里保留的最大字符数（detail 可能很长）。
AUDIT_FAIL_DETAIL_MAX = 400

# ── 状态 ────────────────────────────────────────────────────────────────────

ST_SUCCESS = "SUCCESS"
ST_DEGRADED = "DEGRADED"
ST_IDEMPOTENT = "IDEMPOTENT_NOOP"
ST_FAILED = "FAILED"
ST_STALE = "STALE"
PUBLISHED_STATES = (ST_SUCCESS, ST_DEGRADED, ST_IDEMPOTENT)


class PublishError(Exception):
    """原子发布过程中的可捕获异常（用于回滚语义）。"""


# ── 基础工具 ────────────────────────────────────────────────────────────────

def sha256_file(path: str | os.PathLike) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm_date(s: object) -> str | None:
    """把 2026-09-22 / 20260922 / 2026/09/22 / 2026.09.22 一律归一为 20260922。

    ⚠️ 必须先去掉分隔符再匹配：`re.search(r"(20\\d{6})", "2026-09-22")` **匹配不到**
    （没有 8 位连续数字），曾导致 signal_demo_all.csv 的 trade_date 被误判为
    「取不到日期」→ 误报 V5_ROLE_ASOF_UNVERIFIABLE。
    """
    if s is None:
        return None
    txt = re.sub(r"[-/.\s]", "", str(s))
    m = _DIGITS8_RE.search(txt)
    return m.group(1) if m else None


def _iso(now: datetime | None = None) -> str:
    return (now or datetime.now()).strftime("%Y-%m-%dT%H:%M:%S")


def _fsync_dir(path: str | os.PathLike) -> None:
    """目录 fsync：让 rename 持久化。部分文件系统不支持 → 静默跳过。"""
    try:
        fd = os.open(str(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _is_md_separator(line: str) -> bool:
    s = line.strip()
    if not s or not s.startswith("|"):
        return False
    return bool(s) and all(c in "|-: \t" for c in s)


def _count_md_table_rows(text: str) -> tuple[int, int]:
    """markdown 表格数据行数（减表头与分隔行），返回 (行数, 表数)。"""
    lines = text.splitlines()
    rows = tables = 0
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|"):
            j = i
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                j += 1
            body = [ln for ln in lines[i:j] if not _is_md_separator(ln)]
            if body:
                tables += 1
                rows += max(0, len(body) - 1)
            i = j
        else:
            i += 1
    return rows, tables


def _count_json_rows(obj: object) -> int:
    if isinstance(obj, list):
        return len(obj)
    if isinstance(obj, dict):
        cands = [len(v) for v in obj.values() if isinstance(v, (list, dict))]
        return max(cands) if cands else 0
    return 0


def _csv_date_evidence(path: str, max_scan: int = 4000) -> tuple[str | None, int, list[str]]:
    """CSV 行数与日期证据（读首行表头 + 摘要列）。返回 (日期, 数据行数, 表头)。"""
    import csv

    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        try:
            header = next(reader)
        except StopIteration:
            return None, 0, []
        date_ix = None
        for ix, col in enumerate(header):
            if col.strip().lower() in ("trade_date", "as_of", "asof_date"):
                date_ix = ix
                break
        dates: set[str] = set()
        n = 0
        for row in reader:
            if not row or all(not str(c).strip() for c in row):
                continue
            n += 1
            if date_ix is not None and date_ix < len(row):
                nd = _norm_date(row[date_ix])
                if nd:
                    dates.add(nd)
            if n >= max_scan and date_ix is None:
                # 无日期列时只需行数，可提前结束扫描
                n += sum(1 for _ in reader)
                break
    if len(dates) == 1:
        return next(iter(dates)), n, header
    return None, n, header


def inspect_artifact(path: str) -> dict:
    """探测一个产物：行数、日期证据、类型。只读，不抛异常（错误记入 note）。"""
    info: dict = {
        "path": path, "exists": os.path.isfile(path), "readable": False,
        "size_bytes": None, "sha256": None, "row_count": None, "row_count_detail": "",
        "content_asof": None, "artifact_kind": None, "errors": [],
    }
    if not info["exists"]:
        info["errors"].append("FILE_MISSING")
        return info
    ext = os.path.splitext(path)[1].lower()
    try:
        info["size_bytes"] = os.path.getsize(path)
        info["sha256"] = sha256_file(path)
        info["readable"] = True
    except OSError as exc:  # noqa: BLE001
        info["errors"].append(f"UNREADABLE:{type(exc).__name__}")
        return info

    try:
        if ext == ".csv":
            info["artifact_kind"] = "csv"
            asof, n, header = _csv_date_evidence(path)
            info["content_asof"] = asof
            info["row_count"] = n
            info["row_count_detail"] = f"data_rows={n}; columns={len(header)}"
        elif ext == ".json":
            info["artifact_kind"] = "json"
            obj = json.loads(Path(path).read_text(encoding="utf-8"))
            info["row_count"] = _count_json_rows(obj)
            info["row_count_detail"] = (
                f"json_keys={list(obj)[:8]}" if isinstance(obj, dict) else "json_list"
            )
            if isinstance(obj, dict):
                for k in ("as_of", "asof", "date", "trade_date"):
                    nd = _norm_date(obj.get(k))
                    if nd:
                        info["content_asof"] = nd
                        break
        elif ext in (".md", ".txt"):
            info["artifact_kind"] = "md"
            text = Path(path).read_text(encoding="utf-8", errors="replace")
            rows, tables = _count_md_table_rows(text)
            nonempty = sum(1 for ln in text.splitlines() if ln.strip())
            if tables:
                info["row_count"] = rows
                info["row_count_detail"] = f"md_table_rows={rows} across {tables} tables"
            else:
                info["row_count"] = nonempty
                info["row_count_detail"] = (
                    f"no_markdown_table; nonempty_lines={nonempty}（降级计量）"
                )
            nd = _norm_date(text[:400])
            info["content_asof"] = nd
        elif ext == ".parquet":
            info["artifact_kind"] = "parquet"
            import pandas as pd

            df = pd.read_parquet(path)
            info["row_count"] = int(len(df))
            names = {c.lower() for c in df.columns}
            for col in ("trade_date", "as_of", "ts_code"):
                hit = next((c for c in df.columns if c.lower() == col), None)
                if hit is not None and col != "ts_code":
                    vals = {_norm_date(v) for v in df[hit].head(5000).tolist()}
                    vals.discard(None)
                    if len(vals) == 1:
                        info["content_asof"] = next(iter(vals))
                        break
            info["row_count_detail"] = f"parquet_rows={info['row_count']}; cols={len(df.columns)}"
            _ = names
        else:
            info["artifact_kind"] = ext.lstrip(".") or "unknown"
            info["errors"].append("UNSUPPORTED_EXTENSION")
    except Exception as exc:  # noqa: BLE001
        info["errors"].append(f"INSPECT_FAILED:{type(exc).__name__}:{str(exc)[:120]}")
    return info


# ── 交易日 / 行情时间戳 ─────────────────────────────────────────────────────

def _trade_cal_lookup(dirs, d: str) -> bool | None:
    """在给定目录里扫描 ``cal_*.parquet`` 找 ``d`` 的 is_open。找不到返回 None。"""
    try:
        import pandas as pd
    except ImportError:
        return None
    for root in dirs:
        if not root or not os.path.isdir(root):
            continue
        for fn in sorted(os.listdir(root)):
            if not (fn.startswith("cal_") and fn.endswith(".parquet")):
                continue
            try:
                df = pd.read_parquet(os.path.join(root, fn), columns=["cal_date", "is_open"])
            except Exception:  # noqa: BLE001
                continue
            hit = df[df["cal_date"].astype(str).str.replace("-", "") == d]
            if len(hit):
                return int(hit["is_open"].iloc[0]) == 1
    return None


def check_trading_day(root: Path, asof: str, cal_dirs) -> dict:
    """V1：as_of 是否为有效交易日。"""
    res = {"as_of": asof, "is_trading_day": None, "source": None, "evidence": ""}
    verdict = _trade_cal_lookup(cal_dirs, asof)
    if verdict is not None:
        res.update(is_trading_day=bool(verdict), source="TRADE_CAL_FILE",
                   evidence=f"local trade_cal 命中 {asof}")
        return res
    for pat in MARKET_SNAPSHOT_PATTERNS:
        p = root / pat.format(d=asof)
        if p.is_file():
            res.update(is_trading_day=True, source="DERIVED_FROM_MARKET_SNAPSHOT",
                       evidence=f"{pat.format(d=asof)} 存在 ⇒ 反证 {asof} 为交易日")
            return res
    res.update(is_trading_day=None, source="UNDETERMINED",
               evidence=f"本地无 {asof} 的交易日历与行情快照")
    return res


def check_market_timestamp(root: Path, asof: str) -> dict:
    """V2：行情时间戳是否在当日收盘之后。"""
    res = {"satisfied": False, "path": None, "mtime": None, "source": None, "evidence": ""}
    close_dt = datetime.strptime(asof, "%Y%m%d").replace(
        hour=MARKET_CLOSE.hour, minute=MARKET_CLOSE.minute, second=0
    )
    for pat in MARKET_SNAPSHOT_PATTERNS:
        rel = pat.format(d=asof)
        p = root / rel
        if not p.is_file():
            continue
        mtime = datetime.fromtimestamp(p.stat().st_mtime)
        res.update(path=rel, mtime=mtime.strftime("%Y-%m-%dT%H:%M:%S"),
                   source="FILE_MTIME", satisfied=mtime >= close_dt,
                   evidence=f"{rel} mtime={mtime:%Y-%m-%d %H:%M:%S} "
                            f"{'>' if mtime >= close_dt else '<='} {asof} 15:00")
        return res
    res.update(source="NO_MARKET_SNAPSHOT",
               evidence=f"未找到 {asof} 的行情快照（{', '.join(m for m in MARKET_SNAPSHOT_PATTERNS)}）")
    return res


def find_latest_asof(root: Path) -> str | None:
    """最近一个已完成交易日（由有日期后缀的产物族推断）。

    只在「目录内文件名」上做正则：``output/recap/scores_all_<d>.csv`` 拆成
    dir=``output/recap`` / 前缀=``scores_all_`` / 后缀=``.csv``。
    """
    found: set[str] = set()
    for pat in LATEST_ASOF_PATTERNS:
        head, tail = pat.split("{d}")
        folder = root / os.path.dirname(head)
        prefix = os.path.basename(head)
        # ⚠️ 不能写 os.path.splitext(tail)：tail=".parquet" 以点开头会被当成
        #    「隐藏文件名」，splitext 返回 ('.parquet','') → 后缀丢失、正则永不命中。
        suffix = tail
        if not folder.is_dir():
            continue
        rx = re.compile(rf"^{re.escape(prefix)}(\d{{8}}){re.escape(suffix)}$")
        for fn in os.listdir(folder):
            m = rx.match(fn)
            if m:
                found.add(m.group(1))
    return max(found) if found else None


# ── 版本收集 ────────────────────────────────────────────────────────────────

def _rule_version_of(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        txt = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = re.search(r'^RULE_VERSION\s*=\s*"([^"]+)"', txt, re.M)
    return m.group(1) if m else None


def collect_versions(root: Path, asof: str, score_info: dict) -> dict:
    """V3：模型 / 权重 / 股票池 / 风控规则 四项版本。缺任一项 → 硬失败。"""
    out: dict = {"model_version": None, "weights_version": None,
                 "universe_version": None, "risk_rules_version": None,
                 "weights_params": {}, "sources": {}, "missing": []}

    # ① 模型 / 评分管线版本：取自当日评分产物 trade_date 行的 score_pipeline_version 列
    if score_info.get("artifact_kind") == "csv" and score_info.get("path"):
        try:
            import csv

            with open(score_info["path"], "r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                row = next(reader, None)
                if row:
                    out["model_version"] = (row.get("score_pipeline_version") or "").strip() or None
                    out["sources"]["model_version"] = (
                        f"{os.path.relpath(score_info['path'], root)}::score_pipeline_version"
                    )
        except (OSError, StopIteration):
            pass

    # ② 权重版本：score_v3 权重常量来源文件的 SHA-256 指纹（+ 可读参数）
    wf = root / WEIGHTS_SOURCE
    if wf.is_file():
        txt = wf.read_text(encoding="utf-8", errors="replace")
        for name in WEIGHT_PARAM_NAMES:
            m = re.search(rf"^{re.escape(name)}\s*=\s*([0-9.]+)", txt, re.M)
            if m:
                out["weights_params"][name] = float(m.group(1))
        digest = sha256_file(wf)
        out["weights_version"] = f"{WEIGHTS_SOURCE}@{digest[:12]}"
        out["sources"]["weights_version"] = WEIGHTS_SOURCE

    # ③ 股票池版本：POOLSNAP-<d>（≤ asof 的最新一张）+ 观察池文件指纹
    pool_dir = root / POOL_SNAPSHOT_DIR
    pool_dates = []
    if pool_dir.is_dir():
        for fn in os.listdir(pool_dir):
            m = re.match(r"^POOLSNAP-(\d{8})\.parquet$", fn)
            if m and m.group(1) <= asof:
                pool_dates.append(m.group(1))
    parts = []
    if pool_dates:
        parts.append(f"POOLSNAP-{max(pool_dates)}")
        out["sources"]["universe_version"] = f"{POOL_SNAPSHOT_DIR}/POOLSNAP-{max(pool_dates)}.parquet"
    up = root / UNIVERSE_SOURCE
    if up.is_file():
        parts.append(f"{UNIVERSE_SOURCE}@{sha256_file(up)[:8]}")
    if parts:
        out["universe_version"] = "+".join(parts)

    # ④ 风控规则版本：RANKSNAP/POOL_SNAPSHOT 规则版本 + Guardian 代码指纹
    rules, risky = [], []
    for fn in RISK_RULE_SOURCES:
        f = root / fn
        rv = _rule_version_of(f)
        if rv:
            rules.append(rv)
            risky.append(fn)
        elif f.is_file():
            risky.append(f"{fn}@{sha256_file(f)[:8]}")
    if risky:
        out["risk_rules_version"] = "+".join(rules + [r for r in risky if "@" in r]) or None
        out["sources"]["risk_rules_version"] = ",".join(RISK_RULE_SOURCES)

    for k in ("model_version", "weights_version", "universe_version", "risk_rules_version"):
        if not out[k]:
            out["missing"].append(k)
    return out


# ── 降级白名单策略加载 ──────────────────────────────────────────────────────

def load_policy(root: Path, policy_path: str | os.PathLike | None = None) -> dict:
    """加载降级白名单策略（**配置文件，不硬编码**）。

    返回 dict（永不抛异常；失败信息落在 ``errors`` 里，由调用方转成硬失败）::

        {"path": str|None, "rel_path": str, "loaded": bool,
         "policy_version": str|None, "policy_file_sha256": str|None,
         "allowlist_version": str|None,   # 生效的「白名单版本」
         "allowlist": tuple[str, ...], "rationale": dict, "core_check_ids": tuple,
         "errors": [str, ...]}

    fail-closed 语义：文件缺失 / 不可读 / JSON 非法 / ``safe_degrade_allowlist``
    缺失或类型错误 → ``loaded=False``；调用方必须据此**拒绝发布**，
    不得静默退化为"无白名单"。
    """
    env_path = os.environ.get(POLICY_ENV_VAR) or None
    raw = policy_path or env_path or POLICY_REL_PATH
    p = Path(raw)
    if not p.is_absolute():
        p = root / p
    rel = os.path.relpath(p, root) if str(p).startswith(str(root)) else str(p)

    out: dict = {
        "path": None, "rel_path": rel, "loaded": False,
        "policy_version": None, "policy_file_sha256": None,
        "allowlist_version": None, "allowlist": (), "rationale": {},
        "core_check_ids": (), "errors": [],
    }

    if not p.is_file():
        out["errors"].append(f"策略文件不存在：{rel}（可用 --policy 或 ${POLICY_ENV_VAR} 指定）")
        return out
    try:
        digest = sha256_file(p)
        obj = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        out["errors"].append(f"策略文件不可读或 JSON 非法：{rel} → {type(exc).__name__}: {exc}")
        return out
    if not isinstance(obj, dict):
        out["errors"].append(f"策略文件顶层必须是 JSON 对象：{rel}")
        return out

    raw_allow = obj.get(POLICY_ALLOWLIST_KEY)
    if raw_allow is None:
        out["errors"].append(f"策略缺少 {POLICY_ALLOWLIST_KEY} 键：{rel}")
        return out
    if not isinstance(raw_allow, list):
        out["errors"].append(
            f"{POLICY_ALLOWLIST_KEY} 必须是列表，实为 {type(raw_allow).__name__}：{rel}")
        return out
    bad = [x for x in raw_allow if not isinstance(x, str) or not x.strip()]
    if bad:
        out["errors"].append(f"{POLICY_ALLOWLIST_KEY} 含非字符串/空项：{bad!r}（{rel}）")
        return out

    # 去重 + 稳定排序（顺序不影响语义，排序后版本摘要更可读）
    allowlist = tuple(sorted({x.strip().upper() for x in raw_allow}))
    ver = obj.get(POLICY_VERSION_KEY)
    ver = str(ver) if isinstance(ver, str) and ver.strip() else POLICY_VERSION_FALLBACK
    rationale = obj.get("allowlist_rationale")
    rationale = rationale if isinstance(rationale, dict) else {}
    core = obj.get("core_check_ids")
    core = tuple(sorted({str(x).strip().upper() for x in core})) if isinstance(core, list) else ()

    out.update({
        "path": str(p), "loaded": True,
        "policy_version": ver,
        "policy_file_sha256": digest,
        # 「生效的白名单版本」：策略版本 + 文件内容哈希 → 任何一次编辑都会改版本
        "allowlist_version": f"{ver}@{digest[:12]}",
        "allowlist": allowlist, "rationale": rationale, "core_check_ids": core,
    })
    return out


def policy_manifest_view(policy: dict, strict: bool) -> dict:
    """manifest 里回显的 ``degrade_policy`` 视图（含生效的白名单版本）。"""
    return {
        "file": policy.get("rel_path"),
        "file_sha256": policy.get("policy_file_sha256"),
        "policy_version": policy.get("policy_version"),
        # ★ 生效的白名单版本（策略版本 + 配置内容哈希）
        "allowlist_version": policy.get("allowlist_version"),
        "safe_degrade_allowlist": list(policy.get("allowlist") or ()),
        "core_check_ids": list(policy.get("core_check_ids") or ()),
        "loaded": bool(policy.get("loaded")),
        "errors": list(policy.get("errors") or []),
        "strict_bypasses_allowlist": bool(strict),
        "effective": bool(policy.get("loaded")) and not strict,
        "note": ("--strict/STRICT=1：忽略白名单，任何 FAIL 都拒发"
                 if strict else
                 "FAIL 全部命中 safe_degrade_allowlist → 允许降级发布；"
                 "存在非白名单 FAIL → 拒绝发布并保留上一次成功的快照"),
    }


# ── 校验 ────────────────────────────────────────────────────────────────────

class Validation:
    """校验结果容器：区分硬失败（不可放行）与降级项（默认放行，`--strict` 时零容忍）。"""

    def __init__(self) -> None:
        self.hard: list[dict] = []
        self.soft: list[dict] = []

    def fail(self, code: str, detail: str) -> None:
        self.hard.append({"code": code, "detail": detail})

    def caveat(self, code: str, detail: str) -> None:
        self.soft.append({"code": code, "detail": detail})

    @property
    def ok(self) -> bool:
        return not self.hard


def resolve_roles(root: Path, asof: str, overrides: dict[str, str]) -> dict:
    """把 4 个角色解析到实际文件；返回 role -> {path, source, degraded}。"""
    resolved: dict[str, dict] = {}
    for role in ROLES:
        if role in overrides:
            p = overrides[role]
            resolved[role] = {"path": str(p), "source": "CLI_OVERRIDE", "degraded": False}
            continue
        spec = ROLE_SOURCES[role]
        hit = next((rel.format(d=asof) for rel in spec["primary"] if (root / rel.format(d=asof)).is_file()), None)
        if hit:
            resolved[role] = {"path": str(root / hit), "source": "PRIMARY", "degraded": False}
            continue
        hit = next((rel for rel in spec["alias"] if (root / rel).is_file()), None)
        if hit:
            resolved[role] = {"path": str(root / hit), "source": "ALIAS", "degraded": True}
            continue
        resolved[role] = {"path": None, "source": "MISSING", "degraded": False}
    return resolved


def validate(root: Path, asof: str, resolved: dict, cal_dirs,
             expect_sha: dict[str, str], require_same_asof: bool = True,
             policy: dict | None = None, strict: bool = False) -> dict:
    """执行 V1–V8 全部校验（含 run_audit FAIL 的降级白名单裁决），返回结构化证据。

    本函数**不做任何写操作**。``policy`` 为 :func:`load_policy` 的返回；
    ``strict=True`` 时忽略白名单（任何 FAIL 都拒发）。
    """
    v = Validation()

    # ---- V1 有效交易日 ----
    trading = check_trading_day(root, asof, cal_dirs)
    if trading["is_trading_day"] is False:
        v.fail("V1_NOT_TRADING_DAY", f"{asof} 非交易日（{trading['source']}）")
    elif trading["is_trading_day"] is None:
        v.caveat("V1_TRADE_CAL_UNDETERMINED",
                 f"无法确认 {asof} 是否为交易日：{trading['evidence']}")

    # ---- V2 行情时间戳 ----
    market = check_market_timestamp(root, asof)
    if not market["satisfied"]:
        v.fail("V2_MARKET_TS_NOT_AFTER_CLOSE", market["evidence"])

    # ---- V5/V6 文件存在 / 可读 / SHA / 路径唯一 / 日期证据 ----
    inspected: dict[str, dict] = {}
    seen_paths: dict[str, str] = {}
    for role in ROLES:
        info = resolved[role]
        if info["path"] is None:
            v.fail("V5_ROLE_FILE_MISSING",
                   f"{role}：主源与备选源均不存在（as_of={asof}）")
            inspected[role] = {"path": None, "exists": False, "readable": False,
                               "row_count": None, "sha256": None, "content_asof": None,
                               "errors": ["FILE_MISSING"]}
            continue
        if info["degraded"]:
            v.caveat("V6_ROLE_SOURCE_DEGRADED",
                     f"{role} 使用备选源（主源缺失）：{os.path.relpath(info['path'], root)}")
        art = inspect_artifact(info["path"])
        inspected[role] = art
        rel = os.path.relpath(info["path"], root)
        if not art["exists"]:
            v.fail("V5_ROLE_FILE_MISSING", f"{role} → {rel} 不存在")
        elif not art["readable"]:
            v.fail("V5_ROLE_FILE_UNREADABLE", f"{role} → {rel} 不可读：{art['errors']}")
        elif art["errors"]:
            v.fail("V5_ROLE_FILE_INSPECT_FAILED", f"{role} → {rel}：{art['errors']}")
        else:
            # SHA-256 自洽：再算一次必须一致（防发布前被并发改写）
            if sha256_file(info["path"]) != art["sha256"]:
                v.fail("V5_SOURCE_SHA_UNSTABLE",
                       f"{role} → {rel} 两次读取哈希不一致（文件在发布期间被改写）")
            declared = expect_sha.get(role)
            if declared and declared.lower() != str(art["sha256"]).lower():
                v.fail("V5_SOURCE_SHA_MISMATCH",
                       f"{role} → {rel} 实测 {str(art['sha256'])[:16]}… ≠ 声明 {declared[:16]}…")
            realp = os.path.realpath(info["path"])
            if realp in seen_paths:
                v.fail("V6_ROLE_PATH_DUPLICATE",
                       f"{role} 与 {seen_paths[realp]} 指向同一文件：{rel}")
            else:
                seen_paths[realp] = role
        # 日期证据
        if require_same_asof and art["exists"] and art["readable"]:
            ev = art["content_asof"] or (asof if asof in os.path.basename(info["path"]) else None)
            if ev is None:
                v.fail("V5_ROLE_ASOF_UNVERIFIABLE",
                       f"{role} → {rel} 文件名与内容都取不到日期，无法确认属于 {asof}")
            elif ev != asof:
                v.fail("V5_ROLE_ASOF_MISMATCH",
                       f"{role} → {rel} 日期证据 {ev} ≠ as_of {asof}")

    # ---- V3 版本齐全 ----
    versions = collect_versions(root, asof, inspected.get(ROLE_SCORE, {}))
    if versions["missing"]:
        v.fail("V3_VERSION_MISSING",
               f"版本字段缺失：{', '.join(versions['missing'])}")

    # ---- V4 行数 > 0 ----
    row_counts: dict[str, int] = {}
    for role in (ROLE_CANDIDATE, ROLE_SCORE):
        art = inspected.get(role, {})
        n = art.get("row_count")
        row_counts[role] = int(n) if isinstance(n, int) else 0
        if not isinstance(n, int) or n <= 0:
            v.fail("V4_ROW_COUNT_ZERO",
                   f"{role} 行数={n}（要求 > 0）→ {art.get('row_count_detail') or 'n/a'}")
    audit_art = inspected.get(ROLE_AUDIT, {})
    row_counts[ROLE_AUDIT] = int(audit_art.get("row_count") or 0)
    row_counts[ROLE_RANKING] = int(inspected.get(ROLE_RANKING, {}).get("row_count") or 0)

    # ---- V7/V8 run_audit 自检结论：WARN → 降级项；FAIL → 按降级白名单裁决 ----
    #
    # 白名单来自配置文件（load_policy）。
    #   全部 FAIL 命中白名单        → caveat（DEGRADED，可发布），caveat 内列出 FAIL 明细
    #   存在非白名单 FAIL           → 硬失败（FAILED，拒发，保留上一次成功快照）
    #   --strict / STRICT=1         → 忽略白名单，任何 FAIL 都拒发
    #   策略不可读 / FAIL 无法枚举  → 硬失败（fail-closed，不静默放行）
    audit_summary: dict = {}
    audit_fail_items: list[dict] = []
    audit_fail_detail: dict = {
        "n_fail": None, "n_warn": None,
        "fail_ids": [], "allowlisted_ids": [], "non_allowlisted_ids": [],
        "items": [], "adjudication": "NO_FAIL",
    }
    ap = inspected.get(ROLE_AUDIT, {}).get("path")
    if ap and os.path.isfile(ap):
        try:
            obj = json.loads(Path(ap).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            obj = None
            v.fail("V5_ROLE_FILE_INSPECT_FAILED", f"run_audit JSON 解析失败：{exc}")
        if isinstance(obj, dict):
            audit_summary = {k: obj.get(k) for k in ("as_of", "generated_at", "n_fail", "n_warn")}
            nf, nw = obj.get("n_fail"), obj.get("n_warn")
            audit_fail_detail["n_fail"] = nf
            audit_fail_detail["n_warn"] = nw

            # ① 必须能枚举 FAIL id —— 枚举不全就无法证明"全部命中白名单"
            raw_items = obj.get("items")
            if not isinstance(raw_items, list):
                v.fail("V8_AUDIT_FAIL_IDS_UNVERIFIABLE",
                       f"run_audit 缺 items 列表（n_fail={nf}）→ 无法枚举 FAIL id，"
                       f"无法证明全部命中白名单，拒绝发布")
            else:
                for it in raw_items:
                    if isinstance(it, dict) and str(it.get("status", "")).upper() == "FAIL":
                        audit_fail_items.append({
                            "id": str(it.get("id") or "?"),
                            "title": it.get("title"),
                            "detail": str(it.get("detail") or "")[:AUDIT_FAIL_DETAIL_MAX],
                        })
                fail_ids = [d["id"] for d in audit_fail_items]
                audit_fail_detail["fail_ids"] = fail_ids
                audit_fail_detail["items"] = audit_fail_items
                if isinstance(nf, int) and nf != len(audit_fail_items):
                    v.fail("V8_AUDIT_FAIL_COUNT_MISMATCH",
                           f"run_audit n_fail={nf} ≠ items 中 FAIL 明细数 "
                           f"{len(audit_fail_items)}（{fail_ids}）→ 计数与明细不一致，拒绝发布")

            # ② 策略可用性：不可读 → **一律**硬失败（fail-closed）
            #    两个理由：① 枚举不出白名单就无法证明"全部命中"；
            #             ② manifest 必须回显生效的白名单版本，策略没加载就没有版本可回显。
            loaded = bool(policy and policy.get("loaded"))
            if not loaded:
                errs = (policy or {}).get("errors") or ["未加载降级白名单策略"]
                audit_fail_detail["adjudication"] = "POLICY_UNREADABLE_REJECT"
                v.fail("V8_POLICY_UNREADABLE",
                       "降级白名单策略不可用 → 拒绝发布（fail-closed）：" + "；".join(errs))

            # ③ 白名单裁决
            allow = set(policy.get("allowlist") or ()) if policy else set()
            if audit_fail_items and loaded:
                off = [i for i in audit_fail_detail["fail_ids"] if i not in allow]
                on = [i for i in audit_fail_detail["fail_ids"] if i in allow]
                audit_fail_detail["allowlisted_ids"] = on
                audit_fail_detail["non_allowlisted_ids"] = off
                verdict = " → ".join(
                    f"{d['id']}({d.get('title') or '?'}) {d.get('detail') or ''}".strip()
                    for d in audit_fail_items)
                if strict:
                    audit_fail_detail["adjudication"] = "STRICT_REJECT"
                    v.fail("V8_RUN_AUDIT_FAIL_STRICT",
                           f"--strict：忽略白名单，run_audit 存在 FAIL "
                           f"{audit_fail_detail['fail_ids']} → 拒绝发布｜明细：{verdict}")
                elif off:
                    audit_fail_detail["adjudication"] = "NOT_ALLOWLISTED_REJECT"
                    extra = ""
                    core = set(policy.get("core_check_ids") or ())
                    hitcore = [i for i in off if i in core]
                    if hitcore:
                        extra = f"；其中核心链检查：{hitcore}"
                    v.fail("V8_RUN_AUDIT_FAIL_NOT_ALLOWLISTED",
                           f"run_audit 存在非白名单 FAIL {off}{extra}"
                           f"（生效白名单 {sorted(allow)}，版本 "
                           f"{policy.get('allowlist_version')}）"
                           f"→ 拒绝发布，output/latest/ 保留上一次成功快照｜明细：{verdict}")
                else:
                    audit_fail_detail["adjudication"] = "ALLOWLISTED_DEGRADE"
                    v.caveat("V7_RUN_AUDIT_FAIL_ALLOWLISTED",
                             f"run_audit n_fail={len(audit_fail_items)}，FAIL id "
                             f"{audit_fail_detail['fail_ids']} 全部命中降级白名单 "
                             f"（版本 {policy.get('allowlist_version')}"
                             f"{'，已由 --strict 绕过' if strict else ''}）"
                             f"→ 允许降级发布｜明细：{verdict}")

            if isinstance(nw, int) and nw > 0:
                v.caveat("V7_RUN_AUDIT_HAS_WARN", f"run_audit n_warn={nw}")

    return {"validation": v, "trading": trading, "market": market,
            "inspected": inspected, "versions": versions,
            "row_counts": row_counts, "audit_summary": audit_summary,
            "audit_fail_detail": audit_fail_detail}


# ── 原子发布 ────────────────────────────────────────────────────────────────

def _atomic_write_json(path: Path, obj: object) -> None:
    d = path.parent
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / (path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    _fsync_dir(d)


def _atomic_publish_file(src: str, dst: Path, mode: str, expect_sha: str | None) -> None:
    """把 src 发布到 dst：.tmp → 完整性校验 → fsync → replace。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / (dst.name + ".tmp")
    if os.path.lexists(tmp):
        os.remove(tmp)
    if mode == "symlink":
        os.symlink(os.path.realpath(src), tmp)
    else:
        shutil.copy2(src, tmp)
        with open(tmp, "rb") as f:
            os.fsync(f.fileno())
        got = sha256_file(tmp)
        want = expect_sha or sha256_file(src)
        if got != want:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise PublishError(
                f"copy 完整性校验失败 {dst.name}: tmp={got[:16]}… ≠ src={str(want)[:16]}…"
            )
    os.replace(tmp, dst)
    _fsync_dir(dst.parent)


def _read_audit_entries(path: Path) -> list:
    if not path.is_file():
        return []
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        entries = obj.get("entries") if isinstance(obj, dict) else None
        return entries if isinstance(entries, list) else []
    except (OSError, ValueError):
        return []


def write_audit(audit_dir: Path, asof: str, entry: dict) -> str:
    """写 output/audit/daily_publish_<asof>.json（entries 追加，不覆盖历史）。"""
    audit_dir.mkdir(parents=True, exist_ok=True)
    path = audit_dir / f"{AUDIT_PREFIX}{asof}.json"
    entries = _read_audit_entries(path)
    entries.append(entry)
    doc = {
        "publisher_version": PUBLISHER_VERSION,
        "as_of_date": asof,
        "last_status": entry["status"],
        "last_updated_at": entry["recorded_at"],
        "entries": entries,
        "note": "本文件为发布器审计台账，只追加 entry，不覆盖历史；不产生任何交易指令。",
    }
    _atomic_write_json(path, doc)
    return str(path)


# ── 主流程 ──────────────────────────────────────────────────────────────────

def run(root: Path, asof: str, out_dir: Path, audit_dir: Path, cal_dirs,
        overrides: dict[str, str], expect_sha: dict[str, str], publish_mode: str,
        dry_run: bool, strict: bool = False, now: datetime | None = None,
        strict_stale: bool = True,
        policy_path: str | os.PathLike | None = None) -> dict:
    """发布流程主体。返回结果 dict（不改任何东西当 dry_run=True）。"""
    recorded_at = _iso(now)
    policy = load_policy(root, policy_path)
    resolved = resolve_roles(root, asof, overrides)
    res = validate(root, asof, resolved, cal_dirs, expect_sha,
                   policy=policy, strict=strict)
    v: Validation = res["validation"]

    # ---- STALE 判定（as_of 落后于最近已完成交易日）----
    latest = find_latest_asof(root)
    stale = bool(strict_stale and latest and asof < latest)
    if stale:
        v.fail("STALE_ASOF_NOT_LATEST",
               f"as_of={asof} 落后于最近已完成交易日 {latest}")

    # ---- 状态判定 ----
    # 硬失败（V1–V6：交易日 / 行情时间戳 / 文件存在可读 SHA / 日期一致 / 版本齐全 / 行数>0；
    #         V8：run_audit 存在**非白名单** FAIL / 白名单策略不可读 / FAIL 无法枚举）
    #   → 一律 FAILED，绝不发布，output/latest/ 保留上一次成功的快照。
    # 降级项（caveat：备选源回退、run_audit 的 WARN、
    #         run_audit 的 FAIL **全部命中降级白名单**）
    #   → 默认**降级发布**（status=DEGRADED，caveat 全量写入 manifest）；
    #     `--strict` 时零容忍（并忽略白名单）→ FAILED 不发布。
    if not v.ok:
        status = ST_STALE if stale else ST_FAILED
    elif v.soft and strict:
        status = ST_FAILED
    elif v.soft:
        status = ST_DEGRADED
    else:
        status = ST_SUCCESS

    role_digest = {
        role: {
            "source_path": (os.path.relpath(res["inspected"][role]["path"], root)
                            if res["inspected"].get(role, {}).get("path") else None),
            "sha256": res["inspected"].get(role, {}).get("sha256"),
            "row_count": res["inspected"].get(role, {}).get("row_count"),
            "resolved_via": resolved[role]["source"],
        }
        for role in ROLES
    }
    input_fingerprint = {
        role: role_digest[role]["sha256"] for role in ROLES
    }

    manifest_path = out_dir / MANIFEST_NAME
    prev = None
    if manifest_path.is_file():
        try:
            prev = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prev = None

    # ---- 幂等：同 asof 且四源哈希全同 ----
    idempotent = False
    if status in (ST_SUCCESS, ST_DEGRADED) and isinstance(prev, dict):
        if (prev.get("as_of_date") == asof
                and prev.get("input_fingerprint") == input_fingerprint):
            idempotent = True

    manifest = {
        "manifest_version": PUBLISHER_VERSION,
        "published_at": recorded_at,
        "as_of_date": asof,
        "status": ST_IDEMPOTENT if idempotent else status,
        "as_of_is_trading_day": res["trading"]["is_trading_day"],
        "as_of_trading_day_source": res["trading"]["source"],
        "market_timestamp_check": res["market"],
        "versions": {
            "model_version": res["versions"]["model_version"],
            "weights_version": res["versions"]["weights_version"],
            "universe_version": res["versions"]["universe_version"],
            "risk_rules_version": res["versions"]["risk_rules_version"],
        },
        "weights_params": res["versions"]["weights_params"],
        "version_sources": res["versions"]["sources"],
        "roles": role_digest,
        "input_fingerprint": input_fingerprint,
        "row_counts": res["row_counts"],
        "run_audit_summary": res["audit_summary"],
        "run_audit_fail_detail": res["audit_fail_detail"],
        # ★ 生效的降级白名单版本（策略来自配置文件，不硬编码）
        "degrade_policy": policy_manifest_view(policy, strict),
        "hard_failures": v.hard,
        "caveats": v.soft,
        "latest_pointers": {},
        "history_manifest": None,
        "publisher": {
            "script": "scripts/publish_latest_score_snapshot.py",
            "version": PUBLISHER_VERSION,
            "publish_mode": publish_mode,
            "dry_run": dry_run,
            "strict_mode": strict,
        },
        "boundary": {
            "read_only_inputs": True,
            "generates_trade_instructions": False,
            "calls_hermes": False,
            "modified_holdings": False,
            "modified_trades": False,
            "modified_pool": False,
            "modified_ranking": False,
            "modified_weights": False,
            "modified_pit_frozen_files": False,
            "deleted_or_rewrote_dated_snapshots": False,
            "human_copy_eliminated": True,
        },
        "disclaimer": "只读发布入口。本文件仅为文件指针，不构成投资建议，不产生交易指令。",
        "legal_notice": "数据来源：通达信口径行情 / 本地日度评分链产物。所有结论均不构成投资建议。",
    }

    # ---- 未发布路径 ----
    if status not in (ST_SUCCESS, ST_DEGRADED) and not idempotent:
        audit_entry = {
            "status": status,
            "recorded_at": recorded_at,
            "as_of_date": asof,
            "dry_run": dry_run,
            "hard_failures": v.hard,
            "caveats": v.soft,
            "run_audit_fail_detail": res["audit_fail_detail"],
            "degrade_policy": manifest["degrade_policy"],
            "market_timestamp_check": res["market"],
            "latest_pointer_unchanged": True,
            "previous_manifest_preserved": bool(prev),
            "previous_status": (prev or {}).get("status"),
            "input_files": input_fingerprint,
            "note": "未发布：最后一个 SUCCESS 的 output/latest/ 保持不变。"
                    "未产生交易指令，未调用 Hermes。",
        }
        audit_path = None
        if not dry_run:
            audit_path = write_audit(audit_dir, asof, audit_entry)
        return {"status": status, "manifest": manifest, "audit_path": audit_path,
                "published": False, "validation": res, "idempotent": False,
                "policy": policy}

    # ---- 幂等无操作 ----
    if idempotent:
        audit_entry = {
            "status": ST_IDEMPOTENT, "recorded_at": recorded_at, "as_of_date": asof,
            "dry_run": dry_run, "hard_failures": [], "caveats": v.soft,
            "latest_pointer_unchanged": True,
            "reason": "same as_of + identical input hashes ⇒ 不重写（保留原 published_at）",
            "input_files": input_fingerprint,
            "note": "幂等重复发布：未改写 latest 与历史版本。",
        }
        audit_path = None if dry_run else write_audit(audit_dir, asof, audit_entry)
        return {"status": ST_IDEMPOTENT, "manifest": prev, "audit_path": audit_path,
                "published": False, "validation": res, "idempotent": True,
                "policy": policy}

    # ---- 发布（dry-run 在此停止，不落盘）----
    history_rel = f"{HISTORY_DIRNAME}/{asof}/{MANIFEST_NAME}"
    if not dry_run:
        # ① 历史版本先落盘（保留上一个 SUCCESS 的 manifest，只增不删）
        if prev is not None:
            prev_pub = re.sub(r"[^0-9]", "", str(prev.get("published_at", "")))[:14] or "unknown"
            hist_dir = out_dir / HISTORY_DIRNAME / str(prev.get("as_of_date") or "unknown")
            _atomic_write_json(hist_dir / f"{MANIFEST_NAME}.{prev_pub}.json", prev)
        hist_dir = out_dir / HISTORY_DIRNAME / asof
        _atomic_write_json(hist_dir / f"{MANIFEST_NAME}.{re.sub(r'[^0-9]', '', recorded_at)[:14]}.json",
                           dict(manifest))
        manifest["history_manifest"] = history_rel

        # ② 附属指针 + ③ 主 manifest（提交点）；任一步异常 ⇒ 指针回滚到发布前内容
        pointers = {}
        backup: dict[Path, bytes | None] = {}
        try:
            if publish_mode != "none":
                for role in ROLES:
                    p = resolved[role]["path"]
                    if not p:
                        continue
                    dst = out_dir / LATEST_FILENAMES[role]
                    backup[dst] = dst.read_bytes() if dst.is_file() else None
                    _atomic_publish_file(p, dst, publish_mode,
                                         res["inspected"].get(role, {}).get("sha256"))
                    pointers[role] = os.path.basename(dst)
            manifest["latest_pointers"] = pointers
            # 主 manifest 是**提交点**：它 replace 成功才算发布生效
            _atomic_write_json(manifest_path, manifest)
        except Exception as exc:  # noqa: BLE001
            # 回滚：把已改写的 latest_* 指针恢复为发布前内容（原本不存在则删除）
            for dst, old in backup.items():
                try:
                    if old is None:
                        if os.path.lexists(dst):
                            os.remove(dst)
                    else:
                        rb = dst.parent / (dst.name + ".rollback.tmp")
                        rb.write_bytes(old)
                        os.replace(rb, dst)
                except OSError:
                    pass
            for junk in list(out_dir.glob("*.tmp")) + list(out_dir.glob("*.rollback.tmp")):
                try:
                    os.remove(junk)
                except OSError:
                    pass
            raise PublishError(f"{type(exc).__name__}: {str(exc)[:300]}") from exc

    audit_entry = {
        "status": status, "recorded_at": recorded_at, "as_of_date": asof,
        "dry_run": dry_run, "hard_failures": [], "caveats": v.soft,
        "market_timestamp_check": res["market"],
        "versions": manifest["versions"],
        "row_counts": res["row_counts"],
        "input_files": input_fingerprint,
        "run_audit_fail_detail": res["audit_fail_detail"],
        "degrade_policy": manifest["degrade_policy"],
        "latest_pointer_updated": not dry_run,
        "history_manifest": history_rel,
        "note": ("DRY-RUN：未落盘任何文件。" if dry_run else
                 "已发布只读指针；未改写任何历史日期快照；未产生交易指令；未调用 Hermes。"),
    }
    audit_path = None if dry_run else write_audit(audit_dir, asof, audit_entry)
    return {"status": status, "manifest": manifest, "audit_path": audit_path,
            "published": not dry_run, "validation": res, "idempotent": False,
            "policy": policy}


# ── CLI ─────────────────────────────────────────────────────────────────────

def _parse_kv(pairs, what: str) -> dict:
    out = {}
    for item in pairs or []:
        if "=" not in item:
            raise SystemExit(f"❌ {what} 需写成 NAME=VALUE，收到：{item}")
        k, val = item.split("=", 1)
        out[k.strip()] = val.strip()
    return out


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="发布「最新快照」只读入口（output/latest/），消除人工复制候选/评分/排名文件。")
    ap.add_argument("--as-of", default=_date.today().strftime("%Y%m%d"),
                    help="快照所属交易日 YYYYMMDD（默认今天）")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent),
                    help="项目根目录（默认脚本上两级）")
    ap.add_argument("--role", action="append", default=[],
                    metavar="NAME=PATH", help="覆盖角色路径（可重复）")
    ap.add_argument("--expect-sha", action="append", default=[],
                    metavar="NAME=SHA256", help="上游声明的源文件期望哈希（不符即硬失败）")
    ap.add_argument("--out-dir", default=None, help="默认 <root>/output/latest")
    ap.add_argument("--audit-dir", default=None, help="默认 <root>/output/audit")
    ap.add_argument("--trade-cal-dir", action="append", default=[],
                    help="本地交易日历目录（可重复；缺省自动探测）")
    ap.add_argument("--publish-mode", choices=("copy", "symlink", "none"), default="copy",
                    help="附属指针发布方式（默认 copy）")
    ap.add_argument("--policy", default=None,
                    help=f"降级白名单策略文件（默认 {POLICY_REL_PATH}；"
                         f"也可用环境变量 {POLICY_ENV_VAR} 指定）")
    ap.add_argument("--strict", action="store_true",
                    help="零容忍：忽略降级白名单，任何降级项（备选源回退 / run_audit 有 FAIL）"
                         "即 FAILED 不发布")
    ap.add_argument("--allow-stale", action="store_true",
                    help="允许对滞后 as_of 发布（默认禁止；谨慎）")
    ap.add_argument("--dry-run", action="store_true", help="只校验不落盘（完全只读）")
    ap.add_argument("--json", action="store_true", help="打印 JSON 摘要")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    asof = _norm_date(args.as_of)
    if not asof:
        print(f"❌ --as-of 非法：{args.as_of}（需 YYYYMMDD）")
        return 2
    out_dir = Path(args.out_dir).expanduser() if args.out_dir else root / "output" / "latest"
    audit_dir = Path(args.audit_dir).expanduser() if args.audit_dir else root / "output" / "audit"
    cal_dirs = [Path(p).expanduser() for p in args.trade_cal_dir] or \
        [Path(p) for p in TRADE_CAL_DIR_CANDIDATES]

    overrides = _parse_kv(args.role, "--role")
    expect_sha = {k: v.lower() for k, v in _parse_kv(args.expect_sha, "--expect-sha").items()}
    unknown = set(overrides) - set(ROLES)
    if unknown:
        print(f"❌ 未知角色 {sorted(unknown)}；合法角色：{list(ROLES)}")
        return 2

    try:
        res = run(root=root, asof=asof, out_dir=out_dir, audit_dir=audit_dir,
                  cal_dirs=cal_dirs, overrides=overrides, expect_sha=expect_sha,
                  publish_mode=args.publish_mode, dry_run=args.dry_run,
                  strict=args.strict,
                  strict_stale=not args.allow_stale,
                  policy_path=args.policy)
    except PublishError as exc:
        # 原子发布中途失败：最新 latest 未被 replace ⇒ 自动回滚语义
        entry = {
            "status": ST_FAILED, "recorded_at": _iso(), "as_of_date": asof,
            "dry_run": args.dry_run,
            "hard_failures": [{"code": "ATOMIC_PUBLISH_FAILED", "detail": str(exc)[:400]}],
            "caveats": [], "latest_pointer_unchanged": True,
            "note": "原子发布失败：tmp 未 replace，上一个 SUCCESS 的 latest 保持不变。",
        }
        audit_path = None
        if not args.dry_run:
            audit_path = write_audit(audit_dir, asof, entry)
        print(f"✗ 发布失败（原子通道异常）：{exc}")
        if audit_path:
            print(f"  审计：{audit_path}")
        print("  output/latest/ 未被改写（回滚生效）。")
        return 2

    st = res["status"]
    icon = {"SUCCESS": "✓", "DEGRADED": "⚠", "IDEMPOTENT_NOOP": "=",
            "FAILED": "✗", "STALE": "⏸"}.get(st, "?")
    print(f"{icon} 最新快照发布 as_of={asof}  status={st}"
          f"{'  [dry-run]' if args.dry_run else ''}")
    print(f"  角色解析：")
    for role in ROLES:
        d = res["manifest"]["roles"][role] if res["manifest"] else {}
        print(f"    {role:17s} {str(d.get('resolved_via')):12s} "
              f"rows={d.get('row_count')} sha={str(d.get('sha256'))[:12]}… {d.get('source_path')}")
    if res["manifest"] and res["manifest"].get("versions"):
        vers = res["manifest"]["versions"]
        for k, v in vers.items():
            print(f"  {k:22s} = {v}")
    dp = (res["manifest"] or {}).get("degrade_policy") or {}
    if dp:
        print(f"  降级白名单           = {dp.get('safe_degrade_allowlist')} "
              f"（{dp.get('allowlist_version')}"
              f"{'，strict 已绕过' if dp.get('strict_bypasses_allowlist') else ''}）")
    afd = (res["manifest"] or {}).get("run_audit_fail_detail") or {}
    if afd.get("fail_ids"):
        print(f"  run_audit FAIL       = {afd['fail_ids']}"
              f" 裁决={afd.get('adjudication')}"
              f"  非白名单={afd.get('non_allowlisted_ids')}")
    if not res["validation"]["validation"].ok:
        print("  硬失败：")
        for h in res["validation"]["validation"].hard:
            print(f"    - {h['code']}: {h['detail']}")
    if res["validation"]["validation"].soft:
        print(f"  降级项（{len(res['validation']['validation'].soft)}）：")
        for c in res["validation"]["validation"].soft:
            print(f"    - {c['code']}: {c['detail']}")
    if res["published"]:
        print(f"  ✓ 已发布：{out_dir / MANIFEST_NAME}")
        for role, fn in (res["manifest"].get("latest_pointers") or {}).items():
            print(f"    → {role:17s} {fn}")
    elif st == ST_IDEMPOTENT:
        print("  = 幂等：同 as_of 且输入哈希未变 → 未改写 latest 与历史版本")
    else:
        print("  ⏸/✗ 未发布：最后一个 SUCCESS 的 output/latest/ 保持不变")
        if res["audit_path"]:
            print(f"  审计：{res['audit_path']}")
    if args.json:
        print(json.dumps({"status": st, "as_of": asof, "published": res["published"],
                          "idempotent": res["idempotent"],
                          "audit_path": res["audit_path"],
                          "manifest": res["manifest"]},
                         ensure_ascii=False, indent=2))
    return 0 if st in PUBLISHED_STATES else 2


if __name__ == "__main__":
    sys.exit(main())
