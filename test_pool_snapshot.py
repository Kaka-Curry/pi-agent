# -*- coding: utf-8 -*-
"""PIT 股票池快照基础设施 · 回归测试（Universe 治理第 1 批）。

覆盖用户要求的 8 项：
  1. 新建快照写入 193 成员 + 有效 roster hash
  2. 同日重复快照报错而不覆盖
  3. 链式 hash 校验能发现篡改
  4. amount 单位正确转换为人民币元
  5. 只导入完整历史名单日期，不导入不完整日期
  6. BIAS_WARNING.md 存在 + 必需文本 + 原 CSV mtime 不变
  7. universe_guard 通过 / 失败矩阵
  8. 现有测试与脚本不受影响（导入无副作用 + 生产池 md5 未被触碰）

测试全部在 `tmp_path` 里建快照目录/链/日志，**不写生产快照目录**。
`universe.py` 以真实文件为准（只读），因此 `MANAGED_POOL_HASH` 校验是真实的。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bias_warning  # noqa: E402
import pool_snapshot as ps  # noqa: E402
import universe_guard as ug  # noqa: E402


# ── 夹具 ────────────────────────────────────────────────────────────


@pytest.fixture()
def paths(tmp_path: Path) -> ps.PoolPaths:
    """隔离的快照目录/链/日志；`root` 仍是真实项目根（只读 universe.py）。"""
    return ps.PoolPaths(
        root=ROOT,
        snapshot_dir=tmp_path / "pool_snapshots",
        chain_path=tmp_path / "pool_pit" / "chain.jsonl",
        changelog_path=tmp_path / "pool_pit" / "CHANGELOG.md",
    )


@pytest.fixture()
def members() -> list[str]:
    codes, _ = ps.load_universe_members(ROOT)
    return codes


@pytest.fixture()
def market(members: list[str]) -> pd.DataFrame:
    """合成行情：`amount_20d_avg` 直接给**元**（`build_snapshot` 已经是转换后的入参）。"""
    return pd.DataFrame(
        {
            "ts_code": members,
            "close": [10.0 + i * 0.01 for i in range(len(members))],
            "amount_20d_avg": [1.0e8 + i * 1.0e6 for i in range(len(members))],
            "industry": ["半导体" if i % 2 else "元器件" for i in range(len(members))],
        }
    )


def _mk(paths: ps.PoolPaths, as_of: str, members, market, **kw):
    return ps.create_snapshot(as_of, paths, market=market, members=members, **kw)


# ── 1. 新建快照 ─────────────────────────────────────────────────────


def test_snapshot_has_live_member_count_and_valid_roster_hash(paths, members, market):
    """成员数随生产池（2026-09-20 起为 194），不硬编码。"""
    rec = _mk(paths, "20260919", members, market)
    assert rec["n_members"] == len(members) == ps.EXPECTED_MEMBER_COUNT
    assert rec["snapshot_id"] == "POOLSNAP-20260919"

    df = pd.read_parquet(paths.snapshot_file("20260919"))
    assert len(df) == len(members)
    assert sorted(df["ts_code"]) == sorted(members)
    # roster_hash 自洽
    assert rec["roster_hash"] == ps.roster_hash(members)
    assert set(df["roster_hash"].unique()) == {rec["roster_hash"]}
    # 首个快照：无前驱
    assert rec["prev_snapshot_id"] is None
    assert rec["prev_roster_hash"] is None


def test_snapshot_schema_and_contract_fields(paths, members, market):
    _mk(paths, "20260919", members, market)
    df = pd.read_parquet(paths.snapshot_file("20260919"))
    for col in ps.SNAPSHOT_COLUMNS:
        assert col in df.columns, f"缺少契约字段 {col}"
    # reason_in 初版规则：首次 = CURRENT_POOL_BASELINE
    assert set(df["reason_in"].unique()) == {ps.REASON_IN_BASELINE}
    # 全部 ACTIVE、active_to 为空
    assert set(df["status"].unique()) == {ps.STATUS_ACTIVE}
    assert df["active_to"].isna().all()
    # active_from = 首日
    assert set(df["active_from"].unique()) == {"20260919"}
    # D4=a 行业口径标记
    assert set(df["industry_source"].unique()) == {ps.INDUSTRY_SOURCE}
    assert not bool(df["industry_pit"].any())


def test_role_allowed_never_grants_core(paths, members, market):
    """D7=a：CORE 只能人工授予，系统绝不自动写进快照。"""
    _mk(paths, "20260919", members, market)
    df = pd.read_parquet(paths.snapshot_file("20260919"))
    for row in df["role_allowed"]:
        assert "CORE" not in list(row)
    assert set(ps.ROLE_ALLOWED_AUTO) == {"SWING", "TACTICAL", "WATCH"}


def test_snapshot_file_is_readonly(paths, members, market):
    _mk(paths, "20260919", members, market)
    mode = paths.snapshot_file("20260919").stat().st_mode & 0o777
    assert mode == 0o444, f"快照应为只读 444，实际 {oct(mode)}"


# ── 2. 同日重复 ─────────────────────────────────────────────────────


def test_duplicate_same_day_raises_and_does_not_overwrite(paths, members, market):
    _mk(paths, "20260919", members, market)
    f = paths.snapshot_file("20260919")
    before_bytes = f.read_bytes()
    before_mtime = f.stat().st_mtime

    with pytest.raises(ps.SnapshotAlreadyExists):
        _mk(paths, "20260919", members, market)

    assert f.read_bytes() == before_bytes, "同日重复必须不覆盖原字节"
    assert f.stat().st_mtime == before_mtime


def test_duplicate_raises_before_touching_chain(paths, members, market):
    _mk(paths, "20260919", members, market)
    n_before = len(ps.read_chain(paths))
    with pytest.raises(ps.SnapshotAlreadyExists):
        _mk(paths, "20260919", members, market)
    assert len(ps.read_chain(paths)) == n_before, "被拒绝的写入不得污染链"


def test_existing_file_is_not_silently_replaced_even_if_empty(paths, members, market):
    """即使目标是个空占位文件，也必须报错 —— 不假设内容可丢。"""
    paths.snapshot_dir.mkdir(parents=True, exist_ok=True)
    paths.snapshot_file("20260919").write_bytes(b"")
    with pytest.raises(ps.SnapshotAlreadyExists):
        _mk(paths, "20260919", members, market)


# ── 3. 链式校验与篡改检测 ───────────────────────────────────────────


def test_chain_links_two_snapshots(paths, members, market):
    r1 = _mk(paths, "20260919", members, market)
    r2 = _mk(paths, "20260920", members, market)
    assert r2["prev_snapshot_id"] == r1["snapshot_id"]
    assert r2["prev_roster_hash"] == r1["roster_hash"]
    assert r2["roster_hash"] == r1["roster_hash"]  # 同一名单
    assert ps.validate_chain(paths)["ok"] is True
    # 第二个快照的 reason_in = INHERITED
    df2 = pd.read_parquet(paths.snapshot_file("20260920"))
    assert set(df2["reason_in"].unique()) == {ps.REASON_IN_INHERITED}
    assert set(df2["active_from"].unique()) == {"20260919"}, "active_from 必须继承首日"


def test_new_member_gets_manual_add_and_own_active_from(paths, members, market):
    _mk(paths, "20260919", members, market)
    member_set = set(members)
    newcomers = [c for c in ("000725.SZ", "300308.SZ", "688256.SH") if c in member_set]
    assert newcomers, "夹具前提：样本池应含这几只"
    reduced = [c for c in members if c not in newcomers]

    m2 = market[market["ts_code"].isin(reduced)].copy()
    _mk(paths, "20260920", reduced, m2)

    m3 = market.copy()
    r3 = _mk(paths, "20260923", members, m3)
    assert set(r3["added"]) == set(newcomers)
    assert r3["removed"] == []

    df3 = pd.read_parquet(paths.snapshot_file("20260923")).set_index("ts_code")
    for c in newcomers:
        assert df3.at[c, "reason_in"] == "MANUAL_ADD"
        assert df3.at[c, "active_from"] == "20260923"
    # 老成员继承 20260919
    assert df3.at[reduced[0], "active_from"] == "20260919"


def test_chain_detects_tampered_snapshot_file(paths, members, market):
    _mk(paths, "20260919", members, market)
    f = paths.snapshot_file("20260919")
    os.chmod(f, 0o644)
    df = pd.read_parquet(f)
    df.loc[0, "ts_code"] = "999999.SZ"  # 篡改成员
    df.to_parquet(f, index=False)

    res = ps.validate_chain(paths)
    assert res["ok"] is False
    assert any("roster_hash" in i for i in res["issues"]), res["issues"]


def test_chain_detects_broken_prev_link(paths, members, market):
    _mk(paths, "20260919", members, market)
    _mk(paths, "20260920", members, market)
    rows = ps.read_chain(paths)
    rows[1]["prev_roster_hash"] = "0" * 64  # 断链
    paths.chain_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows) + "\n",
        encoding="utf-8",
    )
    res = ps.validate_chain(paths)
    assert res["ok"] is False
    assert any("prev_roster_hash" in i for i in res["issues"])


def test_chain_detects_duplicate_snapshot_id(paths, members, market):
    _mk(paths, "20260919", members, market)
    rows = ps.read_chain(paths)
    with open(paths.chain_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rows[0], ensure_ascii=False, sort_keys=True) + "\n")
    res = ps.validate_chain(paths)
    assert res["ok"] is False
    assert any("重复" in i for i in res["issues"])


def test_chain_detects_missing_snapshot_file(paths, members, market):
    _mk(paths, "20260919", members, market)
    paths.snapshot_file("20260919").unlink()
    res = ps.validate_chain(paths)
    assert res["ok"] is False
    assert any("文件缺失" in i for i in res["issues"])


# ── 4. amount 单位 ──────────────────────────────────────────────────


def test_amount_unit_converted_from_thousand_to_yuan(tmp_path: Path, members):
    """面板 amount 是千元；快照 amount_20d_avg 必须是人民币元（×1000）。"""
    p = tmp_path / "panel_long.parquet"
    dates = ["20260901", "20260902", "20260903"]
    rows = []
    for i, c in enumerate(members):
        for d in dates:
            rows.append(
                {"ts_code": c, "date": d, "close": 10.0, "amount": 1000.0 + i, "industry": "半导体"}
            )
    pd.DataFrame(rows).to_parquet(p, index=False)

    ctx = ps.load_market_context(members, "20260903", ROOT, panel_path=p)
    # 每只股票 3 天 amount 都是 1000+i（千元）→ 均值 = 1000+i
    got = ctx["amount_20d_avg"].tolist()
    assert got[0] == pytest.approx((1000.0) * 1000.0)  # 1,000 千元 = 1,000,000 元
    assert got[1] == pytest.approx((1001.0) * 1000.0)
    assert ctx["amount_20d_avg"].max() == pytest.approx((1000.0 + len(members) - 1) * 1000.0)
    assert ps.AMOUNT_UNIT_SOURCE == "thousand_CNY"
    assert ps.AMOUNT_UNIT_SNAPSHOT == "CNY"


def test_amount_window_is_last_20_sessions(tmp_path: Path, members):
    """窗口取最近 20 个交易日；更早的日期不得混入。"""
    p = tmp_path / "panel_long.parquet"
    rows = []
    for i, c in enumerate(members):
        for j in range(30):  # 30 个交易日
            rows.append(
                {
                    "ts_code": c,
                    "date": f"2026{j:04d}",
                    "close": 10.0,
                    # 最早 10 天给 1.0（千元），最近 20 天给 100.0（千元）
                    "amount": 1.0 if j < 10 else 100.0,
                    "industry": "半导体",
                }
            )
    pd.DataFrame(rows).to_parquet(p, index=False)
    ctx = ps.load_market_context(members, "20260029", ROOT, panel_path=p)
    assert ctx["amount_20d_avg"].iloc[0] == pytest.approx(100.0 * 1000.0)


def test_liquidity_threshold_constant_is_50m_yuan():
    assert ps.LIQUIDITY_THRESHOLD_YUAN == 50_000_000.0


def test_require_exact_date_rejects_non_trading_day(tmp_path: Path, members):
    """快照 `as_of` 必须是行情数据日 —— 否则拒绝，避免把陈旧行情写成当日快照。"""
    p = tmp_path / "panel_long.parquet"
    rows = []
    for c in members:
        for d in ("20260917", "20260918"):
            rows.append({"ts_code": c, "date": d, "close": 10.0, "amount": 5000.0, "industry": "半导体"})
    pd.DataFrame(rows).to_parquet(p, index=False)

    with pytest.raises(ps.MarketDataUnavailable) as ei:
        ps.load_market_context(members, "20260919", ROOT, panel_path=p, require_exact_date=True)
    assert "20260919" in str(ei.value) and "20260918" in str(ei.value)

    # 显式允许才回退到最近可用日
    ctx = ps.load_market_context(members, "20260919", ROOT, panel_path=p, require_exact_date=False)
    assert len(ctx) == len(members)


# ── 5. 历史导入 ─────────────────────────────────────────────────────


def _write_legacy_csv(root: Path, d: str, codes) -> Path:
    out = root / "output" / "_archive" / "dated"
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"signal_demo_all_{d}.csv"
    pd.DataFrame({"ts_code": list(codes)}).to_csv(p, index=False)
    return p


def test_discover_legacy_only_returns_complete_roster_dates(tmp_path: Path, members):
    r = tmp_path
    _write_legacy_csv(r, "20260819", members[:5])
    _write_legacy_csv(r, "20260820", members[:5])
    # 落在排除区间（2026-05-23 ~ 2026-08-18）——即使文件存在且有名单，也必须不返回
    _write_legacy_csv(r, "20260601", members[:7])
    _write_legacy_csv(r, "20260715", members[:9])
    # 早于下界
    _write_legacy_csv(r, "20260101", members[:3])
    # 无名单（空文件）
    _write_legacy_csv(r, "20260821", [])

    got = ps.discover_legacy_rosters(r)
    assert set(got) == {"20260819", "20260820"}, got
    assert "20260601" not in got and "20260715" not in got
    assert ps.NO_ROSTER_RANGE == ("20260523", "20260818")


def test_legacy_import_end_to_end_uses_legacy_backfill(tmp_path: Path, members, monkeypatch):
    r = tmp_path / "proj"
    r.mkdir()
    # 假 universe.py（193 只）→ 与 EXPECTED_MEMBER_COUNT 一致
    body = "CANDIDATE_STOCKS = [\n" + "".join(f'    ("{c}", "{c}"),\n' for c in members) + "]\n"
    body += "CANDIDATE_TS_CODES = [c for c, _ in CANDIDATE_STOCKS]\n"
    body += "STOCK_NAME_MAP = dict(CANDIDATE_STOCKS)\n"
    body += "def theme_tags_for(c):\n    return ['T']\n"
    (r / "universe.py").write_text(body, encoding="utf-8")
    monkeypatch.setattr(ps, "MANAGED_POOL_HASH", ps.file_md5(r / "universe.py"))

    _write_legacy_csv(r, "20260819", members[:5])
    _write_legacy_csv(r, "20260820", members[:5])
    _write_legacy_csv(r, "20260601", members[:7])  # 必须被排除

    paths = ps.PoolPaths(
        root=r,
        snapshot_dir=r / "data" / "pool_snapshots",
        chain_path=r / "output" / "research" / "pool_pit" / "chain.jsonl",
        changelog_path=r / "output" / "research" / "pool_pit" / "CHANGELOG.md",
    )
    mkt = pd.DataFrame(
        {"ts_code": members, "close": 1.0, "amount_20d_avg": 1e8, "industry": "半导体"}
    )
    res = ps.import_legacy_snapshots(paths, market=mkt)

    assert res["n_imported"] == 2
    assert {x["as_of"] for x in res["imported"]} == {"20260819", "20260820"}
    assert not (r / "data" / "pool_snapshots" / "POOLSNAP-20260601.parquet").exists()

    df = pd.read_parquet(paths.snapshot_file("20260819"))
    assert set(df["reason_in"].unique()) == {ps.REASON_IN_LEGACY}
    assert set(df["provenance"].unique()) == {ps.PROVENANCE_LEGACY}
    assert set(df["membership_confidence"].unique()) == {ps.CONFIDENCE_LEGACY}
    assert ps.validate_chain(paths, expected_count=None)["ok"] is True

    # CHANGELOG 必须有 INCOMPLETE_MEMBERSHIP / NO_RECORD 两段
    txt = paths.changelog_path.read_text(encoding="utf-8")
    assert "INCOMPLETE_MEMBERSHIP" in txt and "NO_RECORD" in txt
    assert ps.LEGACY_SOURCE_TAG == "LEGACY_SIGNAL_DEMO_ALL"


def test_legacy_import_is_idempotent(tmp_path: Path, members, monkeypatch):
    r = tmp_path / "proj2"
    r.mkdir()
    body = "CANDIDATE_STOCKS = [\n" + "".join(f'    ("{c}", "{c}"),\n' for c in members) + "]\n"
    body += "CANDIDATE_TS_CODES = [c for c, _ in CANDIDATE_STOCKS]\nSTOCK_NAME_MAP = dict(CANDIDATE_STOCKS)\n"
    body += "def theme_tags_for(c):\n    return ['T']\n"
    (r / "universe.py").write_text(body, encoding="utf-8")
    monkeypatch.setattr(ps, "MANAGED_POOL_HASH", ps.file_md5(r / "universe.py"))
    _write_legacy_csv(r, "20260819", members[:5])

    paths = ps.PoolPaths(
        root=r,
        snapshot_dir=r / "data" / "pool_snapshots",
        chain_path=r / "output" / "research" / "pool_pit" / "chain.jsonl",
        changelog_path=r / "output" / "research" / "pool_pit" / "CHANGELOG.md",
    )
    mkt = pd.DataFrame({"ts_code": members, "close": 1.0, "amount_20d_avg": 1e8, "industry": "半导体"})
    a = ps.import_legacy_snapshots(paths, market=mkt)
    b = ps.import_legacy_snapshots(paths, market=mkt)
    assert a["n_imported"] == 1
    assert b["n_imported"] == 0
    assert b["skipped"][0]["reason"] == "SNAPSHOT_ALREADY_EXISTS"
    assert ps.validate_chain(paths)["ok"] is True


def test_failed_marker_written_on_real_error(paths, members, monkeypatch):
    """写入失败必须落 .FAILED 且含真实错误 —— 绝不静默跳过。"""
    def boom(*a, **k):
        raise RuntimeError("模拟磁盘故障")

    monkeypatch.setattr(ps.pd.DataFrame, "to_parquet", boom)
    with pytest.raises(RuntimeError):
        _mk(paths, "20260919", members, market=None if False else pd.DataFrame(
            {"ts_code": members, "close": 1.0, "amount_20d_avg": 1e8, "industry": "半导体"}
        ))
    marker = paths.failed_file("20260919")
    assert marker.exists()
    txt = marker.read_text(encoding="utf-8")
    assert "RuntimeError" in txt and "模拟磁盘故障" in txt
    assert not paths.snapshot_file("20260919").exists(), "失败时不得留下半个快照"


def test_universe_hash_mismatch_blocks_snapshot(paths, members, market, monkeypatch):
    """D10=a：universe.py hash 不符必须报错，不生成快照。"""
    monkeypatch.setattr(ps, "MANAGED_POOL_HASH", "0" * 32)
    with pytest.raises(ps.UniverseHashMismatch):
        _mk(paths, "20260919", members, market)
    assert not paths.snapshot_file("20260919").exists()


def test_pool_size_drift_blocks_snapshot(paths, members, market, monkeypatch):
    """生产路径（不传 members）必须卡住池规模漂移。"""
    monkeypatch.setattr(ps, "EXPECTED_MEMBER_COUNT", 999)
    with pytest.raises(ps.PoolSnapshotError):
        ps.create_snapshot("20260919", paths, market=market)
    assert not paths.snapshot_file("20260919").exists()


def test_production_path_defaults_to_live_pool(paths, members, market):
    """不传 members 时必须走生产池（193）+ CURRENT_POOL_BASELINE。"""
    rec = ps.create_snapshot("20260919", paths, market=market)
    assert rec["n_members"] == ps.EXPECTED_MEMBER_COUNT
    assert rec["provenance"] == ps.PROVENANCE_PRODUCTION
    assert rec["membership_confidence"] == ps.CONFIDENCE_LIVE
    df = pd.read_parquet(paths.snapshot_file("20260919"))
    assert set(df["reason_in"].unique()) == {ps.REASON_IN_BASELINE}


# ── 6. BIAS_WARNING ─────────────────────────────────────────────────


def _fingerprint(p: Path) -> tuple:
    st = p.stat()
    return (st.st_mtime_ns, st.st_size)


def test_bias_warning_files_exist_and_contain_required_text():
    for rel in bias_warning.WARNED_ARTIFACTS:
        warn = (ROOT / rel).parent / bias_warning.WARNING_FILENAME
        assert warn.exists(), f"缺少警示文件: {warn}"
        txt = warn.read_text(encoding="utf-8")
        for phrase in bias_warning.required_phrases():
            assert phrase in txt, f"{warn} 缺少必需文本: {phrase!r}"
        # 只读
        assert warn.stat().st_mode & 0o777 == 0o444


def test_bias_warning_covers_all_four_artifacts():
    assert len(bias_warning.WARNED_ARTIFACTS) == 4
    for rel in (
        "data/rec_backfill_topN.csv",
        "output/paper_ab_picks.csv",
        "output/ml_weight_scan_daily.csv",
        "output/flag_needle_ledger.csv",
    ):
        assert rel in bias_warning.WARNED_ARTIFACTS
        # 每个产物所在目录都有一份警示
        assert ((ROOT / rel).parent / bias_warning.WARNING_FILENAME).exists()


def test_bias_warning_generation_never_touches_original_csvs():
    targets = [ROOT / r for r in bias_warning.WARNED_ARTIFACTS]
    for t in targets:
        assert t.exists(), f"原 CSV 应存在: {t}"
    before = {t: _fingerprint(t) for t in targets}

    bias_warning.write_bias_warnings(ROOT)          # 幂等（文件已在）
    bias_warning.write_bias_warnings(ROOT, dry_run=True)

    after = {t: _fingerprint(t) for t in targets}
    assert before == after, "生成警示绝不允许改动原 CSV 的 mtime/size"


def test_bias_warning_content_has_pool_hash_and_dates():
    """冻结警示文件里嵌的是**冻结时点**的 hash；池变更后不得回填改写它们。"""
    txt = (ROOT / "output" / bias_warning.WARNING_FILENAME).read_text(encoding="utf-8")
    assert bias_warning.POOL_HASH_FROZEN_WARNING in txt
    assert bias_warning.POOL_HASH_LIVE != bias_warning.POOL_HASH_FROZEN_WARNING, \
        "2026-09-20 池变更后，live 与 frozen hash 必须不同"
    assert bias_warning.POOL_KNOWN_AT in txt          # 2026-08-28
    assert "2026-05-23" in txt
    assert "92.7%" in txt


# ── 7. universe_guard ───────────────────────────────────────────────


def _valid_backfill_manifest(**over) -> dict:
    m = {
        "universe_id": "CURRENT_193_BACKFILL",
        "pool_hash": ps.MANAGED_POOL_HASH,
        "pool_known_at": "2026-08-28",
        "bias_flags": ["SURVIVORSHIP", "SELECTION", "UNIVERSE_BETA", "INDUSTRY_NON_PIT"],
        "bias_warning_ref": "output/_BIAS_WARNING.md",
    }
    m.update(over)
    return m


def test_guard_passes_on_valid_backfill_manifest():
    assert ug.validate_universe_manifest(_valid_backfill_manifest(), chain_ids=set()) == []


def test_guard_fails_on_hash_mismatch():
    errs = ug.validate_universe_manifest(_valid_backfill_manifest(pool_hash="deadbeef" * 4), chain_ids=set())
    assert errs and any("pool_hash" in e for e in errs)


def test_guard_fails_on_missing_pool_known_at():
    m = _valid_backfill_manifest()
    del m["pool_known_at"]
    errs = ug.validate_universe_manifest(m, chain_ids=set())
    assert any("pool_known_at" in e for e in errs)


def test_guard_fails_on_missing_bias_flags():
    errs = ug.validate_universe_manifest(_valid_backfill_manifest(bias_flags=[]), chain_ids=set())
    assert any("bias_flags" in e for e in errs)


def test_guard_fails_when_pit_missing_snapshot_id():
    m = {
        "universe_id": "POOL_SNAPSHOT_UNIVERSE",
        "pool_hash": ps.MANAGED_POOL_HASH,
        "pool_known_at": "2026-09-18",
        "bias_flags": ["INDUSTRY_NON_PIT"],
    }
    errs = ug.validate_universe_manifest(m, chain_ids={"POOLSNAP-20260918"})
    assert any("snapshot_id" in e for e in errs)


def test_guard_passes_when_pit_has_live_snapshot_id():
    m = {
        "universe_id": "POOL_SNAPSHOT_UNIVERSE",
        "pool_hash": ps.MANAGED_POOL_HASH,
        "pool_known_at": "2026-09-18",
        "bias_flags": ["INDUSTRY_NON_PIT"],
        "snapshot_id": "POOLSNAP-20260918",
        "is_pit": True,
    }
    assert ug.validate_universe_manifest(m, chain_ids={"POOLSNAP-20260918"}) == []


def test_guard_fails_on_unknown_snapshot_id():
    m = dict(_valid_backfill_manifest(), snapshot_id="POOLSNAP-19990101")
    errs = ug.validate_universe_manifest(m, chain_ids={"POOLSNAP-20260918"})
    assert any("不在 chain.jsonl" in e for e in errs)


def test_guard_fails_on_unknown_universe_id():
    errs = ug.validate_universe_manifest(_valid_backfill_manifest(universe_id="MADE_UP"), chain_ids=set())
    assert any("未知 universe_id" in e for e in errs)


def test_guard_requires_bias_warning_ref_for_backfill():
    m = _valid_backfill_manifest()
    del m["bias_warning_ref"]
    errs = ug.validate_universe_manifest(m, chain_ids=set())
    assert any("bias_warning_ref" in e for e in errs)


def test_guard_accepts_wrapped_manifest():
    wrapped = {"experiment_id": "x", "universe": _valid_backfill_manifest()}
    assert ug.validate_universe_manifest(wrapped, chain_ids=set()) == []


def test_guard_cli_nonzero_exit_on_bad_manifest(tmp_path: Path):
    p = tmp_path / "universe.json"
    p.write_text(json.dumps({"universe_id": "CURRENT_193_BACKFILL"}), encoding="utf-8")
    assert ug.main(["--manifest", str(p)]) == 1
    assert ug.main(["--manifest", str(p), "--json"]) == 1


def test_guard_check_missing_file(tmp_path: Path):
    errs = ug.validate_universe_manifest(tmp_path / "nope.json")
    assert errs and "不存在" in errs[0]


# ── 8. 不影响现有系统 ───────────────────────────────────────────────


def test_reading_universe_module_has_no_side_effects(tmp_path: Path):
    """读取 universe.py 不得改动它（只读保证）。"""
    f = ROOT / "universe.py"
    before = (f.stat().st_mtime_ns, ps.file_md5(f))
    codes, names = ps.load_universe_members(ROOT)
    ps.theme_tags_for(codes[:5], ROOT)
    ps.universe_file_hash(ROOT)
    after = (f.stat().st_mtime_ns, ps.file_md5(f))
    assert before == after
    assert len(codes) == len(names) == ps.EXPECTED_MEMBER_COUNT


def test_modules_import_cleanly():
    for mod in (ps, ug, bias_warning):
        assert mod is not None


def test_snapshot_columns_contract_is_stable():
    """契约字段集合一旦放宽就说明有人默默删字段。"""
    must = {
        "as_of", "snapshot_id", "ts_code", "name", "active_from", "active_to",
        "status", "reason_in", "reason_out", "role_allowed", "theme_tags", "industry",
        "amount_20d_avg", "close", "roster_hash", "prev_snapshot_id", "prev_roster_hash",
        "saved_at", "rule_version",
    }
    assert must.issubset(set(ps.SNAPSHOT_COLUMNS))


def test_roster_hash_ignores_order_and_duplicates():
    a = ps.roster_hash(["b", "a", "c"])
    b = ps.roster_hash(["c", "a", "b", "a"])
    assert a == b
    assert a != ps.roster_hash(["a", "b", "d"])
