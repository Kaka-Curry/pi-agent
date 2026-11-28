# -*- coding: utf-8 -*-
"""ranking_snapshot（排序证据治理第 1 批）· 回归测试。

覆盖验收清单 13 项：
  1  warning 文件存在且含两份历史文件的 md5/size/mtime_ns；不改原 CSV
  2  缺失当日 POOLSNAP → 拒绝
  3  pool 成员 / roster hash 不一致 → 拒绝
  4  无真实全截面 score_v3 入口 → 失败留痕，不生成假快照
  5  非交易日 / 行情未更新 → 失败留痕
  6  同日成功快照或 FAILED 已存在 → 拒绝覆盖
  7  成功快照 rank 唯一、连续、覆盖 eligible 全截面
  8  NOT_INSTALLED 模块为 null 而非 0
  9  action guide 不可调用 → NOT_AVAILABLE，不模拟
 10  chain / hash / mtime 校验可发现篡改
 11  ranking guard 拒绝 NON_PIT_CONFLICTING_HISTORY 与 FAILED
 12  不修改项目 A、生产代码、pool snapshot、既有 CSV / 实验结果
 13  可复现；链记录输入 hash、行数、日期、代码版本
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

import bias_warning as bw  # noqa: E402
import ranking_snapshot as rs  # noqa: E402
import universe_guard as ug  # noqa: E402

DATE = "20260918"
CODES = [f"{i:06d}.SZ" for i in range(1, 21)]          # 20 只，含 2 只 non-eligible


# ── 夹具：假项目根 ──────────────────────────────────────────────────


@pytest.fixture()
def fake_root(tmp_path: Path) -> Path:
    r = tmp_path / "proj"
    (r / "data" / "pool_snapshots").mkdir(parents=True)
    (r / "data" / "all_a").mkdir(parents=True)
    (r / "output").mkdir(parents=True)

    # POOLSNAP
    rh = rs.roster_hash(CODES)
    pd.DataFrame({
        "as_of": DATE, "snapshot_id": f"POOLSNAP-{DATE}", "ts_code": CODES,
        "name": CODES, "roster_hash": rh, "membership_confidence": "HISTORICAL_COMPLETE",
    }).to_parquet(r / "data" / "pool_snapshots" / f"POOLSNAP-{DATE}.parquet", index=False)

    # 生产打分产物（全截面）
    n = len(CODES)
    pd.DataFrame({
        "trade_date": ["2026-09-18"] * n,
        "ts_code": CODES,
        "name": CODES,
        "close": np.linspace(10, 100, n),
        "score_v4": np.linspace(0.9, 0.1, n),
        "score_v3": np.linspace(0.1, 0.9, n),
        "score_v3_legacy": np.linspace(0.1, 0.9, n),
        "score_v3_launch": np.linspace(0.8, 0.2, n),
        "score_v3_reversal": np.linspace(0.7, 0.3, n),
        "score_v3_rhythm": np.linspace(0.6, 0.4, n),
        "score_v2_factor": np.linspace(0.5, 0.1, n),
        "score_eligible_new": [True] * (n - 2) + [False, False],
    }).to_csv(r / "output" / "signal_demo_all.csv", index=False)

    # 因子面板
    rows = []
    for c in CODES:
        for d in (DATE,):
            rows.append({"ts_code": c, "date": d, "close": 50.0, "amount": 100_000.0})
    pd.DataFrame(rows).to_parquet(r / "data" / "all_a" / "panel_long.parquet", index=False)

    # 代码 / 输入占位（供 hash 计算）
    for f in ("signal_demo.py", "scoring_v4.py", "scoring_v3.py", "scoring_config.py", "scoring_common.py"):
        (r / f).write_text("# stub\n", encoding="utf-8")
    (r / "data" / "input_data_with_factors.csv").write_text("trade_date,ts_code\n", encoding="utf-8")
    return r


@pytest.fixture()
def paths(fake_root: Path) -> rs.RankPaths:
    return rs.RankPaths(
        root=fake_root,
        snapshot_dir=fake_root / "data" / "ranking_snapshots",
        chain_path=fake_root / "output" / "research" / "ranking_pit" / "chain.jsonl",
        changelog_path=fake_root / "output" / "research" / "ranking_pit" / "CHANGELOG.md",
        pool_snapshot_dir=fake_root / "data" / "pool_snapshots",
    )


def _mk(paths: rs.RankPaths, d: str = DATE) -> dict:
    return rs.create_ranking_snapshot(d, paths)


# ══ 1. warning 文件 ═════════════════════════════════════════════════


def test_score_history_warnings_exist_and_contain_frozen_baseline():
    targets = bw.score_history_targets(ROOT)
    assert len(targets) == 2
    for p in targets:
        assert p.exists(), f"缺少警示文件: {p}"
        txt = p.read_text(encoding="utf-8")
        for phrase in bw.score_history_required_phrases():
            assert phrase in txt, f"{p} 缺少必需文本: {phrase!r}"
        assert p.stat().st_mode & 0o777 == 0o444, f"{p} 应为只读"


def test_source_warning_covers_both_files_explicitly():
    txt = (ROOT / "output" / bw.WARNING_FILENAME_SCORE_HISTORY).read_text(encoding="utf-8")
    assert "data/rec_backfill_topN.csv" in txt
    assert "output/paper_ab_picks.csv" in txt


def test_score_history_originals_unchanged():
    """按 **每个件的真实形态** 各自断言其非平凡不变量（2026-10-06 D2-②）。

    说明：`data/rec_backfill_topN.csv` 曾被声明为 `mode="strict"`（整文件字节级不可变），
    实测语义却是**滚动 500 日窗口**（每次重跑全量重建、丢弃最旧交易日）——判据与文件性质冲突，
    必然长期假红灯。此处的修正**不是**放宽判据，而是**换成对得上的、且更难的判据**：
    strict 件保 3 条字节级硬断言；append_only 件验单调性 + 表头 + 前缀字节；
    rolling_window 件验 表头 / 窗口天数 / 共享交易日逐行一致 / 丢弃序。断言只增不减。
    """
    fps = bw.score_history_fingerprints(ROOT)
    assert len(fps) == 2
    for f in fps:
        assert f["present"] is True
        assert f["unchanged"] is True, f"{f['path']} 已被改动！"
        assert f["verification_scope"], f"{f['path']} 必须声明核验范围"
        if f["mode"] == "strict":
            # 一次性回填件：整文件字节级不可变
            assert f["md5"] == f["frozen_md5"]
            assert f["size"] == f["frozen_size"]
            assert f["mtime_ns"] == f["frozen_mtime_ns"]
        elif f["mode"] == "append_only":
            # 逐日 append 件：单调性 + 表头逐字不变 + 前缀字节未被改写
            # （整文件 md5/size/mtime 只代表冻结时刻，对 append 件不是判据）
            assert f["size_not_shrunk"] is True
            assert f["mtime_not_earlier"] is True
            assert f["header_unchanged"] is True
            assert f["prefix_unchanged"] is True
        elif f["mode"] == "rolling_window":
            # 滚动窗口件：判据四项，缺一不可
            assert f["header_unchanged"] is True, "表头被改写"
            assert f["window_length_ok"] is True, "窗口天数与声明不符"
            assert f["n_distinct_days"] == f["declared_window_length"]
            assert f["shared_days_unchanged"] is not False, "共享交易日被就地改写"
            assert f["drop_is_prefix"] is not False, "丢弃不在最旧端（疑似中间插入/删段）"
            # 声明更正必须留档，且「窗口外已销毁」必须被明文登记
            assert f["declared_mode_original"] == "strict"
            assert f["anchor_present"] is True, "滚动窗口判据必须有锚点，否则退化成自证"
            assert "窗口外交易日已销毁" in f["residual_gap"]
        else:
            pytest.fail(f"未知 mode: {f['mode']!r} —— 新形态必须显式定义判据，不得默认放行")


def test_rolling_window_criterion_is_non_trivial(tmp_path: Path):
    """滚动窗口判据必须**非平凡**：合法滚动放行，就地改写/表头变/窗口缩/中间丢日 一律拦下。

    这是 2026-10-06 D2-② 的核心验收 —— 新判据不得退化成「无条件通过」。
    """
    entry = dict(bw.FROZEN_SCORE_HISTORY[0])
    entry["window_length"] = 3
    entry["expected_header"] = "trade_date,raw_rank,ts_code,score_v3"
    p = tmp_path / "rolling.csv"

    def _write(days: list[str], tweak: tuple[str, int] | None = None) -> None:
        rows = ["trade_date,raw_rank,ts_code,score_v3"]
        for d in days:
            for i in (1, 2):
                v = "0.9" if i == 1 else "0.1"
                if tweak == (d, i):
                    v = "0.5"
                rows.append(f"{d},{i},00000{i}.SZ,{v}")
        p.write_text("\n".join(rows) + "\n", encoding="utf-8")

    _write(["20240101", "20240102", "20240103"])
    anchor = {
        "schema": bw.ROLLING_WINDOW_ANCHOR_SCHEMA,
        "path": entry["path"],
        "anchor_at": "2026-10-06",
        "date_max": "20240103",
        "day_digests": bw.rolling_window_scan(p)["day_digests"],
    }
    assert bw.rolling_window_verdict(p, entry, anchor)["unchanged"] is True

    # 合法滚动：丢最旧 1 日、末尾加 1 日 ⇒ 放行，且共享交易日仍逐行一致
    _write(["20240102", "20240103", "20240104"])
    v = bw.rolling_window_verdict(p, entry, anchor)
    assert v["unchanged"] is True
    assert v["drop_is_prefix"] is True
    assert v["anchor_shared_days"] == 2
    assert v["anchor_dropped_days"] == 1
    assert v["destroyed_days_range"] == ["20240101", "20240101"]

    # ① 就地改写「存续交易日」的一行 ⇒ 必须检出
    _write(["20240102", "20240103", "20240104"], tweak=("20240102", 1))
    v = bw.rolling_window_verdict(p, entry, anchor)
    assert v["shared_days_unchanged"] is False
    assert v["unchanged"] is False

    # ② 表头被改写 ⇒ 必须检出
    _write(["20240102", "20240103", "20240104"])
    p.write_text(p.read_text(encoding="utf-8").replace("trade_date,raw_rank", "trade_date,rank", 1),
                 encoding="utf-8")
    assert bw.rolling_window_verdict(p, entry, anchor)["header_unchanged"] is False

    # ③ 窗口天数不符 ⇒ 必须检出
    _write(["20240103", "20240104"])
    v = bw.rolling_window_verdict(p, entry, anchor)
    assert v["window_length_ok"] is False
    assert v["unchanged"] is False

    # ④ 从「中间」丢日（非前缀，等价于向中间插入历史日）⇒ 必须检出
    _write(["20240101", "20240103", "20240104"])
    v = bw.rolling_window_verdict(p, entry, anchor)
    assert v["drop_is_prefix"] is False
    assert v["unchanged"] is False

    # ⑤ 锚点缺失 ⇒ 判据降级并**如实声明**，不得假装核验过
    v = bw.rolling_window_verdict(p, entry, None)
    assert v["anchor_present"] is False
    assert v["shared_days_unchanged"] is None and v["drop_is_prefix"] is None
    assert "未核验" in v["verification_scope"]


def test_score_history_warning_generation_is_idempotent_and_readonly():
    targets = bw.score_history_targets(ROOT)
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in targets}
    res = bw.write_score_history_warnings(ROOT)
    res2 = bw.write_score_history_warnings(ROOT, dry_run=True)
    after = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in targets}
    assert before == after
    assert res["created"] == [] and len(res["existing"]) == 2
    assert res2["created"] == []


def test_evidence_status_constant_matches_warning():
    assert bw.EVIDENCE_STATUS_NON_PIT == "NON_PIT_CONFLICTING_HISTORY"
    txt = (ROOT / "output" / bw.WARNING_FILENAME_SCORE_HISTORY).read_text(encoding="utf-8")
    assert bw.EVIDENCE_STATUS_NON_PIT in txt


# ══ 2. 缺 POOLSNAP → 拒绝 ═══════════════════════════════════════════


def test_missing_pool_snapshot_refuses(paths: rs.RankPaths, fake_root: Path):
    (fake_root / "data" / "pool_snapshots" / f"POOLSNAP-{DATE}.parquet").unlink()
    with pytest.raises(rs.PoolSnapshotMissing) as ei:
        _mk(paths)
    assert "POOLSNAP" in str(ei.value)
    assert not paths.snapshot_file(DATE).exists(), "不得生成成功快照"
    assert paths.failed_file(DATE).exists(), "必须落 .FAILED 留痕"
    body = json.loads(paths.failed_file(DATE).read_text(encoding="utf-8"))
    assert body["error_type"] == "PoolSnapshotMissing"
    assert body["pool_snapshot_exists"] is False


# ══ 3. pool 成员 / roster hash 不一致 → 拒绝 ════════════════════════


def test_pool_roster_mismatch_refuses(paths: rs.RankPaths, fake_root: Path):
    """POOLSNAP 成员多于打分产物 → 拒绝，绝不生成部分 score_v3 快照。"""
    pf = fake_root / "data" / "pool_snapshots" / f"POOLSNAP-{DATE}.parquet"
    df = pd.read_parquet(pf)
    extra = pd.DataFrame([{**df.iloc[0].to_dict(), "ts_code": "999999.SZ"}])
    df2 = pd.concat([df, extra], ignore_index=True)
    df2["roster_hash"] = rs.roster_hash(df2["ts_code"].astype(str))
    df2.to_parquet(pf, index=False)

    with pytest.raises(rs.PoolRosterMismatch) as ei:
        _mk(paths)
    assert "缺失" in str(ei.value)
    assert not paths.snapshot_file(DATE).exists()
    assert paths.failed_file(DATE).exists()


def test_pool_roster_hash_tamper_refuses(paths: rs.RankPaths, fake_root: Path):
    pf = fake_root / "data" / "pool_snapshots" / f"POOLSNAP-{DATE}.parquet"
    df = pd.read_parquet(pf)
    df["roster_hash"] = "0" * 64
    df.to_parquet(pf, index=False)
    with pytest.raises(rs.PoolSnapshotMissing) as ei:
        _mk(paths)
    assert "不自洽" in str(ei.value)


def test_rank_roster_hash_equals_pool_roster_hash(paths: rs.RankPaths):
    rec = _mk(paths)
    assert rec["roster_hash"] == rec["pool_roster_hash"]
    assert rec["pool_snapshot_id"] == f"POOLSNAP-{DATE}"
    d = pd.read_parquet(paths.snapshot_file(DATE))
    assert set(d["roster_hash"].unique()) == {rec["pool_roster_hash"]}
    assert set(d["pool_roster_hash"].unique()) == {rec["pool_roster_hash"]}


# ══ 4. 无真实全截面 score_v3 → 失败留痕，不造假 ═════════════════════


def test_missing_score_output_refuses(paths: rs.RankPaths, fake_root: Path):
    (fake_root / "output" / "signal_demo_all.csv").unlink()
    with pytest.raises(rs.ScoreOutputUnavailable) as ei:
        _mk(paths)
    assert "signal_demo.py" in str(ei.value)
    assert not paths.snapshot_file(DATE).exists()
    body = json.loads(paths.failed_file(DATE).read_text(encoding="utf-8"))
    assert body["error_type"] == "ScoreOutputUnavailable"
    assert body["score_output_exists"] is False


def test_missing_score_column_refuses_and_names_it(paths: rs.RankPaths, fake_root: Path):
    f = fake_root / "output" / "signal_demo_all.csv"
    d = pd.read_csv(f).drop(columns=["score_v3_reversal"])
    d.to_csv(f, index=False)
    with pytest.raises(rs.ScoreOutputUnavailable) as ei:
        _mk(paths)
    assert "score_v3_reversal" in str(ei.value), "错误必须点名缺失字段"
    assert not paths.snapshot_file(DATE).exists()


def test_partial_cross_section_refuses(paths: rs.RankPaths, fake_root: Path):
    """打分产物只覆盖部分成员 → 拒绝（不得生成部分快照）。"""
    f = fake_root / "output" / "signal_demo_all.csv"
    pd.read_csv(f).iloc[:-3].to_csv(f, index=False)
    with pytest.raises(rs.PoolRosterMismatch):
        _mk(paths)
    assert not paths.snapshot_file(DATE).exists()


# ══ 5. 非交易日 / 行情未更新 → 失败留痕 ═════════════════════════════


def test_non_trading_day_refuses(paths: rs.RankPaths, fake_root: Path):
    # POOLSNAP 与打分产物都改成 20260919，但因子面板只有 20260918
    for d0, new in ((DATE, "20260919"),):
        pf = fake_root / "data" / "pool_snapshots" / f"POOLSNAP-{d0}.parquet"
        df = pd.read_parquet(pf)
        df["as_of"] = new
        df["snapshot_id"] = f"POOLSNAP-{new}"
        df.to_parquet(fake_root / "data" / "pool_snapshots" / f"POOLSNAP-{new}.parquet", index=False)
        sf = fake_root / "output" / "signal_demo_all.csv"
        s = pd.read_csv(sf)
        s["trade_date"] = "2026-09-19"
        s.to_csv(sf, index=False)
    with pytest.raises(rs.NotATradingDay) as ei:
        _mk(paths, "20260919")
    assert "数据未更新" in str(ei.value)
    assert not paths.snapshot_file("20260919").exists()
    body = json.loads(paths.failed_file("20260919").read_text(encoding="utf-8"))
    assert body["error_type"] == "NotATradingDay"


def test_stale_score_output_refuses(paths: rs.RankPaths, fake_root: Path):
    """打分产物日期 ≠ 目标日（数据未更新）→ 拒绝，不得用旧 CSV 代替。

    注：POOLSNAP 检查**优先**于陈旧检查（顺序不可颠倒），故此处需先补一个
    20260917 的 POOLSNAP，才能真正命中 staleness 分支。
    """
    import pandas as _pd
    rh = rs.roster_hash(CODES)
    _pd.DataFrame({
        "as_of": "20260917", "snapshot_id": "POOLSNAP-20260917", "ts_code": CODES,
        "name": CODES, "roster_hash": rh, "membership_confidence": "HISTORICAL_COMPLETE",
    }).to_parquet(fake_root / "data" / "pool_snapshots" / "POOLSNAP-20260917.parquet", index=False)
    # 因子面板补上 20260917（避免走 NotATradingDay 分支）
    pl = fake_root / "data" / "all_a" / "panel_long.parquet"
    d = _pd.read_parquet(pl)
    d17 = d.copy(); d17["date"] = "20260917"
    _pd.concat([d, d17], ignore_index=True).to_parquet(pl, index=False)

    with pytest.raises(rs.ScoreOutputUnavailable) as ei:
        _mk(paths, "20260917")
    assert "不一致" in str(ei.value)
    assert not paths.snapshot_file("20260917").exists()
    body = json.loads(paths.failed_file("20260917").read_text(encoding="utf-8"))
    assert body["error_type"] == "ScoreOutputUnavailable"
    assert body["score_output_trade_date"] == ["20260918"]


# ══ 6. 同日已存在 → 拒绝覆盖 ════════════════════════════════════════


def test_duplicate_snapshot_refuses_and_preserves_bytes(paths: rs.RankPaths):
    _mk(paths)
    f = paths.snapshot_file(DATE)
    before = (f.read_bytes(), f.stat().st_mtime_ns)
    with pytest.raises(rs.SnapshotAlreadyExists):
        _mk(paths)
    assert (f.read_bytes(), f.stat().st_mtime_ns) == before, "禁止覆盖"
    assert len(rs.read_chain(paths)) == 1, "被拒绝的写入不得污染链"


def test_existing_failed_marker_blocks_rewrite(paths: rs.RankPaths):
    paths.snapshot_dir.mkdir(parents=True, exist_ok=True)
    paths.failed_file(DATE).write_text("{}", encoding="utf-8")
    with pytest.raises(rs.SnapshotAlreadyExists) as ei:
        _mk(paths)
    assert "补写" in str(ei.value) or "回填" in str(ei.value)
    assert not paths.snapshot_file(DATE).exists()


def test_failed_marker_is_readonly(paths: rs.RankPaths, fake_root: Path):
    (fake_root / "data" / "pool_snapshots" / f"POOLSNAP-{DATE}.parquet").unlink()
    with pytest.raises(rs.RankingSnapshotError):
        _mk(paths)
    assert paths.failed_file(DATE).stat().st_mode & 0o777 == 0o444


# ══ 7. rank 唯一、连续、覆盖 eligible ═══════════════════════════════


def test_rank_unique_contiguous_and_covers_eligible(paths: rs.RankPaths):
    _mk(paths)
    d = pd.read_parquet(paths.snapshot_file(DATE))
    el = d[d["eligible_asof"]]
    n = len(el)
    assert n == len(CODES) - 2
    rk = sorted(el["rank"].astype(int).tolist())
    assert rk == list(range(1, n + 1)), "rank 必须 1..N 唯一连续"
    assert d[~d["eligible_asof"]]["rank"].isna().all(), "非 eligible 不得有 rank"
    # rank 与 score 单调一致
    ordered = el.sort_values("rank")["score_primary"].to_numpy()
    assert np.all(np.diff(ordered) <= 1e-12), "rank 必须按 score_primary 降序"


def test_snapshot_covers_all_pool_members(paths: rs.RankPaths):
    _mk(paths)
    d = pd.read_parquet(paths.snapshot_file(DATE))
    pool = pd.read_parquet(paths.pool_file(DATE))
    assert set(d["ts_code"]) == set(pool["ts_code"])


def test_snapshot_contract_columns_present(paths: rs.RankPaths):
    _mk(paths)
    d = pd.read_parquet(paths.snapshot_file(DATE))
    for c in rs.SNAPSHOT_COLUMNS:
        assert c in d.columns, f"缺契约列 {c}"
    assert set(d["score_primary_col"].unique()) == {"score_v4"}
    assert set(d["evidence_status"].unique()) == {rs.EVIDENCE_STATUS_PIT}


def test_snapshot_file_is_readonly(paths: rs.RankPaths):
    _mk(paths)
    assert paths.snapshot_file(DATE).stat().st_mode & 0o777 == 0o444


# ══ 8. NOT_INSTALLED 为 null 而非 0 ═════════════════════════════════


def test_not_installed_modules_are_null_not_zero(paths: rs.RankPaths):
    _mk(paths)
    d = pd.read_parquet(paths.snapshot_file(DATE))
    for col in ("serenity_score", "crowding_score", "regime_label", "action",
                "action_reason_codes", "inertia_penalty", "drawdown_penalty"):
        assert d[col].isna().all(), f"{col} 必须为 null（不得用 0 代替）"
        assert not (d[col].fillna(0) == 0).all() or d[col].isna().all()
    ms = str(d["module_status"].iloc[0])
    assert "serenity:NOT_INSTALLED" in ms
    assert "crowding:NOT_INSTALLED" in ms
    assert "regime:" in ms


def test_validation_rejects_zero_filled_module(paths: rs.RankPaths):
    _mk(paths)
    f = paths.snapshot_file(DATE)
    os.chmod(f, 0o644)
    d = pd.read_parquet(f)
    d["serenity_score"] = 0.0            # 用 0 冒充
    d.to_parquet(f, index=False)
    v = rs.validate_snapshot_file(f)
    assert any("serenity_score" in i for i in v["issues"])


# ══ 9. action guide 不可用 → NOT_AVAILABLE ══════════════════════════


def test_action_is_not_available_not_simulated(paths: rs.RankPaths):
    _mk(paths)
    d = pd.read_parquet(paths.snapshot_file(DATE))
    assert rs.ACTION_STATUS == "NOT_AVAILABLE"
    assert set(d["action_status"].unique()) == {"NOT_AVAILABLE"}
    assert d["action"].isna().all()
    assert d["action_reason_codes"].isna().all()


# ══ 10. chain / hash / mtime 篡改检测 ═══════════════════════════════


def test_chain_validates_clean(paths: rs.RankPaths):
    _mk(paths)
    assert rs.validate_chain(paths)["ok"] is True


def test_chain_detects_tampered_rank(paths: rs.RankPaths):
    _mk(paths)
    f = paths.snapshot_file(DATE)
    os.chmod(f, 0o644)
    d = pd.read_parquet(f)
    el = d[d.eligible_asof].sort_values("rank")
    d.loc[el.index[1], "rank"] = 1        # 制造重复 rank
    d.to_parquet(f, index=False)
    res = rs.validate_chain(paths)
    assert res["ok"] is False
    assert any(("rank" in i) or ("md5" in i) for i in res["issues"])


def test_chain_detects_tampered_member(paths: rs.RankPaths):
    _mk(paths)
    f = paths.snapshot_file(DATE)
    os.chmod(f, 0o644)
    d = pd.read_parquet(f)
    d.loc[0, "ts_code"] = "999999.SZ"
    d.to_parquet(f, index=False)
    res = rs.validate_chain(paths)
    assert res["ok"] is False
    assert any("roster_hash" in i or "POOLSNAP" in i for i in res["issues"])


def test_chain_detects_file_md5_change(paths: rs.RankPaths):
    _mk(paths)
    f = paths.snapshot_file(DATE)
    os.chmod(f, 0o644)
    d = pd.read_parquet(f)
    d.loc[0, "close"] = 999.0
    d.to_parquet(f, index=False)
    res = rs.validate_chain(paths)
    assert res["ok"] is False
    assert any("md5" in i for i in res["issues"])


def test_chain_detects_broken_prev_link(paths: rs.RankPaths):
    _mk(paths)
    _mk(paths, "20260917") if False else None
    rows = rs.read_chain(paths)
    rows[0]["prev_roster_hash"] = "0" * 64
    paths.chain_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows) + "\n",
        encoding="utf-8")
    assert rs.validate_chain(paths)["ok"] is False


def test_chain_detects_duplicate_snapshot_id(paths: rs.RankPaths):
    _mk(paths)
    rows = rs.read_chain(paths)
    with open(paths.chain_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rows[0], ensure_ascii=False, sort_keys=True) + "\n")
    res = rs.validate_chain(paths)
    assert res["ok"] is False
    assert any("重复" in i for i in res["issues"])


def test_chain_detects_missing_file(paths: rs.RankPaths):
    _mk(paths)
    os.chmod(paths.snapshot_file(DATE), 0o644)
    paths.snapshot_file(DATE).unlink()
    res = rs.validate_chain(paths)
    assert res["ok"] is False
    assert any("文件缺失" in i for i in res["issues"])


# ══ 11. ranking guard ═══════════════════════════════════════════════


def _rank_manifest(**over) -> dict:
    m = {
        "universe_id": "RANKING_PIT",
        "ranking_snapshot_id": "RANKSNAP-20260918",
        "evidence_status": "PIT_GENERATED",
    }
    m.update(over)
    return m


def test_guard_rejects_non_pit_conflicting_history():
    errs = ug.validate_ranking_manifest(
        _rank_manifest(evidence_status="NON_PIT_CONFLICTING_HISTORY"), chain={})
    assert errs and any("NON_PIT_CONFLICTING_HISTORY" in e for e in errs)


def test_guard_rejects_non_pit_via_bias_flags():
    errs = ug.validate_ranking_manifest(
        _rank_manifest(bias_flags=["NON_PIT_CONFLICTING_HISTORY"]), chain={})
    assert any("NON_PIT_CONFLICTING_HISTORY" in e for e in errs)


def test_guard_rejects_failed_snapshot_id():
    errs = ug.validate_ranking_manifest(
        _rank_manifest(ranking_snapshot_id="RANKSNAP-20260919.FAILED"), chain={})
    assert any("FAILED" in e for e in errs)


def test_guard_rejects_unknown_snapshot_id():
    errs = ug.validate_ranking_manifest(_rank_manifest(), chain={})
    assert any("不在 ranking_pit/chain.jsonl" in e for e in errs)


def test_guard_rejects_missing_evidence_status():
    m = _rank_manifest()
    del m["evidence_status"]
    errs = ug.validate_ranking_manifest(m, chain={})
    assert any("evidence_status" in e for e in errs)


def test_guard_rejects_wrong_universe_id():
    errs = ug.validate_ranking_manifest(_rank_manifest(universe_id="CURRENT_193_BACKFILL"), chain={})
    assert any("universe_id" in e for e in errs)


def test_guard_accepts_real_chain_snapshot():
    chain = ug._ranking_chain_ids(ROOT)
    if not chain:
        pytest.skip("尚无真实 RANKSNAP")
    sid = sorted(chain)[0]
    errs = ug.validate_ranking_manifest(_rank_manifest(ranking_snapshot_id=sid), chain=chain)
    # 真实链上快照应通过（POOLSNAP 引用与 hash 一致）
    assert errs == [], errs


def test_guard_cli_ranking_exit_code(tmp_path: Path):
    p = tmp_path / "r.json"
    p.write_text(json.dumps(_rank_manifest(evidence_status="NON_PIT_CONFLICTING_HISTORY")),
                 encoding="utf-8")
    assert ug.main(["--manifest", str(p), "--ranking"]) == 1


# ══ 12. 不修改项目 A / 生产代码 / pool snapshot / 既有 CSV ══════════


def _fp(p: Path) -> tuple:
    st = p.stat()
    return (st.st_mtime_ns, st.st_size)


def test_upstream_and_production_inputs_untouched_after_snapshot_creation(fake_root: Path,
                                                                        paths: rs.RankPaths):
    """造快照只允许新增 RANKSNAP / chain / changelog，上游一律只读。"""
    watch = [
        fake_root / "data" / "pool_snapshots" / f"POOLSNAP-{DATE}.parquet",
        fake_root / "output" / "signal_demo_all.csv",
        fake_root / "data" / "all_a" / "panel_long.parquet",
        fake_root / "universe.py",
    ]
    (fake_root / "signal_demo.py").write_text("# stub\n", encoding="utf-8")
    before = {p: _fp(p) for p in watch if p.exists()}
    _mk(paths)
    after = {p: _fp(p) for p in watch if p.exists()}
    assert before == after, "上游输入不得被改动"


def test_real_repo_pool_snapshots_and_chain_untouched():
    """★ 语义（2026-09-21 修正）：PIT 快照/chain 是**只增不改**。

    允许每日**追加**新快照（观察期既定动作）；但：
      · 历史份数不得减少；
      · 每份快照必须保持**只读**（0o444）⇒ 历史内容不可被改写；
      · chain 行数必须与快照数**一一对应**，且每行指向的快照仍存在且只读。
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


