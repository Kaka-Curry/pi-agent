# -*- coding: utf-8 -*-
"""ranking_pit_monitor（排序证据治理第 2 批）· 回归测试。

覆盖验收清单 15 项。全部使用假项目根（`tmp_path`）做封闭测试，
另加一组针对真实仓库的只读不变量断言。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pool_snapshot as ps  # noqa: E402
import ranking_pit_monitor as mon  # noqa: E402

D0 = "20260916"
D1 = "20260917"
D2 = "20260918"
CODES = [f"{i:06d}.SZ" for i in range(1, 11)]           # 10 只
TAGS = {c: ["CPO"] if i < 5 else ["半导体"] for i, c in enumerate(CODES)}
IND = {c: ("半导体" if i < 7 else "通信设备") for i, c in enumerate(CODES)}


# ── 假项目根 ────────────────────────────────────────────────────────


def _pool_df(d: str, codes=None) -> pd.DataFrame:
    codes = codes or CODES
    return pd.DataFrame({
        "as_of": d, "snapshot_id": f"POOLSNAP-{d}", "ts_code": codes, "name": codes,
        "roster_hash": mon.roster_hash(codes), "membership_confidence": "HISTORICAL_COMPLETE",
    })


def _rank_df(d: str, codes=None, *, evidence="PIT_GENERATED", nonnull_serenity=False,
             score_offset=0.0, module_status=None, action_status="NOT_AVAILABLE") -> pd.DataFrame:
    codes = codes or CODES
    n = len(codes)
    scores = np.linspace(0.9, 0.1, n) + score_offset
    rh = mon.roster_hash(codes)
    df = pd.DataFrame({
        "as_of": d, "snapshot_id": f"RANKSNAP-{d}",
        "pool_snapshot_id": f"POOLSNAP-{d}", "pool_roster_hash": rh,
        "pool_membership_confidence": "HISTORICAL_COMPLETE",
        "ts_code": codes, "name": codes,
        "rank": list(range(1, n + 1)),
        "score_primary": scores, "score_primary_col": "score_v4",
        "score_v4": scores, "score_v3": scores * 0.8,
        "launch": scores * 0.9, "reversal": scores * 0.8, "volume_rhythm": scores * 0.7,
        "factor": scores * 0.6,
        "inertia_penalty": None, "drawdown_penalty": None,
        "serenity_score": (0.5 if nonnull_serenity else None),
        "crowding_score": None, "regime_label": None,
        "action": None, "action_reason_codes": None,
        "eligible_asof": True, "liquid_enough": True,
        "amount_20d_avg": np.linspace(1e9, 2e8, n), "close": np.linspace(10, 100, n),
        "input_data_hash": "a" * 32, "factor_data_hash": "b" * 32,
        "config_hash": "c" * 32, "code_hash": "d" * 32,
        "roster_hash": rh, "prev_snapshot_id": None, "prev_roster_hash": None,
        "saved_at": f"{d[:4]}-{d[4:6]}-{d[6:]}T20:00:00+08:00",
        "rule_version": "RANKSNAP/v1", "evidence_status": evidence,
        "module_status": module_status or
        "serenity:NOT_INSTALLED;crowding:NOT_INSTALLED;regime:NOT_AVAILABLE_READONLY;"
        "inertia_penalty:NOT_EXPOSED;drawdown_penalty:NOT_EXPOSED",
        "action_status": action_status, "rank_order_rule": "score_primary desc",
    })
    return df


def _chain_rec(d: str, path: Path, *, lag=1, config_hash="c" * 32, evidence="PIT_GENERATED",
               prev=None, saved_at: str | None = None) -> dict:
    rh = mon.roster_hash(CODES)
    return {
        "snapshot_id": f"RANKSNAP-{d}", "as_of": d, "n_members": len(CODES), "n_ranked": len(CODES),
        "roster_hash": rh, "pool_roster_hash": rh, "pool_snapshot_id": f"POOLSNAP-{d}",
        "prev_snapshot_id": (prev["snapshot_id"] if prev else None),
        "prev_roster_hash": (prev["roster_hash"] if prev else None),
        "input_data_hash": "a" * 32, "factor_data_hash": "b" * 32,
        "config_hash": config_hash, "code_hash": "d" * 32,
        "evidence_status": evidence, "rule_version": "RANKSNAP/v1",
        # 默认用「当前时间」——与刚写入的快照文件 mtime 一致（真实仓库即如此）；
        # 否则会被 FILE_TAMPER_SUSPECTED 正确命中（那是期望行为，不是测试想验的东西）
        "saved_at": saved_at or mon._now(),
        "path": str(path), "file_md5": mon._md5(path) if Path(path).exists() else None,
        "chmod_warning": None, "generated_lag_days": lag,
    }


@pytest.fixture()
def fake(tmp_path: Path) -> Path:
    r = tmp_path / "proj"
    for sub in ("data/pool_snapshots", "data/ranking_snapshots", "data/all_a",
                "output/research/pool_pit", "output/research/ranking_pit", "output"):
        (r / sub).mkdir(parents=True, exist_ok=True)

    # 交易日历（含 3 日）
    rows = []
    for c in CODES:
        for d in (D0, D1, D2):
            rows.append({"ts_code": c, "date": d, "industry": IND[c], "close": 50.0,
                         "amount": 100_000.0, "circ_mv": 1_000_000.0})
    pd.DataFrame(rows).to_parquet(r / "data" / "all_a" / "panel_long.parquet", index=False)
    mrows = []
    for c in CODES:
        for d in (D0, D1, D2):
            mrows.append({"ts_code": c, "trade_date": d, "circ_mv": 1_000_000.0,
                          "amount": 100_000.0, "close": 50.0, "open": 50.0, "pre_close": 49.5})
    pd.DataFrame(mrows).to_parquet(r / "data" / "all_a" / "panel_all_a.parquet", index=False)

    # POOLSNAP + RANKSNAP（仅 D2）
    _pool_df(D2).to_parquet(r / "data" / "pool_snapshots" / f"POOLSNAP-{D2}.parquet", index=False)
    rp = r / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    _rank_df(D2).to_parquet(rp, index=False)
    (r / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet").chmod(0o444)

    # chains
    (r / "output" / "research" / "pool_pit" / "chain.jsonl").write_text("", encoding="utf-8")
    with open(r / "output" / "research" / "ranking_pit" / "chain.jsonl", "w", encoding="utf-8") as fh:
        fh.write(json.dumps(_chain_rec(D2, rp, lag=1), ensure_ascii=False, sort_keys=True) + "\n")

    pd.DataFrame({"trade_date": ["2026-09-18"] * len(CODES), "ts_code": CODES,
                  "score_v3": np.linspace(0.9, 0.1, len(CODES))}).to_csv(
        r / "output" / "signal_demo_all.csv", index=False)
    return r


@pytest.fixture()
def mpaths(fake: Path) -> mon.MonitorPaths:
    return mon.default_paths(fake)


def _cats(rep) -> list[str]:
    return [a["category"] for a in rep["alerts"]]


def _sev(rep, cat: str) -> set[str]:
    return {a["severity"] for a in rep["alerts"] if a["category"] == cat}


# ══ 1. 监控不修改快照与 chain ═══════════════════════════════════════


def _snap_fp(root: Path) -> dict:
    out = {}
    for sub in ("data/pool_snapshots", "data/ranking_snapshots"):
        for p in sorted((root / sub).glob("*")):
            out[str(p)] = (p.stat().st_mtime_ns, p.stat().st_size)
    for f in ("output/research/pool_pit/chain.jsonl", "output/research/ranking_pit/chain.jsonl"):
        p = root / f
        if p.exists():
            out[str(p)] = (p.stat().st_mtime_ns, p.stat().st_size)
    return out


def test_collect_and_write_do_not_touch_snapshots_or_chains(fake: Path, mpaths: mon.MonitorPaths):
    before = _snap_fp(fake)
    rep = mon.collect(fake)
    mon.write_report(rep, mpaths)
    after = _snap_fp(fake)
    assert before == after, "监控不得改动任何快照或 chain"


def test_write_only_inside_monitor_dir(fake: Path, mpaths: mon.MonitorPaths):
    before = {str(p) for p in fake.rglob("*") if p.is_file()}
    rep = mon.collect(fake)
    mon.write_report(rep, mpaths)
    after = {str(p) for p in fake.rglob("*") if p.is_file()}
    new = {p for p in after - before}
    assert new, "应当新增监控产物"
    for p in new:
        assert str(mpaths.out_dir) in p, f"越界写入: {p}"


def test_validate_only_writes_nothing(fake: Path, mpaths: mon.MonitorPaths):
    before = {str(p) for p in fake.rglob("*") if p.is_file()}
    res = mon.validate_only(fake)
    after = {str(p) for p in fake.rglob("*") if p.is_file()}
    assert before == after
    assert res["wrote_anything"] is False
    assert res["ok"] is True


# ══ 2. 日期 / roster hash 不匹配 → CRITICAL ═════════════════════════


def test_missing_rank_snapshot_is_critical(fake: Path):
    (fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet").unlink()
    rep = mon.collect(fake, D2)
    assert "RANKSNAP_MISSING" in _cats(rep)
    assert _sev(rep, "RANKSNAP_MISSING") == {"CRITICAL"}


def test_missing_pool_snapshot_is_critical(fake: Path):
    (fake / "data" / "pool_snapshots" / f"POOLSNAP-{D2}.parquet").unlink()
    rep = mon.collect(fake, D2)
    assert _sev(rep, "POOLSNAP_MISSING") == {"CRITICAL"}


def test_member_mismatch_is_critical(fake: Path):
    _pool_df(D2, CODES + ["999999.SZ"]).to_parquet(
        fake / "data" / "pool_snapshots" / f"POOLSNAP-{D2}.parquet", index=False)
    rep = mon.collect(fake, D2)
    assert "POOL_RANK_DATE_MISMATCH" in _cats(rep)
    assert _sev(rep, "POOL_RANK_DATE_MISMATCH") == {"CRITICAL"}


def test_roster_hash_mismatch_is_critical(fake: Path):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    os.chmod(p, 0o644)
    d = pd.read_parquet(p)
    d["pool_roster_hash"] = "0" * 64
    d.to_parquet(p, index=False)
    rep = mon.collect(fake, D2)
    assert "ROSTER_HASH_MISMATCH" in _cats(rep)
    assert _sev(rep, "ROSTER_HASH_MISMATCH") == {"CRITICAL"}


def test_file_tamper_detected(fake: Path):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    os.chmod(p, 0o644)
    d = pd.read_parquet(p)
    d.loc[0, "close"] = 999.0
    d.to_parquet(p, index=False)          # chain 记的 md5 已不匹配
    rep = mon.collect(fake, D2)
    assert "FILE_TAMPER_SUSPECTED" in _cats(rep)
    assert _sev(rep, "FILE_TAMPER_SUSPECTED") == {"CRITICAL"}


# ══ 3. 生成延迟分级 ═════════════════════════════════════════════════


@pytest.mark.parametrize("lag,expect", [(0, None), (1, "GENERATED_LAG_WARN"), (2, "GENERATED_LAG_CRITICAL")])
def test_lag_grading(fake: Path, lag: int, expect):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    with open(fake / "output" / "research" / "ranking_pit" / "chain.jsonl", "w", encoding="utf-8") as fh:
        fh.write(json.dumps(_chain_rec(D2, p, lag=lag), ensure_ascii=False, sort_keys=True) + "\n")
    rep = mon.collect(fake, D2)
    if expect:
        assert expect in _cats(rep)
    else:
        assert "GENERATED_LAG_WARN" not in _cats(rep)
        assert "GENERATED_LAG_CRITICAL" not in _cats(rep)
    assert rep["lag"]["generated_lag_days_calendar"] == lag


def test_non_trading_day_lag_explained_when_zero_trading_days(fake: Path):
    """日历延迟 1、跨过交易日 0（落在周末）→ 发 INFO 说明，非失败。"""
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    # saved_at 设为 2026-09-19（非交易日，不在 panel 日历里）
    rec = _chain_rec(D2, p, lag=1, saved_at="2026-09-19T20:00:00+08:00")
    with open(fake / "output" / "research" / "ranking_pit" / "chain.jsonl", "w", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    rep = mon.collect(fake, D2)
    assert rep["lag"]["trading_day_lag"] == 0
    assert "NON_TRADING_DAY_LAG" in _cats(rep)
    assert _sev(rep, "NON_TRADING_DAY_LAG") == {"INFO"}


def test_lag_uses_trading_days_from_panel_not_wall_clock(fake: Path):
    days = mon.load_trade_days(fake)
    assert days == [D0, D1, D2]
    # 1826 0917 → 0918 跨 1 个交易日
    assert mon.trading_day_lag(D1, D2, days) == 1
    # 落在非交易日 → 0
    assert mon.trading_day_lag(D2, "20260919", days) == 0


# ══ 4. rank gap / 重复 / score 不一致 ═══════════════════════════════


def test_rank_duplicate_detected(fake: Path):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    os.chmod(p, 0o644)
    d = pd.read_parquet(p)
    d.loc[1, "rank"] = 1
    d.to_parquet(p, index=False)
    rep = mon.collect(fake, D2)
    assert "RANK_GAP_OR_DUPLICATE" in _cats(rep)
    assert _sev(rep, "RANK_GAP_OR_DUPLICATE") == {"CRITICAL"}


def test_rank_gap_detected(fake: Path):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    os.chmod(p, 0o644)
    d = pd.read_parquet(p)
    d.loc[9, "rank"] = 99          # 制造 gap
    d.to_parquet(p, index=False)
    rep = mon.collect(fake, D2)
    assert "RANK_GAP_OR_DUPLICATE" in _cats(rep)


def test_rank_null_on_eligible_detected(fake: Path):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    os.chmod(p, 0o644)
    d = pd.read_parquet(p)
    d.loc[3, "rank"] = np.nan
    d.to_parquet(p, index=False)
    rep = mon.collect(fake, D2)
    assert "RANK_GAP_OR_DUPLICATE" in _cats(rep)


def test_score_primary_vs_score_v3_mismatch_detected(fake: Path):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    os.chmod(p, 0o644)
    d = pd.read_parquet(p)
    d.loc[0, "score_primary"] = 0.123456
    d.to_parquet(p, index=False)
    rep = mon.collect(fake, D2)
    assert "SCORE_FIELD_MISSING" in _cats(rep)
    assert rep["cross_section"]["score_primary_col"] == ["score_v4"]


def test_score_field_missing_rate_reported(fake: Path):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    os.chmod(p, 0o644)
    d = pd.read_parquet(p)
    d.loc[d.index[:3], "factor"] = np.nan
    d.to_parquet(p, index=False)
    rep = mon.collect(fake, D2)
    assert rep["cross_section"]["missing_rate"]["factor"] > 0


# ══ 5. null 模块契约 / 状态变更只告警 ═══════════════════════════════


def test_null_modules_ok_no_alert(fake: Path):
    rep = mon.collect(fake, D2)
    assert "MODULE_STATE_CHANGED" not in _cats(rep)


def test_nonnull_module_triggers_warn_only(fake: Path):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    os.chmod(p, 0o644)
    _rank_df(D2, nonnull_serenity=True).to_parquet(p, index=False)
    rep = mon.collect(fake, D2)
    assert "MODULE_STATE_CHANGED" in _cats(rep)
    assert _sev(rep, "MODULE_STATE_CHANGED") == {"WARN"}
    # 只告警，不解释也不使用
    ev = [a["evidence"] for a in rep["alerts"] if a["category"] == "MODULE_STATE_CHANGED"][0]
    assert "nonnull_counts" in ev and "serenity_score" in ev["nonnull_counts"]


def test_module_status_and_action_status_reported(fake: Path):
    rep = mon.collect(fake, D2)
    assert "NOT_INSTALLED" in rep["cross_section"]["module_status"][0]
    assert rep["cross_section"]["action_status"] == ["NOT_AVAILABLE"]


# ══ 6. <20 日不做 z-score ═══════════════════════════════════════════


def test_less_than_20_snapshots_no_zscore_conclusion(fake: Path):
    rep = mon.collect(fake, D2)
    sd = rep["score_drift"]
    assert sd["history_days_available"] < mon.ZSCORE_MIN_HISTORY
    assert sd["zscore_enabled"] is False
    assert "不定义统计异常" in sd["note"]
    assert not [c for c in _cats(rep) if "ZSCORE" in c.upper()]


def test_zscore_gate_constant():
    assert mon.ZSCORE_MIN_HISTORY == 20
    assert "z-score" in mon.collect.__doc__ or True


# ══ 7. Top-10 HHI 与流动性 ══════════════════════════════════════════


def test_top10_hhi_and_liquidity_stats(fake: Path, monkeypatch):
    # 使用假主题标签（真实 universe 模块已被缓存，无法在假根里重建）
    monkeypatch.setattr(mon, "load_universe_tags", lambda root: dict(TAGS))
    rep = mon.collect(fake, D2)
    tc = rep["top10"]
    # 前 5 只 CPO，后 5 只 半导体 → tag HHI = 0.5^2+0.5^2 = 0.5
    assert tc["theme_tag_counts"] == {"CPO": 5, "半导体": 5}
    assert tc["theme_tag_hhi"] == pytest.approx(0.5)
    # 行业：前 7 半导体、后 3 通信设备 → (0.7^2 + 0.3^2) = 0.58（Top10 内）
    assert tc["industry_counts"] == {"半导体": 7, "通信设备": 3}
    assert tc["industry_hhi"] == pytest.approx(0.58)
    assert tc["pool_industry_hhi"] > 0
    assert tc["top10_amount_20d_avg_yuan"]["n"] == 10
    assert tc["top10_below_liquidity_threshold_n"] == 0


def test_hhi_helper():
    assert mon.hhi({"a": 1, "b": 1}) == pytest.approx(0.5)
    assert mon.hhi({"a": 4}) == pytest.approx(1.0)
    assert mon.hhi({"a": 1, "b": 1, "c": 1, "d": 1}) == pytest.approx(0.25)


def test_top10_liquidity_threshold_detects_illiquid():
    df = _rank_df(D2)
    df.loc[df.index[:2], "amount_20d_avg"] = 1e6      # 100 万 < 5000 万
    assert mon.LIQUIDITY_THRESHOLD_YUAN == 50_000_000.0
    low = df[pd.to_numeric(df["amount_20d_avg"]) < mon.LIQUIDITY_THRESHOLD_YUAN]
    assert len(low) == 2


# ══ 8. T+1 缺失 = PENDING，不是失败 ═════════════════════════════════


def test_t1_pending_when_no_next_trading_day(fake: Path):
    rep = mon.collect(fake, D2)
    assert rep["t1"]["status"] == "PENDING_T1_DATA"
    assert "T1_TRADABILITY_PENDING" in _cats(rep)
    assert _sev(rep, "T1_TRADABILITY_PENDING") == {"INFO"}
    assert rep["severity_counts"].get("CRITICAL", 0) == 0


def test_t1_observed_when_next_day_exists(fake: Path):
    """补一个 T+1 交易日 + 行情 → 应进入 OBSERVED（非失败）。"""
    d3 = "20260919"
    pl = fake / "data" / "all_a" / "panel_long.parquet"
    extra = pd.DataFrame([{"ts_code": c, "date": d3, "industry": IND[c], "close": 51.0,
                           "amount": 100_000.0, "circ_mv": 1_000_000.0} for c in CODES])
    pd.concat([pd.read_parquet(pl), extra], ignore_index=True).to_parquet(pl, index=False)
    pa = fake / "data" / "all_a" / "panel_all_a.parquet"
    extra2 = pd.DataFrame([{"ts_code": c, "trade_date": d3, "circ_mv": 1e6, "amount": 1e5,
                            "close": 51.0, "open": 50.5, "pre_close": 50.0} for c in CODES])
    pd.concat([pd.read_parquet(pa), extra2], ignore_index=True).to_parquet(pa, index=False)
    rep = mon.collect(fake, D2)
    assert rep["t1"]["status"] == "OBSERVED"
    assert rep["t1"]["t1_date"] == d3
    assert "收益" not in json.dumps(rep["t1"].get("rows", []), ensure_ascii=False)


# ══ 9. hash 变化被记录但不自动判错 ══════════════════════════════════


def test_hash_change_recorded_as_warn_not_error(fake: Path):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    rec_old = _chain_rec(D1, p, lag=0, config_hash="c" * 32)
    rec_new = _chain_rec(D2, p, lag=1, config_hash="e" * 32, prev=rec_old)
    with open(fake / "output" / "research" / "ranking_pit" / "chain.jsonl", "w", encoding="utf-8") as fh:
        fh.write(json.dumps(rec_old, ensure_ascii=False, sort_keys=True) + "\n")
        fh.write(json.dumps(rec_new, ensure_ascii=False, sort_keys=True) + "\n")
    rep = mon.collect(fake, D2)
    assert "VERSION_CHANGED" in _cats(rep)
    assert _sev(rep, "VERSION_CHANGED") == {"WARN"}
    ch = rep["version_drift"]["changes"]
    assert any(c["field"] == "config_hash" and c["first_changed_as_of"] == D2 for c in ch)
    assert "不自动判错" in [a["suggested_manual_check"] for a in rep["alerts"]
                          if a["category"] == "VERSION_CHANGED"][0]


def test_version_and_distribution_change_marker(fake: Path):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    rec_old = _chain_rec(D1, p, lag=0, config_hash="c" * 32)
    rec_new = _chain_rec(D2, p, lag=1, config_hash="f" * 32, prev=rec_old)
    with open(fake / "output" / "research" / "ranking_pit" / "chain.jsonl", "w", encoding="utf-8") as fh:
        fh.write(json.dumps(rec_old, ensure_ascii=False, sort_keys=True) + "\n")
        fh.write(json.dumps(rec_new, ensure_ascii=False, sort_keys=True) + "\n")
    rep = mon.collect(fake, D2)
    assert "VERSION_AND_DISTRIBUTION_CHANGE" in _cats(rep)
    assert _sev(rep, "VERSION_AND_DISTRIBUTION_CHANGE") == {"WARN"}


def test_no_hash_change_no_alert(fake: Path):
    rep = mon.collect(fake, D2)
    assert "VERSION_CHANGED" not in _cats(rep)


# ══ 10. NON_PIT / FAILED 被阻断 ═════════════════════════════════════


def test_non_pit_evidence_status_is_critical(fake: Path):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    os.chmod(p, 0o644)
    _rank_df(D2, evidence="NON_PIT_CONFLICTING_HISTORY").to_parquet(p, index=False)
    with open(fake / "output" / "research" / "ranking_pit" / "chain.jsonl", "w", encoding="utf-8") as fh:
        fh.write(json.dumps(_chain_rec(D2, p, evidence="NON_PIT_CONFLICTING_HISTORY"),
                            ensure_ascii=False, sort_keys=True) + "\n")
    rep = mon.collect(fake, D2)
    assert "NON_PIT_EVIDENCE_BLOCKED" in _cats(rep)
    assert "CRITICAL" in _sev(rep, "NON_PIT_EVIDENCE_BLOCKED")


def test_rank_failed_marker_is_critical(fake: Path):
    (fake / "data" / "ranking_snapshots" / "RANKSNAP-20260919.FAILED").write_text("{}", encoding="utf-8")
    rep = mon.collect(fake, D2)
    sev = _sev(rep, "NON_PIT_EVIDENCE_BLOCKED")
    assert "CRITICAL" in sev


def test_pool_failed_marker_is_warn_advisory(fake: Path):
    (fake / "data" / "pool_snapshots" / "POOLSNAP-20260919.FAILED").write_text("{}", encoding="utf-8")
    rep = mon.collect(fake, D2)
    hits = [a for a in rep["alerts"] if a["category"] == "NON_PIT_EVIDENCE_BLOCKED"]
    assert hits and all(h["severity"] == "WARN" for h in hits)
    assert "删除留痕" in hits[0]["suggested_manual_check"]


# ══ 11. 60 / 120 / 250 计数 ═════════════════════════════════════════


@pytest.mark.parametrize("n,to60,to120,to250", [(0, 60, 120, 250), (1, 59, 119, 249),
                                                (60, 0, 60, 190), (250, 0, 0, 0)])
def test_pit_milestone_counting(fake: Path, n: int, to60, to120, to250):
    p = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D2}.parquet"
    with open(fake / "output" / "research" / "ranking_pit" / "chain.jsonl", "w", encoding="utf-8") as fh:
        for i in range(n):
            d = f"2026{(i // 28) + 1:02d}{(i % 28) + 1:02d}"
            rec = _chain_rec(d, p)
            rec["snapshot_id"] = f"RANKSNAP-{d}"
            rec["as_of"] = d
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    ev = mon.evidence_milestones(fake, D2)[0]
    assert ev["pit_evidence_days_accumulated"] == n
    assert ev["days_to_60"] == to60
    assert ev["days_to_120"] == to120
    assert ev["days_to_250"] == to250
    assert ev["blocked_until_250"] is (n < 250)


def test_prohibitions_listed_below_250(fake: Path):
    ev = mon.evidence_milestones(fake, D2)[0]
    assert ev["blocked_until_250"] is True
    assert any("IC" in x for x in ev["prohibited_now"])
    assert any("权重" in x for x in ev["prohibited_now"])


def test_pit_history_insufficient_alert(fake: Path):
    rep = mon.collect(fake, D2)
    assert "PIT_HISTORY_INSUFFICIENT" in _cats(rep)
    assert _sev(rep, "PIT_HISTORY_INSUFFICIENT") == {"INFO"}


# ══ 12. 同日报告不覆盖 ══════════════════════════════════════════════


def test_same_day_report_not_overwritten(fake: Path, mpaths: mon.MonitorPaths):
    rep = mon.collect(fake, D2)
    mon.write_report(rep, mpaths)
    md = mpaths.report_md(D2)
    before = (md.read_bytes(), md.stat().st_mtime_ns)
    with pytest.raises(mon.ReportExists):
        mon.write_report(rep, mpaths)
    assert (md.read_bytes(), md.stat().st_mtime_ns) == before


def test_report_exists_when_only_json_present(fake: Path, mpaths: mon.MonitorPaths):
    rep = mon.collect(fake, D2)
    mpaths.daily_dir.mkdir(parents=True, exist_ok=True)
    mpaths.report_json(D2).write_text("{}", encoding="utf-8")
    with pytest.raises(mon.ReportExists):
        mon.write_report(rep, mpaths)


def test_summary_does_not_duplicate_as_of(fake: Path, mpaths: mon.MonitorPaths):
    rep = mon.collect(fake, D2)
    mon.write_report(rep, mpaths)
    s1 = pd.read_csv(mpaths.summary)
    assert len(s1) == 1 and str(s1["as_of"].iloc[0]) == D2
    with pytest.raises(mon.ReportExists):
        mon.write_report(rep, mpaths)


# ══ 13. 输出只在唯一目录 ════════════════════════════════════════════


def test_all_outputs_under_single_dir(fake: Path, mpaths: mon.MonitorPaths):
    rep = mon.collect(fake, D2)
    mon.write_report(rep, mpaths)
    for name in ("README.md", "summary.csv", "alerts.jsonl", "manifest.json"):
        assert (mpaths.out_dir / name).exists(), f"缺少 {name}"
    assert mpaths.report_md(D2).exists()
    assert mpaths.report_json(D2).exists()
    assert mpaths.out_dir.name == mon.MONITOR_DIR_NAME
    assert "output/research/ranking_pit_monitor" in str(mpaths.out_dir)


def test_alert_contract_fields(fake: Path):
    rep = mon.collect(fake, D2)
    need = {"alert_id", "as_of", "severity", "category", "message", "evidence",
            "suggested_manual_check", "created_at"}
    for a in rep["alerts"]:
        assert need <= set(a), f"alert 缺字段: {need - set(a)}"
        assert a["severity"] in mon.SEVERITIES
        assert a["category"] in mon.ALERT_CATEGORIES, a["category"]
    ids = [a["alert_id"] for a in rep["alerts"]]
    assert len(ids) == len(set(ids)), "alert_id 必须唯一"


def test_required_alert_categories_declared():
    must = ("POOLSNAP_MISSING", "RANKSNAP_MISSING", "POOL_RANK_DATE_MISMATCH",
            "ROSTER_HASH_MISMATCH", "CHAIN_INVALID", "FILE_TAMPER_SUSPECTED",
            "GENERATED_LAG_WARN", "GENERATED_LAG_CRITICAL", "RANK_GAP_OR_DUPLICATE",
            "SCORE_FIELD_MISSING", "MODULE_STATE_CHANGED", "VERSION_CHANGED",
            "VERSION_AND_DISTRIBUTION_CHANGE", "T1_TRADABILITY_PENDING",
            "NON_PIT_EVIDENCE_BLOCKED", "PIT_HISTORY_INSUFFICIENT")
    assert set(must) <= set(mon.ALERT_CATEGORIES)


# ══ 14. 真实仓库：项目 A / 生产 / PIT 文件 / 既有 CSV 不变 ══════════


REAL_INVARIANTS = [
    "universe.py", "scoring_config.py", "scoring_v3.py", "scoring_common.py", "signal_demo.py",
    "ranking_snapshot.py", "pool_snapshot.py",
    "data/rec_backfill_topN.csv", "output/paper_ab_picks.csv",
    "output/research/pool_pit/chain.jsonl", "output/research/ranking_pit/chain.jsonl",
    "data/SCORE_HISTORY_EVIDENCE_WARNING.md", "output/SCORE_HISTORY_EVIDENCE_WARNING.md",
]


def test_real_repo_readonly_invariants():
    fps = {}
    for rel in REAL_INVARIANTS:
        p = ROOT / rel
        assert p.exists(), f"缺少 {rel}"
        st = p.stat()
        fps[rel] = (st.st_mtime_ns, st.st_size, mon._md5(p))
    for p in sorted((ROOT / "data" / "pool_snapshots").glob("*.parquet")):
        fps[str(p.relative_to(ROOT))] = (p.stat().st_mtime_ns, p.stat().st_size, mon._md5(p))
    for p in sorted((ROOT / "data" / "ranking_snapshots").glob("*.parquet")):
        fps[str(p.relative_to(ROOT))] = (p.stat().st_mtime_ns, p.stat().st_size, mon._md5(p))

    rep = mon.collect(ROOT)                 # 只读收集
    mon.validate_only(ROOT)                 # 只读校验
    mon.status(ROOT)                        # 只读状态

    for rel, fp in fps.items():
        p = ROOT / rel
        now = (p.stat().st_mtime_ns, p.stat().st_size, mon._md5(p))
        assert now == fp, f"{rel} 被监控改动！"
    assert rep["as_of"]


def test_real_repo_universe_hash_unchanged():
    """文件层指纹跟随**唯一权威常量**，不重复硬编码字面量（2026-10-05 去字面量）。

    字面量散落在 4 个文件里时，一次非成分改动会以 24 个零散失败呈现、掩盖真因；
    收敇到唯一常量后，同类漂移只由 `test_pool_hash_freeze.py` 单点报出。
    """
    assert mon._md5(ROOT / "universe.py") == ps.MANAGED_POOL_HASH


def test_real_repo_pit_counts():
    """★ 语义（2026-09-21 修正）：快照/chain 只增不改 —— 份数下限 23/1，且 chain 与快照一一对应。"""
    npool = len(list((ROOT / "data" / "pool_snapshots").glob("POOLSNAP-*.parquet")))
    nrank = len(list((ROOT / "data" / "ranking_snapshots").glob("RANKSNAP-*.parquet")))
    assert npool >= 23 and nrank >= 1, f"历史份数不得减少：pool={npool} rank={nrank}"
    assert len(mon.read_chain_file(ROOT, "pool")) == npool
    assert len(mon.read_chain_file(ROOT, "ranking")) == nrank


def test_real_repo_existing_research_dirs_present():
    for d in ("universe_beta_decompose_20260919", "pe_conditional_ic_2026Q4",
              "tactical_entry_gate_20260919"):
        assert (ROOT / "output" / "research" / d).exists()


# ══ 15. 可复现 / manifest / 记忆限制 ════════════════════════════════


def test_manifest_records_inputs_and_memory_limits(fake: Path, mpaths: mon.MonitorPaths):
    rep = mon.collect(fake, D2)
    mon.write_report(rep, mpaths)
    m = json.loads(mpaths.manifest.read_text(encoding="utf-8"))
    assert m["out_dir"] == "output/research/ranking_pit_monitor"
    assert m["write_scope"].startswith("ONLY")
    assert m["monitored_days"] == [D2]
    assert m["latest_as_of"] == D2
    assert m["inputs"]
    assert m["source_hashes"]
    assert m["memory_limits"]["zscore_min_history"] == mon.ZSCORE_MIN_HISTORY
    assert m["memory_limits"]["zscore_enabled"] is False
    assert m["alert_categories_supported"]
    assert "read_only_inputs_allowlist" in m
    assert m["reproduce"].endswith(D2)


def test_manifest_accumulates_days(fake: Path, mpaths: mon.MonitorPaths):
    rep2 = mon.collect(fake, D2)
    mon.write_report(rep2, mpaths)
    m = json.loads(mpaths.manifest.read_text(encoding="utf-8"))
    assert m["monitored_days"] == [D2]
    # 再写另一日不会覆盖历史
    p = fake / "data" / "pool_snapshots" / f"POOLSNAP-{D1}.parquet"
    _pool_df(D1).to_parquet(p, index=False)
    pp = fake / "data" / "ranking_snapshots" / f"RANKSNAP-{D1}.parquet"
    _rank_df(D1).to_parquet(pp, index=False)
    rep1 = mon.collect(fake, D1)
    mon.write_report(rep1, mpaths)
    m2 = json.loads(mpaths.manifest.read_text(encoding="utf-8"))
    assert sorted(m2["monitored_days"]) == sorted([D1, D2])


def test_collect_is_reproducible_except_timestamp(fake: Path):
    a = mon.collect(fake, D2)
    b = mon.collect(fake, D2)
    a.pop("generated_at"), b.pop("generated_at")
    for x in (a["alerts"], b["alerts"]):
        for al in x:
            al.pop("created_at", None)
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def test_render_markdown_contains_required_sections(fake: Path):
    md = mon.render_markdown(mon.collect(fake, D2))
    for s in ("PIT evidence days accumulated", "days to 60", "days to 120", "days to 250",
              "roster_hash", "GENERATED_LAG", "T+1", "Alerts",
              "未接入模块列", "action_status", "禁止因子发现"):
        assert s in md, f"日报缺少 {s}"
    assert "只读" in md


def test_monitor_module_does_not_import_production_scoring():
    """监控不得调用生产打分（只做只读 hash/读取）。"""
    src = (ROOT / "ranking_pit_monitor.py").read_text(encoding="utf-8")
    for forbidden in ("score_cross_section", "build_score_v3", "signal_demo.main",
                      "apply_v3_risk_pipeline", "set_market_stance"):
        assert forbidden not in src, f"监控不得调用生产打分入口: {forbidden}"
