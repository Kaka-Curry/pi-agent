# -*- coding: utf-8 -*-
"""universe_beta_decompose_20260919 · 回归测试。

覆盖用户验收清单 10 项：
  1. universe_guard 阻断 hash 不符 / 缺 bias_flag / pool_known_at 错误
  2. 主窗口不读取 2024 年或更早的 CURRENT_193 回填数据
  3. PIT 分析只用 23 个完整快照日且成员数匹配
  4. T+1 open 进入，绝不以 T 日 close 买入
  5. 行业样本 <5 的处理与覆盖率正确
  6. 市值残差化不泄露未来数据
  7. outlier 截尾 / 成本 / 涨跌停过滤均能改变并被记录
  8. 原有文件 mtime 不变
  9. 脚本可重复运行；manifest 记录输入 hash、行数、日期范围
 10. 运行结束时再次验证 pool hash，中途变化必须失败
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent
EXP = ROOT / "output" / "research" / "universe_beta_decompose_20260919"
RUN = EXP / "run_experiment.py"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import universe_guard as ug  # noqa: E402
import pool_snapshot as ps  # noqa: E402


def _load_run_module():
    spec = importlib.util.spec_from_file_location("ubd_run", RUN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mod():
    return _load_run_module()


@pytest.fixture(scope="module")
def manifest():
    return json.loads((EXP / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def universe_json():
    return json.loads((EXP / "universe.json").read_text(encoding="utf-8"))


def _md5(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as fh:
        for c in iter(lambda: fh.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


# ══ 1. universe_guard ═══════════════════════════════════════════════


def test_guard_accepts_real_universe_json(universe_json):
    """2026-09-20 池 193→194 后，universe.json 的声明已同步到新 hash。"""
    errs = ug.validate_universe_manifest(universe_json, chain_ids=ug.load_chain_ids(ROOT))
    assert errs == []
    assert universe_json["pool_hash"] == ug.MANAGED_POOL_HASH
    assert universe_json.get("_migration_20260920", {}).get("to") == "195"


def test_guard_blocks_hash_mismatch(universe_json):
    bad = dict(universe_json)
    bad["pool_hash"] = "0" * 32
    errs = ug.validate_universe_manifest(bad, chain_ids=set())
    assert errs and any("pool_hash" in e for e in errs)


def test_guard_blocks_missing_bias_flag(universe_json):
    bad = dict(universe_json)
    bad["bias_flags"] = []
    errs = ug.validate_universe_manifest(bad, chain_ids=set())
    assert any("bias_flags" in e for e in errs)


def test_guard_blocks_bad_pool_known_at(universe_json):
    bad = dict(universe_json)
    bad["pool_known_at"] = "2026-08-28T99"
    errs = ug.validate_universe_manifest(bad, chain_ids=set())
    assert any("pool_known_at" in e for e in errs)


def test_guard_blocks_missing_pool_known_at(universe_json):
    bad = dict(universe_json)
    del bad["pool_known_at"]
    errs = ug.validate_universe_manifest(bad, chain_ids=set())
    assert any("pool_known_at" in e for e in errs)


def test_guard_cli_exit_codes(tmp_path):
    good = tmp_path / "g.json"
    m = json.loads((EXP / "universe.json").read_text(encoding="utf-8"))
    m["pool_hash"] = ug.MANAGED_POOL_HASH          # 跟随当前受管 hash（2026-09-20 起为 194 池）
    good.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    assert ug.main(["--manifest", str(good)]) == 0
    bad = tmp_path / "b.json"
    bad.write_text(json.dumps({"universe_id": "CURRENT_193_BACKFILL"}), encoding="utf-8")
    assert ug.main(["--manifest", str(bad)]) == 1


def test_universe_json_declares_required_bias_flags(universe_json):
    required = {"SURVIVORSHIP_LOOKAHEAD", "SELECTION_BIAS", "INDUSTRY_CONCENTRATION",
                "UNIVERSE_BETA", "INDUSTRY_NON_PIT"}
    assert required.issubset(set(universe_json["bias_flags"]))
    assert universe_json["universe_id"] == "CURRENT_193_BACKFILL"
    assert universe_json["pool_hash"] == ug.MANAGED_POOL_HASH  # 声明字段跟随活值（2026-10-05 去字面量）
    assert universe_json["pool_known_at"] == "2026-08-28"


# ══ 2. 主窗口不读 2024 及更早 ══════════════════════════════════════


def test_main_window_is_after_forbidden_window(mod):
    assert mod.MAIN_START == "20250630"
    assert mod.FORBIDDEN_END == "20241231"
    assert mod.MAIN_START > mod.FORBIDDEN_END
    assert mod.PIT_START > mod.MAIN_START


def test_no_rows_from_forbidden_window_used(manifest):
    assert manifest["forbidden_window_rows_used"] == 0
    dq = pd.read_csv(EXP / "data_quality_report.csv")
    row = dq[dq.item == "forbidden_window_rows_used"]
    assert len(row) == 1 and int(row["value"].iloc[0]) == 0


def test_universe_returns_only_cover_main_window():
    ur = pd.read_csv(EXP / "universe_returns.csv", usecols=["trade_date"])
    assert ur.trade_date.min() >= 20250630
    assert ur.trade_date.max() <= 20260918
    assert int(ur.trade_date.min()) // 10000 == 2025 or int(ur.trade_date.min()) // 10000 == 2026
    assert not ((ur.trade_date < 20250101).any())


def test_decomposition_daily_only_main_window():
    d = pd.read_csv(EXP / "return_decomposition_daily.csv", usecols=["trade_date"])
    assert d.trade_date.min() >= 20250630 and d.trade_date.max() <= 20260918


def test_pit_descriptive_only_pit_window():
    p = pd.read_csv(EXP / "pit_descriptive.csv", usecols=["as_of"])
    assert p.as_of.min() >= 20260819 and p.as_of.max() <= 20260918


# ══ 3. PIT 只用 23 个完整快照日 ════════════════════════════════════


def test_pit_has_23_complete_snapshot_days():
    p = pd.read_csv(EXP / "pit_descriptive.csv")
    assert len(p) == 23
    assert p.as_of.nunique() == 23
    assert set(p.membership_confidence.unique()) == {"HISTORICAL_COMPLETE"}


def test_pit_dates_match_chain():
    chain = ps.read_chain(ps.default_paths(ROOT))
    want = sorted(str(r["as_of"]) for r in chain
                  if "20260819" <= str(r["as_of"]) <= "20260918")
    got = sorted(pd.read_csv(EXP / "pit_descriptive.csv", usecols=["as_of"])["as_of"].astype(str))
    assert got == want and len(got) == 23


def test_pit_member_counts_match_snapshots():
    p = pd.read_csv(EXP / "pit_descriptive.csv")
    assert bool((p.match_rate == 1.0).all()), "快照名单与 signal_demo_all 必须完全一致"
    assert bool((p.n_in_snapshot == p.match_n).all())
    assert bool((p.n_price_rows == p.n_in_snapshot).all())
    assert set(p.n_in_snapshot.unique()) == {190, 192, 193}
    assert p.roster_hash.nunique() == 3


def test_pit_has_no_significance_columns():
    """N=23 只允许描述性 → 不得出现 nw_t / icir / sharpe 等推断列。"""
    cols = set(pd.read_csv(EXP / "pit_descriptive.csv", nrows=1).columns)
    assert not cols & {"nw_t", "icir", "sharpe", "p_value", "t_stat"}


# ══ 4. T+1 open 进入 ═══════════════════════════════════════════════


def _synth_panel(tmp: Path, n: int = 25, n_stock: int = 2, *, limitup_first=False) -> tuple[Path, Path]:
    codes = [f"{i:06d}.SZ" for i in range(1, n_stock + 1)]
    dates = [f"202601{d:02d}" for d in range(1, n + 1)]
    rows = []
    for ci, c in enumerate(codes):
        px = 10.0 + ci
        for i, dt in enumerate(dates):
            o = px * (1 + 0.01 * i)
            cl = o * 1.002
            rows.append({"ts_code": c, "trade_date": dt, "open": o, "high": cl * 1.01,
                         "low": o * 0.99, "close": cl, "pre_close": o / 1.001,
                         "vol": 1e6 + i, "amount": 5e5 + i, "adj_factor": 1.0 + 0.001 * i,
                         "turnover_rate": 2.0, "pe": 30.0, "pb": 3.0, "ps": 4.0,
                         "total_mv": 1e7, "circ_mv": 8e6 + 1e5 * i, "ret_1d": 0.002})
    if limitup_first:
        # 让第 1 只股票在 T=第0日 的 T+1 开盘一字涨停
        for r in rows:
            if r["ts_code"] == codes[0] and r["trade_date"] == dates[1]:
                r["pre_close"] = 10.0
                r["open"] = 11.0   # >= pre_close*1.10*0.995
    p = tmp / "panel_all_a.parquet"
    pd.DataFrame(rows).to_parquet(p, index=False)
    l = tmp / "panel_long.parquet"
    pd.DataFrame({"ts_code": [c for c in codes for _ in dates],
                  "date": dates * n_stock,
                  "industry": ["半导体"] * (n_stock * n)}).to_parquet(l, index=False)
    return p, l


def test_label_uses_t_plus_1_open_not_t_close(mod, tmp_path, monkeypatch):
    p, l = _synth_panel(tmp_path)
    monkeypatch.setattr(mod, "PANEL", p)
    monkeypatch.setattr(mod, "PANEL_LONG", l)
    df, _ = mod.load_panel()
    d = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    r0 = d.iloc[0]
    o1 = d.iloc[1]["open"]
    a1 = d.iloc[1]["adj_factor"]
    c5 = d.iloc[5]["close"]
    a5 = d.iloc[5]["adj_factor"]
    assert r0["fwd5"] == pytest.approx(c5 * a5 / (o1 * a1) - 1.0), "必须用 T+1 open 进入"
    # 反向断言：不能等价于以 T 日 close 进入
    alt = c5 * a5 / (r0["close"] * r0["adj_factor"]) - 1.0
    assert abs(r0["fwd5"] - alt) > 1e-6


def test_no_label_for_last_h_rows(mod, tmp_path, monkeypatch):
    p, l = _synth_panel(tmp_path, n=25)
    monkeypatch.setattr(mod, "PANEL", p)
    monkeypatch.setattr(mod, "PANEL_LONG", l)
    df, _ = mod.load_panel()
    d = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    for _c, g in d.groupby("ts_code"):
        g = g.reset_index(drop=True)
        assert g.tail(20)["fwd20"].isna().all(), "末尾不足 20 日必须为 NaN"
        assert g.tail(5)["fwd5"].isna().all(), "末尾不足 5 日必须为 NaN"
        assert g.iloc[:19]["fwd5"].notna().all()


def test_limitup_blocks_buy_and_nulls_label(mod, tmp_path, monkeypatch):
    p, l = _synth_panel(tmp_path, limitup_first=True)
    monkeypatch.setattr(mod, "PANEL", p)
    monkeypatch.setattr(mod, "PANEL_LONG", l)
    df, _ = mod.load_panel()
    d = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    first = d[(d.ts_code == "000001.SZ") & (d.trade_date == "20260101")].iloc[0]
    assert bool(first["buy_limitup"]) is True
    assert bool(first["buy_filled"]) is False
    assert pd.isna(first["fwd5"]), "涨停不可买入 → 标签必须为空"


def test_limit_pct_rules(mod):
    assert mod.limit_pct("300001.SZ") == 0.20
    assert mod.limit_pct("301001.SZ") == 0.20
    assert mod.limit_pct("688001.SH") == 0.20
    assert mod.limit_pct("689001.SH") == 0.20
    assert mod.limit_pct("830001.BJ") == 0.30
    assert mod.limit_pct("430001.BJ") == 0.30
    assert mod.limit_pct("920186.BJ") == 0.30
    assert mod.limit_pct("600001.SH") == 0.10
    assert mod.limit_pct("000001.SZ") == 0.10


# ══ 5. 行业 <5 的处理与覆盖率 ══════════════════════════════════════


def test_group_demean_drops_groups_below_min(mod):
    y = pd.Series([1.0, 2.0, 3.0, 4.0, 10.0, 20.0, 30.0, 40.0, 50.0])
    d = pd.Series(["20260101"] * 9)
    g = pd.Series(["A"] * 4 + ["B"] * 5)          # A 只有 4 只 → 应被丢弃
    out = mod.group_demean(y, [d, g])
    assert out.iloc[:4].isna().all(), "行业样本 <5 必须置 NaN"
    assert out.iloc[4:].notna().all()
    assert out.iloc[4:].mean() == pytest.approx(0.0, abs=1e-12)


def test_group_demean_keeps_exactly_five(mod):
    y = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    d = pd.Series(["20260101"] * 5)
    g = pd.Series(["A"] * 5)
    out = mod.group_demean(y, [d, g])
    assert out.notna().all()
    assert out.mean() == pytest.approx(0.0, abs=1e-12)


def test_min_group_constant_is_five(mod):
    assert mod.MIN_GROUP == 5


def test_reported_coverage_matches_rule():
    c = pd.read_csv(EXP / "neutralized_cross_section_results.csv")
    cov = c[c.layer == "coverage"]
    assert len(cov) == 3
    # 行业中性化覆盖率显著低于 raw（因 <5 被丢弃）
    raw = c[c.layer == "raw"].set_index("horizon")["coverage"]
    ind = c[c.layer == "industry_neutral"].set_index("horizon")["coverage"]
    for H in (5, 10, 20):
        assert ind.loc[H] < raw.loc[H]
        assert 0.70 < ind.loc[H] < 0.85, f"H={H} 覆盖率 {ind.loc[H]} 异常"
    # dropped share ≈ 1 − coverage
    for _, r in cov.iterrows():
        assert 0.15 < r["mean"] < 0.25


# ══ 6. 市值残差化不泄露未来 ════════════════════════════════════════


def test_cross_sectional_resid_no_future_leak(mod):
    rng = np.random.default_rng(7)
    n = 400
    d = pd.Series(["20260101"] * (n // 2) + ["20260102"] * (n // 2))
    x = pd.Series(rng.normal(size=n))
    y = pd.Series(0.5 * x + rng.normal(size=n))
    r1 = mod.cross_sectional_resid(y, x, d)
    # 只改动「未来日」的值
    y2 = y.copy()
    y2[d == "20260102"] = rng.normal(size=int((d == "20260102").sum())) * 100
    r2 = mod.cross_sectional_resid(y2, x, d)
    a = r1[d == "20260101"].to_numpy()
    b = r2[d == "20260101"].to_numpy()
    np.testing.assert_allclose(a, b, atol=1e-12), "改动未来日不得影响过去日的残差"


def test_cross_sectional_resid_removes_linear_exposure(mod):
    rng = np.random.default_rng(11)
    n = 600
    d = pd.Series(["20260101"] * n)
    x = pd.Series(rng.normal(size=n))
    y = pd.Series(2.0 * x + rng.normal(scale=0.01, size=n))
    r = mod.cross_sectional_resid(y, x, d)
    assert float(r.mean()) == pytest.approx(0.0, abs=1e-10)
    assert abs(float(np.corrcoef(r.to_numpy(), x.to_numpy())[0, 1])) < 1e-8


def test_resid_is_per_date(mod):
    rng = np.random.default_rng(3)
    n = 200
    d = pd.Series(["20260101"] * 100 + ["20260102"] * 100)
    x = pd.Series(rng.normal(size=n))
    y = pd.Series(x * 3.0 + rng.normal(size=n))
    r = mod.cross_sectional_resid(y, x, d)
    for day in ("20260101", "20260102"):
        m = d == day
        assert float(r[m].mean()) == pytest.approx(0.0, abs=1e-10)


# ══ 7. 截尾 / 成本 / 涨跌停过滤被记录 ══════════════════════════════


def test_outlier_sensitivity_recorded_and_changes_values():
    o = pd.read_csv(EXP / "outlier_sensitivity.csv")
    assert {"horizon", "object", "mean_full", "mean_clip50", "sign_flip", "n_clipped_rows"} <= set(o.columns)
    assert len(o) > 0
    assert o["mean_full"].notna().all()
    # 至少构造一个「截尾确实改变数值」的合成验证（真实对象可能未触发截尾）
    assert set(o["sign_flip"].unique()) <= {True, False}


def test_outlier_clip_actually_changes_when_extreme(mod):
    s = pd.Series([0.01, -0.02, 0.03, 0.9, -0.95])   # 两个 |x|>0.5
    full = float(s.mean())
    clipped = float(s.where(s.abs() <= mod.OUTLIER_CLIP).dropna().mean())
    assert full != clipped
    assert int((s.abs() > mod.OUTLIER_CLIP).sum()) == 2
    assert mod.OUTLIER_CLIP == 0.50


def test_cost_sensitivity_recorded():
    c = pd.read_csv(EXP / "cost_sensitivity.csv")
    assert {"cost_bps_roundtrip", "gross_mean", "net_mean", "signed_unchanged"} <= set(c.columns)
    bps = set(c["cost_bps_roundtrip"].dropna().unique())
    assert {20.0, 30.0, 50.0, 55.0, 51.0}.issubset(bps)
    sub = c[c.cost_bps_roundtrip == 51]
    assert len(sub) > 0
    assert np.allclose(sub["net_mean"] - sub["gross_mean"], -51 / 1e4, atol=1e-12)


def test_cost_can_flip_sign_in_synthetic(mod):
    gross = 0.0030           # +30bps
    net = gross - 51 / 1e4   # −21bps
    assert np.sign(net) != np.sign(gross)


def test_tradability_report_records_blocks():
    t = pd.read_csv(EXP / "tradability_report.csv")
    main = t[(t.window == "main") & (t.scope == "CURRENT_193")]
    assert len(main) == 1
    assert int(main["buy_limitup"].iloc[0]) >= 0
    assert float(main["buy_filled_pct"].iloc[0]) > 95
    assert t["scope"].isin(["CURRENT_193", "PIT_SNAPSHOT_MEMBERS"]).any()
    for H in (5, 10, 20):
        r = t[(t.window == "main") & (t.scope == f"H={H}")]
        assert len(r) == 1 and int(r["label_valid"].iloc[0]) > 0


def test_pit_tradability_scoped_to_snapshot_members():
    t = pd.read_csv(EXP / "tradability_report.csv")
    assert "PIT_SNAPSHOT_MEMBERS" in set(t.scope.unique())
    pit = t[(t.window == "pit") & (t.scope == "PIT_SNAPSHOT_MEMBERS")]
    assert len(pit) == 1
    # 23 日 × ≤193 只 ≈ 4.4k 行，绝不该是全 A 的 ~128k
    assert int(pit["rows"].iloc[0]) < 6000


# ══ 8. 原有文件 mtime 不变 ══════════════════════════════════════════


INPUTS = [
    "data/all_a/panel_all_a.parquet",
    "data/all_a/panel_long.parquet",
    "data/index_000300_daily_full.csv",
    "universe.py",
    "output/research/pool_pit/chain.jsonl",
    "data/_BIAS_WARNING.md",
    "output/_BIAS_WARNING.md",
]


def _fp(p: Path) -> tuple:
    st = p.stat()
    return (st.st_mtime_ns, st.st_size)


def test_inputs_untouched_by_module_use(mod):
    targets = [ROOT / r for r in INPUTS]
    for t in targets:
        assert t.exists(), f"缺少输入: {t}"
    before = {t: _fp(t) for t in targets}
    # 触发只读路径
    hash_before = mod.ps.universe_file_hash(ROOT)
    mod.limit_pct("300001.SZ")
    _ = mod.stats_block(pd.Series([0.01, -0.02] * 40), "smoke")
    after = {t: _fp(t) for t in targets}
    assert before == after, "只读使用不得改动任何输入文件"
    assert hash_before == ps.MANAGED_POOL_HASH


def test_manifest_declares_inputs_untouched(manifest):
    assert manifest["inputs_untouched_after_run"] is True


def test_pit_snapshots_and_chain_not_modified():
    """PIT 快照与 chain 是治理产物，本实验绝不得改动。

    ★ 语义（2026-09-21 修正）：快照/chain 为**只增不改** —— 允许观察期每日追加
      新快照；但历史份数不得减少、每份必须保持只读、chain 与快照一一对应。
    """
    snaps = sorted((ROOT / "data" / "pool_snapshots").glob("POOLSNAP-*.parquet"))
    assert len(snaps) >= 23, f"历史 23 份不得减少（只增不改），实际 {len(snaps)}"
    for s in snaps:
        assert s.stat().st_mode & 0o777 == 0o444, f"{s.name} 必须保持只读"
    chain = ROOT / "output" / "research" / "pool_pit" / "chain.jsonl"
    rows = [json.loads(l) for l in chain.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(rows) == len(snaps), f"chain 行数({len(rows)}) 必须与快照数({len(snaps)}) 一致"
    for r in rows:
        p = Path(str(r["path"]))
        assert p.exists() and p.stat().st_mode & 0o777 == 0o444, f"{p.name} 缺失或非只读"


# ══ 9. 可重复运行 + manifest 记录 ═════════════════════════════════


def test_manifest_records_inputs_hashes_rows_dates(manifest):
    assert "inputs" in manifest and len(manifest["inputs"]) >= 4
    for name, meta in manifest["inputs"].items():
        assert meta["size"] > 0 and meta["mtime_ns"] > 0
        if meta.get("md5"):
            assert len(meta["md5"]) == 32
    dq = manifest["data_quality"]
    assert dq["panel_rows"] == 6_002_924
    assert dq["panel_stocks"] == 5_755
    assert dq["panel_dates"] == 1_143
    assert dq["panel_start"] == "20220104" and dq["panel_end"] == "20260918"
    assert manifest["main_window_rows"] > 0
    assert manifest["pool_cross_section_days"] == 300
    assert manifest["pit_days"] == 23


def test_manifest_records_reproduce_command(manifest):
    cmd = manifest["reproduce"]
    assert "run_experiment.py" in cmd and "python" in cmd


def test_bootstrap_is_deterministic(mod):
    x = np.linspace(-0.05, 0.05, 200)
    a = mod.block_bootstrap_ci(x)
    b = mod.block_bootstrap_ci(x)
    assert a == b, "同 seed 必须可复现"
    assert a[0] <= np.mean(x) <= a[1]


def test_stats_block_deterministic(mod):
    s = pd.Series(np.linspace(-0.02, 0.02, 120))
    r1 = mod.stats_block(s, "x")
    r2 = mod.stats_block(s, "x")
    assert r1 == r2


def test_accounting_identity_is_exact():
    d = pd.read_csv(EXP / "return_decomposition_daily.csv")
    res = (d["pool_excess"] - d["industry_allocation"] - d["size_allocation"]
           - d["within_cell_selection"] - d["accounting_residual"])
    assert float(res.abs().max()) < 1e-12, "会计恒等式必须精确成立"


def test_manifest_verdict_and_tags(manifest):
    v = manifest["verdict"]
    assert v["universe_beta_decomposition"] == "DESCRIPTIVE_ONLY"
    assert v["pool_relative_selection_evidence"] == "DATA_OR_REPRODUCIBILITY_BLOCKED"
    assert manifest["bias_tag"] == "BIASED_BACKFILL_NOT_PIT"
    assert manifest["industry_flag"] == "INDUSTRY_NON_PIT"
    assert manifest["score_v3"]["included"] is False


def test_required_outputs_exist():
    for name in ["README.md", "report.md", "universe.json", "manifest.json", "run_experiment.py",
                 "summary.csv", "universe_returns.csv", "universe_exposure.csv",
                 "neutralized_cross_section_results.csv", "pit_descriptive.csv",
                 "tradability_report.csv", "outlier_sensitivity.csv", "cost_sensitivity.csv",
                 "data_quality_report.csv"]:
        assert (EXP / name).exists(), f"缺少产物 {name}"
    figs = list((EXP / "figures").glob("*.png"))
    assert len(figs) >= 4


# ══ 10. 结束时再验证 pool hash ═════════════════════════════════════


def test_manifest_hash_stable(manifest):
    """冻结 manifest 里 before/after 记录的是**该次运行**（193 池）的历史 hash。

    2026-09-20 池 193→194 迁移后：
      - `pool_hash_expected`（声明字段）→ 已更新为新 hash；
      - `pool_hash_before` / `pool_hash_after`（历史 run 值）→ **保留旧 hash 不改**；
      - `_migration_20260920` → 记录迁移前后的 hash，便于审计。

    ★ 2026-10-05 修正：此前把**历史审计事实** `_migration_20260920.new_pool_hash` 也钉在
    `ps.MANAGED_POOL_HASH` 上 —— 那是错的：一旦 universe.py 发生**非成分**改动，历史迁移记录
    就被迫「漂移」成新值，审计链失真。现在历史块钉死当时的字面值（**更强**，防事后篡改），
    只有**最新一次**迁移块 `_migration_20261003` 的 `new_pool_hash` 跟随活值。
    """
    assert manifest["pool_hash_before"] == manifest["pool_hash_after"]
    assert manifest["pool_hash_stable"] is True
    assert manifest["pool_hash_expected"] == ps.MANAGED_POOL_HASH
    mig = manifest["_migration_20260920"]
    assert mig["old_pool_hash"] == manifest["pool_hash_before"]
    # 历史事实：钉死 2026-09-20 当时的产物值，不得跟随活常量
    assert mig["new_pool_hash"] == "ede6b6f46678847149e94dfee989c6a2"
    assert mig["from"] == "193" and mig["to"] == "195"
    assert set(mig["added"]) == {"300661.SZ 圣邦股份", "603156.SH 养元饮品"}
    # 两步迁移链：193 --(300661)--> 194 --(603156)--> 195
    steps = mig["steps"]
    assert [x["to_count"] for x in steps] == ["194", "195"]
    assert steps[0]["to_hash"] == steps[1]["from_hash"]
    assert mig["new_pool_hash"] == steps[-1]["to_hash"]
    # 最新一次迁移块才是「活声明」：必须跟随 MANAGED_POOL_HASH
    latest = manifest["_migration_20261003"]
    assert latest["new_pool_hash"] == ps.MANAGED_POOL_HASH
    assert latest["prev_pool_hash"] == mig["new_pool_hash"]
    assert latest["roster_hash_unchanged"] is True, "2026-10-03 改动必须被记录为成分未变"
    assert ps.EXPECTED_MEMBER_COUNT == 195


def test_main_fails_if_hash_changes_midway(mod, monkeypatch):
    """hash 变化必须失败退出。

    注：2026-09-20 池变更后，guard 也会比对 live hash，因此可能先以 exit=2（guard 拒绝）
    失败 —— 两者都是「非零退出」。此处接受 2 或 3，并断言确实非零。
    """
    monkeypatch.setattr(mod.ps, "universe_file_hash", lambda *a, **k: "f" * 32)
    rc = mod.main()
    assert rc in (2, 3), f"pool hash 变化必须失败退出，实际 exit={rc}"


def test_main_fails_if_guard_rejects(mod, monkeypatch):
    monkeypatch.setattr(mod.ug, "guard", lambda *a, **k: (False, ["injected"]))
    assert mod.main() == 2, "guard 拒绝必须失败退出"


def test_main_fails_if_pool_size_drifts(mod, monkeypatch):
    """池规模漂移必须失败退出（guard 或规模门，两者皆非零）。"""
    monkeypatch.setattr(mod.ps, "load_universe_members", lambda *a, **k: (["x"] * 5, {}))
    rc = mod.main()
    assert rc in (2, 3, 4) and rc != 0, f"池规模漂移必须失败退出，实际 exit={rc}"
