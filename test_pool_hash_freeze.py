"""池指纹冻结的**单点守护**（2026-10-05 新增）。

背景
----
`universe.py` 的 md5 曾被硬编码在 4 个测试文件里。2026-10-03 的**非成分**改动
（`300223.SZ` 简称 北京君正→君正股份 + 一处注释）让 24 个用例同时失败，真因被埋在
零散失败里；而这 24 个失败又制造了「为了绿测试而重钉 hash」的压力，长期会侵蚀守卫本身。

本文件把「池没被换掉」收敛成**一处**判定，并显式区分两层：

  · 成分层 `MANAGED_ROSTER_HASH` —— **权威**。只吃成员代码集合，
    抗简称 / 注释 / 格式 / 排序等行政性改字；本层一变即为真池变更，必须人工对账。
  · 文件层 `MANAGED_POOL_HASH`     —— **完整性**。吃整文件字节，对任何改动都敏感。

规则：**文件层变更不等于池变更**。文件层漂移必须由本文件一处报出，
不得再散落硬编码字面量到其它测试里（由 `test_no_test_file_hardcodes_live_pool_hash` 守住）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bias_warning as bw  # noqa: E402
import pool_snapshot as ps  # noqa: E402
import universe_guard as ug  # noqa: E402
import universe as U  # noqa: E402

CHAIN = ROOT / "output" / "research" / "pool_pit" / "chain.jsonl"
MIGRATION_STATUS = ROOT / "data" / "universe_migration_status.json"

#: 已知的池 md5 沿革（193 → 194 → 195 → 2026-10-03 非成分重钉）。
#: 允许作为**历史值**出现在产物 / 回执 / 测试里；但**活值**不得被其它测试硬编码。
KNOWN_POOL_HASHES = {
    "d68ea7bc304b2302ecad03a5abb0f9dd",  # 193 池
    "82fb30ca468cbdb3ddf079b6ca399f2f",  # 194（+300661.SZ）
    "ede6b6f46678847149e94dfee989c6a2",  # 195（+603156.SH，2026-09-20）
    "2611eea3595cd6cdae9288fba09731d3",  # 2026-10-03 非成分改动后
}

#: 允许硬编码**历史** md5 的测试文件（它们把历史审计事实钉死，属刻意的强约束）。
HISTORICAL_LITERAL_ALLOWED = {
    "test_universe_beta_decompose.py",
    "test_pool_hash_freeze.py",
}


def _chain_tail() -> dict:
    rows = [
        json.loads(l)
        for l in CHAIN.read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]
    assert rows, "PIT 链为空"
    return rows[-1]


def _live_codes() -> list[str]:
    return [r[0] if isinstance(r, (tuple, list)) else r for r in U.CANDIDATE_STOCKS]


# ══ 1. 两层各自与活文件自洽 ═════════════════════════════════════════


def test_file_layer_matches_live_universe():
    """文件层：唯一权威常量必须等于**活** universe.py 的 md5。

    这是 2026-10-03 漂移被埋成 24 个失败的根源断言；现在只在这里报一次。
    """
    live = ps.file_md5(ROOT / "universe.py")
    assert live == ps.MANAGED_POOL_HASH, (
        f"universe.py 已被改动：活 md5={live} != MANAGED_POOL_HASH={ps.MANAGED_POOL_HASH}。\n"
        "处置顺序（不可颠倒）：\n"
        "  1) 先看下面 test_membership_layer_* 是否仍然通过 —— 通过说明是**非成分**改动；\n"
        "  2) 通过 → 复核后重钉 MANAGED_POOL_HASH（并同步 bias_warning.POOL_HASH_LIVE 与\n"
        "     data/universe_migration_status.json::candidate.universe_py_md5）；\n"
        "  3) 不通过 → 这是**真池变更**，必须走人工对账（禁止直接重钉）。"
    )


def test_membership_layer_matches_live_universe():
    """成分层：权威指纹必须等于活成员集合的 roster_hash。"""
    codes = _live_codes()
    assert len(codes) == ps.EXPECTED_MEMBER_COUNT, (
        f"成员数 {len(codes)} != EXPECTED_MEMBER_COUNT {ps.EXPECTED_MEMBER_COUNT}"
    )
    assert not any(isinstance(r, str) for r in U.CANDIDATE_STOCKS), \
        "CANDIDATE_STOCKS 必须是 (ts_code, name) 元组列表"
    got = ps.roster_hash(codes)
    assert got == ps.MANAGED_ROSTER_HASH, (
        f"★ 成分层指纹变了：{got} != {ps.MANAGED_ROSTER_HASH}\n"
        "这意味着**真实池变更**（增删成员），不是简称/注释那种行政改动 —— 必须人工对账，"
        "禁止把它当作「重钉一下就好」。"
    )


# ══ 2. 成分层与 PIT 链对齐（最强的反偷换检查）════════════════════════


def test_membership_layer_matches_pit_chain_tail():
    """成分层必须与 PIT 链末条 roster_hash 逐字相同。

    这条比文件 md5 强：链是 append-only 的，绕不过；文件层怎么改字都动不了它。
    """
    tail = _chain_tail()
    assert tail["roster_hash"] == ps.MANAGED_ROSTER_HASH, (
        f"活池成分 != PIT 链末条成分（链 {tail['snapshot_id']}）："
        f"{ps.MANAGED_ROSTER_HASH} != {tail['roster_hash']}"
    )
    assert tail["n_members"] == ps.EXPECTED_MEMBER_COUNT


def test_pit_chain_tail_pool_hash_is_a_recorded_historical_value():
    """链末条的 pool_hash 是**历史事实**，必须仍是已知沿革之一。

    ⇒ 证明我们**没有**为了绿测试去改写 append-only 的链（那才是真正不可接受的）。
    """
    tail = _chain_tail()
    assert tail["pool_hash"] in KNOWN_POOL_HASHES, (
        f"链末条 pool_hash={tail['pool_hash']} 不在已知沿革内 —— 链可能被改写，属严重违规"
    )


# ══ 3. 活常量在模块 / 声明文件之间一致 ═══════════════════════════════


def test_live_constants_agree_across_modules():
    """所有「当前值」声明必须指向同一个值，不得各写各的。"""
    assert bw.POOL_HASH_LIVE == ps.MANAGED_POOL_HASH, \
        "bias_warning.POOL_HASH_LIVE 与 pool_snapshot.MANAGED_POOL_HASH 不一致"
    assert ug.MANAGED_POOL_HASH == ps.MANAGED_POOL_HASH

    st = json.loads(MIGRATION_STATUS.read_text(encoding="utf-8"))
    assert st["candidate"]["universe_py_md5"] == ps.MANAGED_POOL_HASH, \
        "universe_migration_status.json 的 candidate.universe_py_md5 未随重钉同步"

    # 历史值必须与活值不同（否则「拆分 live/frozen」的语义就塌了）
    assert ps.MANAGED_POOL_HASH != bw.POOL_HASH_FROZEN_WARNING


def test_migration_status_records_membership_unchanged():
    """2026-10-03 的重钉必须**留痕**：明确写成非成分改动，并给出 roster 证据。"""
    st = json.loads(MIGRATION_STATUS.read_text(encoding="utf-8"))
    rec = st["hash_reconciliation_20261003"]
    assert rec["change"]["is_membership_change"] is False
    ev = rec["change"]["membership_evidence"]
    assert ev["roster_identical"] is True
    assert ev["roster_hash_live"] == ps.MANAGED_ROSTER_HASH
    assert ev["added_since_poolsnap_20260918"] == ["300661.SZ", "603156.SH"]
    assert ev["removed_since_poolsnap_20260918"] == []
    assert rec["change"]["new_pool_hash"] == ps.MANAGED_POOL_HASH
    assert rec["change"]["prev_pool_hash"] != ps.MANAGED_POOL_HASH


# ══ 4. 防回归：字面量不得再扩散 ═════════════════════════════════════


def test_no_test_file_hardcodes_live_pool_hash():
    """**回归守卫**：除本文件外，任何测试都不得硬编码活 md5。

    这就是 2026-10-03 塌成 24 个失败的根因 —— 4 个文件各存一份字面量。
    统一引用常量后，同类漂移只会由 `test_file_layer_matches_live_universe` 一处报出。
    """
    offenders = []
    for p in sorted(ROOT.glob("test_*.py")):
        if p.name in HISTORICAL_LITERAL_ALLOWED:
            continue
        txt = p.read_text(encoding="utf-8")
        if ps.MANAGED_POOL_HASH in txt:
            offenders.append(p.name)
    assert not offenders, (
        f"以下测试硬编码了活 md5 {ps.MANAGED_POOL_HASH}，请改为引用 "
        f"pool_snapshot.MANAGED_POOL_HASH：{offenders}"
    )


def test_historical_fact_stays_pinned_literally():
    """与之相反：历史审计事实必须**继续钉死字面值**，不得被改成跟随活常量。"""
    txt = (ROOT / "test_universe_beta_decompose.py").read_text(encoding="utf-8")
    assert "ede6b6f46678847149e94dfee989c6a2" in txt, (
        "历史迁移值应钉死在 test_universe_beta_decompose.py 里；"
        "若改成 ps.MANAGED_POOL_HASH，历史记录会随每次重钉「漂移」而失真"
    )