def test_real_repo_production_files_untouched():
    for rel, _, _ in [("universe.py", 0, 0)]:
        pass
    assert (ROOT / "universe.py").exists()
    assert rs.file_md5(ROOT / "universe.py") == ug.MANAGED_POOL_HASH
    assert (ROOT / "data" / "rec_backfill_topN.csv").exists()
    assert (ROOT / "output" / "paper_ab_picks.csv").exists()
    fps = bw.score_history_fingerprints(ROOT)
    assert len(fps) == 2
    for f in fps:
        assert f["unchanged"] is True
        # 每个形态都要有**可复现**的判据，且不得退化为「无条件通过」
        assert f["verification_scope"], f"{f['path']} 必须声明核验范围"
        assert f["mode"] in ("strict", "append_only", "rolling_window"), f"未定义的形态: {f['mode']!r}"
        # ⚠️ 三个原文件（universe.py + 上表两个 CSV）的 mtime 只由本测试读取，不被改写
        assert f["mtime_ns"] > 0


def test_existing_research_dirs_untouched():
    for d in ("universe_beta_decompose_20260919", "pe_conditional_ic_2026Q4"):
        assert (ROOT / "output" / "research" / d).exists()


def test_module_does_not_write_to_production_outputs(fake_root: Path, paths: rs.RankPaths):
    """RANKSNAP 只新增自己的产物，不碰 signal_demo_*.csv 等生产输出。"""
    prod = list((fake_root / "output").glob("signal_demo_*.csv"))
    before = {p: _fp(p) for p in prod}
    _mk(paths)
    after = {p: _fp(p) for p in prod}
    assert before == after


