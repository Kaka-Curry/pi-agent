# -*- coding: utf-8 -*-
"""Universe 193/195 待对账状态 · 守护测试（P4，2026-09-20 Kaka 授权）。

目的：让「193 基线 vs 195 运行池」这个**未对账状态**不能被静默遗忘。
本测试断言 `data/universe_migration_status.json` 与**事实**一致：

  1. 标记 `UNIVERSE_MIGRATION_PENDING_RECONCILIATION` 与两侧数字自洽
     （两侧不等 ⇒ flag 必须为 true；两侧相等 ⇒ flag 必须为 false）
  2. `CANDIDATE_UNIVERSE` 与 `universe.py` 实际成员数、md5 一致
  3. `BASELINE_UNIVERSE` 与 PIT 链末条 `n_members` / `roster_hash` 一致
  4. 运行侧耦合常量（`pool_snapshot.EXPECTED_MEMBER_COUNT` / `MANAGED_POOL_HASH`）与
     `CANDIDATE_UNIVERSE` 一致

★ 只读：本测试不写任何快照、不改任何池文件。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pool_snapshot as ps  # noqa: E402
import universe as U  # noqa: E402

STATUS_PATH = ROOT / "data" / "universe_migration_status.json"
CHAIN_PATH = ROOT / "output" / "research" / "pool_pit" / "chain.jsonl"


def _status() -> dict:
    assert STATUS_PATH.is_file(), f"缺少 {STATUS_PATH.relative_to(ROOT)}（P4 标记必须落盘）"
    return json.loads(STATUS_PATH.read_text(encoding="utf-8"))


def _chain_tail() -> dict:
    assert CHAIN_PATH.is_file(), f"缺少 {CHAIN_PATH.relative_to(ROOT)}"
    lines = [ln for ln in CHAIN_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert lines, "PIT 链为空"
    return json.loads(lines[-1])


def test_flag_is_self_consistent():
    d = _status()
    base, cand = d["BASELINE_UNIVERSE"], d["CANDIDATE_UNIVERSE"]
    flag = d["UNIVERSE_MIGRATION_PENDING_RECONCILIATION"]
    assert isinstance(base, int) and isinstance(cand, int)
    if base != cand:
        assert flag is True, "两侧不等却未打待对账标记 → 会把 193/195 混用"
    else:
        assert flag is False, "两侧已相等，标记应复核后置 false（避免永远挂着）"
    assert d["CURRENT_PIT_BASELINE"] == base
    assert d["CANDIDATE_UNIVERSE_PENDING"] == cand


def test_candidate_matches_universe_module():
    d = _status()
    cand = d["candidate"]
    n = len(U.CANDIDATE_STOCKS)
    assert cand["n_members"] == d["CANDIDATE_UNIVERSE"] == n, (
        f"universe.py 实际 {n} 只 != 标记 {cand['n_members']}；"
        "池变更后必须同步 universe_migration_status.json"
    )
    live_md5 = ps.file_md5(ROOT / "universe.py")
    assert cand["universe_py_md5"] == live_md5, (
        "universe.py 已变更 → 标记里的 md5 失效，需重新对账并更新"
    )
    # 新增成员必须真的在池里（防止标记与池内容脱节）
    # `CANDIDATE_STOCKS` 是 (ts_code, name) 的 list
    codes = {x[0] if isinstance(x, (tuple, list)) else x for x in U.CANDIDATE_STOCKS}
    for row in cand["added"]:
        assert row["ts_code"] in codes, f"{row['ts_code']} 不在当前池中"
    assert len(codes) == n


def test_baseline_matches_pit_chain_tail():
    d = _status()
    tail = _chain_tail()
    assert d["BASELINE_UNIVERSE"] == tail["n_members"], (
        f"PIT 链末条 n_members={tail['n_members']} != 标记基线 "
        f"{d['BASELINE_UNIVERSE']} → 对账状态已变，必须重跑"
    )
    assert d["baseline"]["roster_hash"] == tail["roster_hash"]
    assert d["baseline"]["snapshot_id"] == tail["snapshot_id"]


def test_runtime_coupling_constants_follow_candidate():
    """运行侧（pool_snapshot）必须跟**候选池**，不得跟基线 —— 但基线未对账这件事由 flag 承担。"""
    d = _status()
    assert ps.EXPECTED_MEMBER_COUNT == d["CANDIDATE_UNIVERSE"]
    assert ps.MANAGED_POOL_HASH == d["candidate"]["universe_py_md5"]


def test_must_not_invariants_present():
    """禁止项必须写进标记文件，避免只有口头约定。"""
    d = _status()
    joined = " ".join(d["must_not"])
    assert "PIT 快照" in joined and "禁止回填" in joined or "禁止" in joined
    assert d["ui_display"]["CURRENT_PIT_BASELINE"] == d["BASELINE_UNIVERSE"]
    assert d["ui_display"]["CANDIDATE_UNIVERSE_PENDING"] == d["CANDIDATE_UNIVERSE"]
