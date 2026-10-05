# -*- coding: utf-8 -*-
"""Universe hash 前置校验工具（Universe 治理第 1 批 · D10=a）。

用途
----
任何研究实验的 `universe.json` / `manifest.json` 在跑之前，**必须**先过这一关：

    python universe_guard.py --manifest output/research/<exp>/universe.json

校验内容
--------
1. 必填字段齐全且非空：`universe_id`、`pool_hash`、`pool_known_at`、`bias_flags`
2. `CURRENT_193_BACKFILL` 的 `pool_hash` **必须**等于当前 `universe.py` 的 md5
   （受管值 `2611eea3595cd6cdae9288fba09731d3`；2026-10-03 **非成分改动**后重钉，成分层指纹
   `pool_snapshot.MANAGED_ROSTER_HASH` 未变；历史值 `d68ea7bc…`/`82fb30ca…`/`ede6b6f4…`
   仅存于冻结警示与既有 manifest）
3. 声称 PIT（`universe_id` 含 `POOL_SNAPSHOT`/`PIT`，或 `is_pit=true`）时，
   **必须**给 `snapshot_id`，且该 snapshot_id 必须存在于 `chain.jsonl`
4. `pool_hash` 必须是合法 md5（32 位十六进制）

任一项不通过 → **非零退出**。

只读保证
--------
本工具**不修改任何数据**：只读 JSON 与 `chain.jsonl`。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pool_snapshot import (  # noqa: E402
    MANAGED_POOL_HASH,
    default_paths,
    read_chain,
    universe_file_hash,
)

#: 允许的 universe_id 枚举（新增必须同步本表，避免拼写漂移绕过校验）。
KNOWN_UNIVERSE_IDS: tuple[str, ...] = (
    "CURRENT_193_BACKFILL",
    "EXPANDED_THEME_UNIVERSE",
    "POOL_SNAPSHOT_UNIVERSE",
    "ALL_A_CONTROL",
    "PRODUCTION_TOP10_SANITY",
)

#: 需要 PIT 快照背书的 universe_id。
PIT_UNIVERSE_IDS: tuple[str, ...] = ("POOL_SNAPSHOT_UNIVERSE",)

REQUIRED_FIELDS: tuple[str, ...] = ("universe_id", "pool_hash", "pool_known_at", "bias_flags")

_MD5_RE = re.compile(r"^[0-9a-f]{32}$")
_DATE_RE = re.compile(r"^(?:\d{8}|\d{4}-\d{2}-\d{2})$")

#: 以当前静态池回填历史的 universe —— 必须带偏差标记。
BACKFILL_UNIVERSE_IDS: tuple[str, ...] = ("CURRENT_193_BACKFILL", "PRODUCTION_TOP10_SANITY")


class UniverseGuardError(RuntimeError):
    """manifest 不合规。"""


def _as_mapping(doc: Any) -> Mapping[str, Any]:
    """兼容 `{...}` 与 `{"universe": {...}}` 两种写法。"""
    if not isinstance(doc, Mapping):
        raise UniverseGuardError(f"manifest 顶层必须是 JSON 对象，实际是 {type(doc).__name__}")
    for key in ("universe", "universe_spec", "meta", "experiment"):
        sub = doc.get(key)
        if isinstance(sub, Mapping) and "universe_id" in sub:
            merged = dict(doc)
            merged.update(sub)
            return merged
    return doc


def validate_universe_manifest(
    manifest: Mapping[str, Any] | str | Path,
    *,
    expected_pool_hash: str | None = None,
    chain_ids: set[str] | None = None,
    check_live_hash: bool = True,
    root: Path | str | None = None,
) -> list[str]:
    """返回**问题列表**（空 = 通过）。不抛异常，便于测试与批量调用。"""
    errors: list[str] = []
    if isinstance(manifest, (str, Path)):
        p = Path(manifest)
        if not p.exists():
            return [f"manifest 不存在: {p}"]
        try:
            manifest = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            return [f"manifest 解析失败: {type(exc).__name__}: {exc}"]
    try:
        m = _as_mapping(manifest)
    except UniverseGuardError as exc:
        return [str(exc)]

    # 1. 必填字段
    for f in REQUIRED_FIELDS:
        if f not in m:
            errors.append(f"缺少必填字段 `{f}`")
        elif m[f] in (None, "", [], {}):
            errors.append(f"字段 `{f}` 为空")

    uid = str(m.get("universe_id") or "")
    ph = str(m.get("pool_hash") or "")
    flags = m.get("bias_flags")

    # 2. universe_id 白名单
    if uid and uid not in KNOWN_UNIVERSE_IDS:
        errors.append(f"未知 universe_id `{uid}`；允许值 {list(KNOWN_UNIVERSE_IDS)}")

    # 3. pool_hash 形态
    if ph and not _MD5_RE.match(ph):
        errors.append(f"pool_hash 不是合法 md5: {ph!r}")

    # 4. CURRENT_193_BACKFILL 必须锁定当前 universe.py md5
    if uid in BACKFILL_UNIVERSE_IDS:
        want = expected_pool_hash or MANAGED_POOL_HASH
        if ph and ph != want:
            errors.append(
                f"`{uid}` 的 pool_hash={ph} 与受管 universe.py md5={want} 不一致（D10=a 强制）"
            )
        if isinstance(flags, list) and not flags:
            errors.append(f"`{uid}` 的 bias_flags 不得为空（必须标注选择/幸存者偏差）")

    # 5. pool_hash 与磁盘实时值
    if check_live_hash and ph:
        try:
            live = universe_file_hash(root)
        except Exception:
            live = None
        if live and live != ph:
            errors.append(f"pool_hash={ph} 与本机 universe.py md5={live} 不一致")

    # 6. PIT 必须有 snapshot_id 且在链上
    claims_pit = bool(m.get("is_pit")) or uid in PIT_UNIVERSE_IDS or "PIT" in uid.upper() or "SNAPSHOT" in uid.upper()
    sid = str(m.get("snapshot_id") or "")
    if claims_pit:
        if not sid:
            errors.append(f"`{uid}` 声称 PIT，但缺少 `snapshot_id`")
        elif chain_ids is not None and sid not in chain_ids:
            errors.append(f"`snapshot_id`={sid} 不在 chain.jsonl 中")
    elif sid and chain_ids is not None and sid not in chain_ids:
        errors.append(f"`snapshot_id`={sid} 不在 chain.jsonl 中")

    # 7. pool_known_at 形态
    pka = str(m.get("pool_known_at") or "")
    if pka and not _DATE_RE.match(pka):
        errors.append(f"pool_known_at 不是 YYYYMMDD 或 ISO 日期: {pka!r}")

    # 8. BIAS 警示引用（产物回填类必须引用 warning 文件）
    if uid in BACKFILL_UNIVERSE_IDS and not (m.get("bias_warning_ref") or m.get("bias_warning")):
        errors.append(f"`{uid}` 必须在 manifest 中提供 `bias_warning_ref`（指向 _BIAS_WARNING.md）")

    return errors


def load_chain_ids(root: Path | str | None = None) -> set[str]:
    try:
        rows = read_chain(default_paths(root))
    except Exception:
        return set()
    return {str(r.get("snapshot_id")) for r in rows if r.get("snapshot_id")}


def guard(
    manifest: Mapping[str, Any] | str | Path,
    *,
    root: Path | str | None = None,
    check_live_hash: bool = True,
) -> tuple[bool, list[str]]:
    errors = validate_universe_manifest(
        manifest,
        chain_ids=load_chain_ids(root),
        check_live_hash=check_live_hash,
        root=root,
    )
    return (not errors), errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Universe hash 前置校验（只读）")
    ap.add_argument("--manifest", required=True, help="universe.json 或实验 manifest.json")
    ap.add_argument("--json", action="store_true", dest="as_json", help="以 JSON 输出")
    ap.add_argument("--no-live-hash", action="store_true", help="跳过与本机 universe.py 的比对")
    ap.add_argument("--ranking", action="store_true",
                    help="按 Ranking Snapshot 研究声明校验（universe_id=RANKING_PIT）")
    args = ap.parse_args(argv)

    if args.ranking:
        ok, errors = guard_ranking(args.manifest)
    else:
        ok, errors = guard(args.manifest, check_live_hash=not args.no_live_hash)
    if args.as_json:
        print(json.dumps({"ok": ok, "errors": errors, "pool_hash_managed": MANAGED_POOL_HASH,
                          "mode": "ranking" if args.ranking else "universe"},
                         ensure_ascii=False, indent=2))
    else:
        if ok:
            print(f"[通过] {args.manifest}")
            print(f"  受管 pool_hash = {MANAGED_POOL_HASH}")
        else:
            print(f"[拒绝] {args.manifest}", file=sys.stderr)
            for e in errors:
                print(f"  - {e}", file=sys.stderr)
    return 0 if ok else 1




# ══════════════════════════════════════════════════════════════════════════
# 排序证据治理第 1 批（2026-09-19）：Ranking Snapshot 前置校验
# ══════════════════════════════════════════════════════════════════════════

#: 使用 PIT Ranking Snapshot 作为排序证据的 universe 类型。
RANKING_UNIVERSE_IDS: tuple[str, ...] = ("RANKING_PIT",)

#: 唯一可接受的证据状态。
EVIDENCE_PIT = "PIT_GENERATED"

#: 明确**拒绝**作为 alpha 研究输入的证据状态。
REJECTED_EVIDENCE_STATUS: tuple[str, ...] = ("NON_PIT_CONFLICTING_HISTORY",)

RANKING_REQUIRED_FIELDS: tuple[str, ...] = ("universe_id", "ranking_snapshot_id", "evidence_status")


def _ranking_chain_ids(root: Path | str | None) -> dict:
    """读 ranking_pit 链 → `{snapshot_id: record}`（只读）。"""
    try:
        import ranking_snapshot as rs  # noqa: PLC0415

        rows = rs.read_chain(rs.default_paths(root))
    except Exception:
        return {}
    return {str(r.get("snapshot_id")): r for r in rows}


def validate_ranking_manifest(
    manifest: Mapping[str, Any] | str | Path,
    *,
    root: Path | str | None = None,
    chain: dict | None = None,
) -> list[str]:
    """校验「引用 Ranking Snapshot 的研究声明」。返回问题列表（空 = 通过）。只读。"""
    errors: list[str] = []
    if isinstance(manifest, (str, Path)):
        p = Path(manifest)
        if not p.exists():
            return [f"manifest 不存在: {p}"]
        try:
            manifest = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            return [f"manifest 解析失败: {type(exc).__name__}: {exc}"]
    try:
        m = _as_mapping(manifest)
    except UniverseGuardError as exc:
        return [str(exc)]

    uid = str(m.get("universe_id") or "")
    if uid not in RANKING_UNIVERSE_IDS:
        errors.append(f"ranking 研究必须声明 universe_id ∈ {list(RANKING_UNIVERSE_IDS)}，实际 {uid!r}")

    for f in RANKING_REQUIRED_FIELDS:
        if m.get(f) in (None, "", [], {}):
            errors.append(f"缺少必填字段 `{f}`")

    sid = str(m.get("ranking_snapshot_id") or "")
    ev = str(m.get("evidence_status") or "")

    # 1. 拒绝冲突历史
    if ev in REJECTED_EVIDENCE_STATUS:
        errors.append(
            f"evidence_status={ev} 被拒绝：该来源为『历史系统输出不一致』，"
            f"不得作为 alpha 研究输入（见 SCORE_HISTORY_EVIDENCE_WARNING.md）"
        )
    elif ev and ev != EVIDENCE_PIT:
        errors.append(f"evidence_status={ev!r} 不是可接受值 {EVIDENCE_PIT!r}")

    # 2. 拒绝 FAILED 留痕
    if sid.upper().endswith(".FAILED") or "FAILED" in sid.upper():
        errors.append(f"ranking_snapshot_id={sid} 指向失败留痕，不得作为研究输入")

    # 3. 必须在链上
    if chain is None:
        chain = _ranking_chain_ids(root)
    rec = chain.get(sid) if sid else None
    if sid and not rec:
        errors.append(f"ranking_snapshot_id={sid} 不在 ranking_pit/chain.jsonl 中")

    # 4. pool_roster_hash 必须等于引用的 POOLSNAP 的 hash
    if rec:
        if str(rec.get("evidence_status")) != EVIDENCE_PIT:
            errors.append(f"链上 {sid} 的 evidence_status={rec.get('evidence_status')} != {EVIDENCE_PIT}")
        prh = rec.get("pool_roster_hash")
        p_sid = rec.get("pool_snapshot_id")
        pp = None
        if p_sid:
            try:
                import ranking_snapshot as rs  # noqa: PLC0415

                pp = rs.default_paths(root).pool_snapshot_dir / f"{p_sid}.parquet"
            except Exception:
                pp = None
        if pp is not None and Path(pp).exists():
            try:
                import pandas as pd  # noqa: PLC0415

                pdf = pd.read_parquet(pp)
                h = str(pdf["roster_hash"].astype(str).iloc[0])
                if h != prh:
                    errors.append(
                        f"链上 pool_roster_hash={prh} 与 {p_sid} 实际 roster_hash={h} 不一致"
                    )
            except Exception as exc:
                errors.append(f"无法校验 POOLSNAP {p_sid}: {type(exc).__name__}: {exc}")
        else:
            errors.append(f"引用的 POOLSNAP 不存在: {pp}")
        declared = m.get("pool_roster_hash")
        if declared and prh and str(declared) != str(prh):
            errors.append(f"manifest pool_roster_hash={declared} 与链上 {prh} 不一致")

    # 5. 研究声明里若引用了冲突历史，一并拒绝
    flags = m.get("bias_flags")
    if isinstance(flags, list) and any(str(x).upper() == "NON_PIT_CONFLICTING_HISTORY" for x in flags):
        errors.append("bias_flags 含 NON_PIT_CONFLICTING_HISTORY → 拒绝作为 alpha 研究输入")

    return errors


def guard_ranking(
    manifest: Mapping[str, Any] | str | Path,
    *,
    root: Path | str | None = None,
) -> tuple[bool, list[str]]:
    errors = validate_ranking_manifest(manifest, root=root)
    return (not errors), errors


if __name__ == "__main__":
    raise SystemExit(main())