# ══ 13. 可复现 + 链记录 ═════════════════════════════════════════════


def test_chain_records_hashes_rows_dates_and_code_version(paths: rs.RankPaths):
    rec = _mk(paths)
    for k in ("input_data_hash", "factor_data_hash", "config_hash", "code_hash",
              "n_members", "n_ranked", "as_of", "rule_version", "evidence_status",
              "score_output_trade_date", "file_md5", "saved_at"):
        assert k in rec, f"链记录缺 {k}"
    assert rec["n_members"] == len(CODES) and rec["n_ranked"] == len(CODES) - 2
    assert rec["as_of"] == DATE
    assert rec["score_output_trade_date"] == [DATE]
    assert rec["rule_version"] == rs.RULE_VERSION
    assert len(rec["file_md5"]) == 32
    assert rec["code_hash"] and len(rec["code_hash"]) == 32
    assert isinstance(rec["code_files"], dict) and "signal_demo.py" in rec["code_files"]


def test_code_hash_changes_when_code_changes(fake_root: Path):
    h1, _ = rs.combined_code_hash(fake_root)
    (fake_root / "scoring_v3.py").write_text("# changed\n", encoding="utf-8")
    h2, _ = rs.combined_code_hash(fake_root)
    assert h1 != h2, "代码变化必须改变 code_hash"


def test_deterministic_roster_hash():
    assert rs.roster_hash(CODES) == rs.roster_hash(list(reversed(CODES)))
    assert rs.roster_hash(CODES) == rs.roster_hash(CODES + [CODES[0]])


def test_changelog_written_and_append_only(paths: rs.RankPaths):
    _mk(paths)
    txt1 = paths.changelog_path.read_text(encoding="utf-8")
    assert "RANKSNAP-20260918" in txt1
    assert rs.RULE_VERSION in txt1
    assert "NOT_AVAILABLE" in txt1
    assert "NOT_INSTALLED" in txt1


def test_snapshot_id_and_paths_contract():
    assert rs.SNAPSHOT_ID_PREFIX == "RANKSNAP-"
    assert rs.SNAPSHOT_SUFFIX == ".parquet"
    assert rs.FAILED_SUFFIX == ".FAILED"
    assert rs.EVIDENCE_STATUS_PIT == "PIT_GENERATED"


def test_no_secret_leak_in_failed_marker(paths: rs.RankPaths, fake_root: Path,
                                         monkeypatch):
    monkeypatch.setattr(rs, "load_score_output",
                        lambda *a, **k: (_ for _ in ()).throw(
                            rs.ScoreOutputUnavailable("token=abc123SECRET failed")))
    with pytest.raises(rs.RankingSnapshotError):
        _mk(paths)
    body = paths.failed_file(DATE).read_text(encoding="utf-8")
    assert "abc123SECRET" not in body, "不得泄露 token/secret"
    assert "token=***" in body
