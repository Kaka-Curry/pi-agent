# -*- coding: utf-8 -*-
"""publish_latest_score_snapshot（最新快照发布器）· 回归测试。

运行：``/Users/kaka/miniconda3/bin/python -m pytest test_publish_latest_score_snapshot.py -q``

覆盖任务书第 7 条要求的 7 类场景 + 附加门控：
  1  成功发布（latest manifest + 4 个附属指针 + history 版本 + audit SUCCESS）
  2  文件缺失 → FAILED，且**不覆盖**上一个 SUCCESS 的 latest
  3  哈希不符 → FAILED（`--expect-sha` 声明值与实测不符）
  4  行数为零 → FAILED
  5  日期不符 → FAILED
  6  重复发布幂等 → IDEMPOTENT_NOOP，published_at 不变
  7  原子发布失败回滚 → FAILED，latest 与附属指针恢复到发布前内容
  附加 A  dry-run 完全不落盘
  附加 B  陈旧 as_of → STALE，不发布
  附加 C  白名单内 FAIL（C2）→ 降级发布；--strict 忽略白名单 → FAILED
  附加 D  非交易日 → FAILED（V1）
  附加 E  发布不改动任何输入业务文件（逐文件哈希比对）
  附加 F  role 覆盖 + publish_mode=none
  附加 G  零外部依赖自检

白名单机制（V8，任务书第二轮）：
  8   非白名单 FAIL（C1/C9）→ FAILED，保留上一次成功快照
  9   白名单与 C2 同时 FAIL，只要有一个不在白名单 → FAILED
  10  策略文件缺失 / JSON 非法 / 缺 safe_degrade_allowlist → FAILED（fail-closed）
  11  空白名单 [] 是合法策略（含义「任何 FAIL 都拒发」），与缺失文件不同
  12  改白名单（[] 或加入 C9）→ 裁决随之改变（证明白名单来自配置而非硬编码）
  13  manifest 回显生效的白名单版本（policy_version + 配置 sha256 + allowlist_version）
  14  策略内容一变 → allowlist_version 随之改变
  15  sanity 缺 items → FAILED（FAIL 无法枚举）
  16  n_fail 与 items 中 FAIL 明细数不一致 → FAILED
  17  --policy / 环境变量 LATEST_SNAPSHOT_POLICY 覆盖策略路径
  18  白名单裁决不产生副作用：FAILED 时既有 latest 与指针字节级不变

边界：全部测试在 ``tmp_path`` 内构造 fixture 根，**不触碰**真实项目产物。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE / "scripts"))

import publish_latest_score_snapshot as P  # noqa: E402

D = "20260922"
D_OLD = "20260921"


# ── fixture 构造 ────────────────────────────────────────────────────────────

def _utime_after_close(path: Path, d: str, hour: int = 16) -> None:
    ts = datetime.strptime(d, "%Y%m%d").replace(hour=hour, minute=0, second=0).timestamp()
    os.utime(path, (ts, ts))


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_parquet(path: Path, df: pd.DataFrame) -> Path:
    """pandas.to_parquet 不会自建父目录 → 必须先 mkdir。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path)
    return path


def _write_csv(path: Path, df: pd.DataFrame) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    return path


def build_root(tmp_path: Path, d: str = D, *, fail_ids: tuple = (), n_warn: int = 0,
               cal_open: int = 1, with_ranksnap: bool = True,
               score_rows: int = 5, cand_rows: int = 4,
               allowlist: tuple = ("C2",), write_policy: bool = True,
               audit_items: bool = True, n_fail_override=None,
               policy_rel: str = P.POLICY_REL_PATH) -> Path:
    """构造一个最小可发布的项目 fixture 根。

    ``fail_ids``  让哪些自检项 FAIL（sanity items 的 status 与 n_fail 自动保持一致）。
    ``allowlist`` 写进策略文件的降级白名单；``write_policy=False`` 则不写策略文件。
    ``audit_items=False`` 省略 sanity 的 items 列表（验 V8_AUDIT_FAIL_IDS_UNVERIFIABLE）。
    ``n_fail_override``  强行写一个与 items 不一致的 n_fail（验计数不一致拒绝）。
    """
    root = tmp_path / "proj"
    (root / "output").mkdir(parents=True, exist_ok=True)

    # 评分权重来源
    _write(root / "scoring_config.py", (
        "# -*- coding: utf-8 -*-\n"
        '"""fixture"""\n'
        "V3_W_LAUNCH = 0.45\n"
        "V3_W_REVERSAL = 0.15\n"
        "V3_W_VOLUME_RHYTHM = 0.40\n"
        "V3_W_FACTOR = 0.00\n"
    ))
    # 风控规则版本来源
    _write(root / "ranking_snapshot.py", 'RULE_VERSION = "RANKSNAP/v1"\n')
    _write(root / "pool_snapshot.py", 'RULE_VERSION = "POOL_SNAPSHOT/v1"\n')
    _write(root / "holdings_guardian.py", "# fixture guardian\n")
    # 股票池来源
    _write(root / "WATCH_POOL.txt", "603256.SH\n688795.SH\n")

    # 交易日历
    cal_dir = root / "trade_cal"
    cal_dir.mkdir(parents=True, exist_ok=True)
    _write_parquet(cal_dir / "cal_20260101_20261231.parquet",
                   pd.DataFrame({"cal_date": [d, D_OLD], "is_open": [cal_open, 1]}))

    # ① candidate_report：有日期的 markdown 表
    md = [f"# 候选分数复盘 · {d[:4]}-{d[4:6]}-{d[6:]}", ""]
    md += ["| # | 代码 | 名称 |", "|--:|------|------|"]
    md += [f"| {i} | {603256 + i:06d}.SH | 标的{i} |" for i in range(1, cand_rows + 1)]
    _write(root / f"output/recap/candidate_ml_{d}.md", "\n".join(md) + "\n")

    # ② ranking_snapshot：RANKSNAP parquet
    if with_ranksnap:
        _write_parquet(root / f"data/ranking_snapshots/RANKSNAP-{d}.parquet", pd.DataFrame({
            "ts_code": [f"{600000 + i:06d}.SH" for i in range(3)],
            "rank": [1, 2, 3], "score_v3": [0.9, 0.8, 0.7],
            "trade_date": [d] * 3,
        }))

    # ③ score_snapshot：有日期名 + trade_date 列的 CSV
    rows = [{"trade_date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "ts_code": f"{600000 + i:06d}.SH",
             "score_v3": round(0.9 - i * 0.01, 4), "score_pipeline_version": "v3.7"}
            for i in range(score_rows)]
    _write_csv(root / f"output/recap/scores_all_{d}.csv", pd.DataFrame(rows))

    # ④ run_audit：sanity json（items 的 FAIL 集合与 n_fail 必须自洽）
    fail_set = {str(x).upper() for x in fail_ids}
    items = [{"id": f"C{i}", "title": f"检查{i}",
              "status": ("FAIL" if f"C{i}" in fail_set else
                         ("WARN" if i <= n_warn else "PASS")),
              "detail": (f"C{i} 明细：fixture 制造" if f"C{i}" in fail_set else f"检查{i} 通过")}
             for i in range(1, 16)]
    n_fail = len(fail_set) if n_fail_override is None else n_fail_override
    audit_doc = {"as_of": d, "generated_at": f"{d[:4]}-{d[4:6]}-{d[6:]}T20:30:00",
                 "n_fail": n_fail, "n_warn": n_warn}
    if audit_items:
        audit_doc["items"] = items
    _write(root / f"output/sanity_check/sanity_{d}.json",
           json.dumps(audit_doc, ensure_ascii=False, indent=2))

    # ⑤ 降级白名单策略（配置文件，不硬编码在脚本里）
    if write_policy:
        _write(root / policy_rel, json.dumps({
            "policy_version": "LATEST_SNAPSHOT_POLICY/v1",
            "safe_degrade_allowlist": list(allowlist),
            "core_check_ids": ["C1", "C3", "C4", "C5", "C6", "C7", "C8", "C9",
                               "C10", "C11", "C12", "C13", "C14", "C15"],
        }, ensure_ascii=False, indent=2))

    # 行情快照（V2 的证据）
    tech = root / f"output/technicals/technicals_{d}.csv"
    _write_csv(tech, pd.DataFrame([
        {"trade_date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "ts_code": f"{600000 + i:06d}.SH",
         "close": 10.0 + i} for i in range(20)]))
    _utime_after_close(tech, d, hour=16)

    # 池快照
    _write_parquet(root / f"data/pool_snapshots/POOLSNAP-{d}.parquet",
                   pd.DataFrame({"ts_code": [f"{600000 + i:06d}.SH" for i in range(3)]}))
    return root


def pubs(root: Path, asof: str = D, *,
         overrides=None, expect_sha=None, dry_run=False,
         strict=False, publish_mode="copy", strict_stale=True,
         now=None, policy_path=None) -> dict:
    return P.run(
        root=root, asof=asof, out_dir=root / "output/latest", audit_dir=root / "output/audit",
        cal_dirs=[root / "trade_cal"], overrides=overrides or {},
        expect_sha=expect_sha or {}, publish_mode=publish_mode, dry_run=dry_run,
        strict=strict, now=now or datetime(2026, 9, 22, 20, 45, 0),
        strict_stale=strict_stale, policy_path=policy_path,
    )


@pytest.fixture(autouse=True)
def _isolate_policy_env(monkeypatch):
    """策略路径环境变量不得污染测试（否则本地 shell 一设就改变测试语义）。"""
    monkeypatch.delenv(P.POLICY_ENV_VAR, raising=False)
    yield


def _hash_tree(root: Path, rels) -> dict:
    return {r: hashlib.sha256((root / r).read_bytes()).hexdigest() for r in rels if (root / r).is_file()}


INPUT_RELS = (
    f"output/recap/candidate_ml_{D}.md",
    f"data/ranking_snapshots/RANKSNAP-{D}.parquet",
    f"output/recap/scores_all_{D}.csv",
    f"output/sanity_check/sanity_{D}.json",
    f"output/technicals/technicals_{D}.csv",
    f"data/pool_snapshots/POOLSNAP-{D}.parquet",
)


# ── 1. 成功发布 ─────────────────────────────────────────────────────────────

def test_publish_success(tmp_path):
    root = build_root(tmp_path)
    res = pubs(root)

    assert res["status"] == P.ST_SUCCESS, res["manifest"]["hard_failures"]
    latest = root / "output/latest"
    man = json.loads((latest / P.MANIFEST_NAME).read_text(encoding="utf-8"))

    assert man["as_of_date"] == D
    assert man["status"] == P.ST_SUCCESS
    assert set(man["roles"]) == set(P.ROLES)
    # 四角色全部走主源
    assert {v["resolved_via"] for v in man["roles"].values()} == {"PRIMARY"}
    # 版本四项齐全
    assert all(man["versions"].values()), man["versions"]
    assert man["versions"]["model_version"] == "v3.7"
    # 行数 > 0 且与 fixture 一致
    assert man["row_counts"][P.ROLE_SCORE] == 5
    assert man["row_counts"][P.ROLE_CANDIDATE] == 4
    assert man["row_counts"][P.ROLE_RANKING] == 3
    # 四个附属指针落盘且名称正确
    for role, fn in P.LATEST_FILENAMES.items():
        assert (latest / fn).is_file(), fn
        assert man["latest_pointers"][role] == fn
    # 历史版本（只增不删）
    hist = list((latest / "history" / D).glob(f"{P.MANIFEST_NAME}.*.json"))
    assert len(hist) == 1
    # 审计
    audit = json.loads((root / f"output/audit/{P.AUDIT_PREFIX}{D}.json").read_text(encoding="utf-8"))
    assert audit["last_status"] == P.ST_SUCCESS
    assert len(audit["entries"]) == 1
    # 边界声明
    b = man["boundary"]
    assert b["generates_trade_instructions"] is False
    assert b["calls_hermes"] is False
    assert b["deleted_or_rewrote_dated_snapshots"] is False


# ── 2. 文件缺失 ─────────────────────────────────────────────────────────────

def test_publish_missing_file_keeps_previous_latest(tmp_path):
    root = build_root(tmp_path)
    ok = pubs(root)
    assert ok["status"] == P.ST_SUCCESS
    before = (root / "output/latest" / P.MANIFEST_NAME).read_text(encoding="utf-8")

    # 删掉主源（无备选源）→ 硬失败
    os.remove(root / f"data/ranking_snapshots/RANKSNAP-{D}.parquet")
    res = pubs(root, now=datetime(2026, 9, 22, 21, 10, 0))

    assert res["status"] == P.ST_FAILED
    codes = {h["code"] for h in res["manifest"]["hard_failures"]}
    assert "V5_ROLE_FILE_MISSING" in codes
    # 不覆盖上一个 SUCCESS
    assert (root / "output/latest" / P.MANIFEST_NAME).read_text(encoding="utf-8") == before
    audit = json.loads((root / f"output/audit/{P.AUDIT_PREFIX}{D}.json").read_text(encoding="utf-8"))
    assert audit["last_status"] == P.ST_FAILED
    assert audit["entries"][-1]["latest_pointer_unchanged"] is True
    assert len(audit["entries"]) == 2  # 追加而非覆盖


# ── 3. 哈希不符 ─────────────────────────────────────────────────────────────

def test_publish_sha_mismatch(tmp_path):
    root = build_root(tmp_path)
    res = pubs(root, expect_sha={P.ROLE_SCORE: "0" * 64})
    assert res["status"] == P.ST_FAILED
    codes = {h["code"] for h in res["manifest"]["hard_failures"]}
    assert "V5_SOURCE_SHA_MISMATCH" in codes
    assert not (root / "output/latest" / P.MANIFEST_NAME).exists()

    # 声明正确哈希 → 通过
    real = hashlib.sha256((root / f"output/recap/scores_all_{D}.csv").read_bytes()).hexdigest()
    ok = pubs(root, expect_sha={P.ROLE_SCORE: real})
    assert ok["status"] == P.ST_SUCCESS


# ── 4. 行数为零 ─────────────────────────────────────────────────────────────

def test_publish_row_count_zero(tmp_path):
    root = build_root(tmp_path)
    # 只有表头、无数据行
    pd.DataFrame(columns=["trade_date", "ts_code", "score_v3", "score_pipeline_version"]).to_csv(
        root / f"output/recap/scores_all_{D}.csv", index=False)
    res = pubs(root)
    assert res["status"] == P.ST_FAILED
    assert "V4_ROW_COUNT_ZERO" in {h["code"] for h in res["manifest"]["hard_failures"]}
    assert not (root / "output/latest" / P.MANIFEST_NAME).exists()


# ── 5. 日期不符 ─────────────────────────────────────────────────────────────

def test_publish_date_mismatch(tmp_path):
    root = build_root(tmp_path)
    # 候选报告内容日期被改成别的交易日
    _write(root / f"output/recap/candidate_ml_{D}.md",
           "# 候选分数复盘 · 2026-09-21\n\n| # | 代码 |\n|--:|------|\n| 1 | 600001.SH |\n")
    res = pubs(root)
    assert res["status"] == P.ST_FAILED
    assert "V5_ROLE_ASOF_MISMATCH" in {h["code"] for h in res["manifest"]["hard_failures"]}


# ── 6. 重复发布幂等 ─────────────────────────────────────────────────────────

def test_publish_idempotent(tmp_path):
    root = build_root(tmp_path)
    r1 = pubs(root, now=datetime(2026, 9, 22, 20, 45, 0))
    assert r1["status"] == P.ST_SUCCESS
    m1 = (root / "output/latest" / P.MANIFEST_NAME).read_text(encoding="utf-8")

    r2 = pubs(root, now=datetime(2026, 9, 22, 21, 30, 0))
    assert r2["status"] == P.ST_IDEMPOTENT
    m2 = (root / "output/latest" / P.MANIFEST_NAME).read_text(encoding="utf-8")
    assert m1 == m2, "幂等重复发布不得改写 latest manifest（含 published_at）"
    # 历史版本仍只有 1 份
    assert len(list((root / "output/latest/history" / D).glob(f"{P.MANIFEST_NAME}.*.json"))) == 1
    # 审计记的是幂等
    audit = json.loads((root / f"output/audit/{P.AUDIT_PREFIX}{D}.json").read_text(encoding="utf-8"))
    assert audit["last_status"] == P.ST_IDEMPOTENT

    # 输入变化 → 重新发布（REPUBLISHED 语义）
    p = root / f"output/recap/scores_all_{D}.csv"
    df = pd.read_csv(p)
    df.loc[len(df)] = {"trade_date": "2026-09-22", "ts_code": "600999.SH",
                       "score_v3": 0.1, "score_pipeline_version": "v3.7"}
    df.to_csv(p, index=False)
    r3 = pubs(root, now=datetime(2026, 9, 22, 21, 40, 0))
    assert r3["status"] == P.ST_SUCCESS
    assert len(list((root / "output/latest/history" / D).glob(f"{P.MANIFEST_NAME}.*.json"))) == 2


# ── 7. 原子发布失败回滚 ─────────────────────────────────────────────────────

def test_atomic_publish_failure_rollback(tmp_path, monkeypatch):
    root = build_root(tmp_path)
    r1 = pubs(root, now=datetime(2026, 9, 22, 20, 45, 0))
    assert r1["status"] == P.ST_SUCCESS
    latest = root / "output/latest"
    man_before = (latest / P.MANIFEST_NAME).read_bytes()
    ptr_before = {fn: (latest / fn).read_bytes() for fn in P.LATEST_FILENAMES.values()}

    # 改输入（避免幂等短路）
    p = root / f"output/recap/scores_all_{D}.csv"
    df = pd.read_csv(p)
    df.loc[len(df)] = {"trade_date": "2026-09-22", "ts_code": "600888.SH",
                       "score_v3": 0.05, "score_pipeline_version": "v3.7"}
    df.to_csv(p, index=False)

    real_replace = os.replace
    state = {"raised": False}

    def flaky_replace(src, dst, *a, **k):
        if not state["raised"] and str(dst).endswith(P.MANIFEST_NAME):
            state["raised"] = True
            raise OSError("simulated os.replace failure")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(P.os, "replace", flaky_replace)
    rc = P.main([
        "--root", str(root), "--as-of", D,
        "--out-dir", str(latest), "--audit-dir", str(root / "output/audit"),
        "--trade-cal-dir", str(root / "trade_cal"),
    ])
    monkeypatch.undo()

    assert rc == 2
    assert state["raised"] is True
    # latest manifest 与全部附属指针都回到发布前内容
    assert (latest / P.MANIFEST_NAME).read_bytes() == man_before
    for fn, blob in ptr_before.items():
        assert (latest / fn).read_bytes() == blob, f"{fn} 未回滚"
    # 没有残留 tmp
    assert not list(latest.glob("*.tmp"))
    audit = json.loads((root / f"output/audit/{P.AUDIT_PREFIX}{D}.json").read_text(encoding="utf-8"))
    assert audit["last_status"] == P.ST_FAILED
    assert audit["entries"][-1]["hard_failures"][0]["code"] == "ATOMIC_PUBLISH_FAILED"


# ── 附加 A：dry-run 完全不落盘 ──────────────────────────────────────────────

def test_dry_run_writes_nothing(tmp_path):
    root = build_root(tmp_path)
    res = pubs(root, dry_run=True)
    assert res["status"] == P.ST_SUCCESS
    assert res["published"] is False
    assert not (root / "output/latest").exists()
    assert not (root / "output/audit").exists()
    assert res["manifest"]["publisher"]["dry_run"] is True


# ── 附加 B：陈旧 as_of → STALE ──────────────────────────────────────────────

def test_stale_asof_rejected(tmp_path):
    root = build_root(tmp_path)
    # D 已有完整产物 → D_OLD 落后；再造一套 D_OLD 的产物，证明拒绝原因是「陈旧」而非「缺文件」
    _write(root / f"output/recap/candidate_ml_{D_OLD}.md",
           f"# 候选分数复盘 · {D_OLD[:4]}-{D_OLD[4:6]}-{D_OLD[6:]}\n\n"
           "| # | 代码 |\n|--:|------|\n| 1 | 600001.SH |\n")
    _write_csv(root / f"output/recap/scores_all_{D_OLD}.csv",
               pd.DataFrame([{"trade_date": "2026-09-21", "ts_code": "600000.SH",
                              "score_v3": 0.5, "score_pipeline_version": "v3.7"}]))
    _write_parquet(root / f"data/ranking_snapshots/RANKSNAP-{D_OLD}.parquet",
                   pd.DataFrame({"ts_code": ["600000.SH"], "trade_date": [D_OLD]}))
    _write(root / f"output/sanity_check/sanity_{D_OLD}.json",
           json.dumps({"as_of": D_OLD, "n_fail": 0, "n_warn": 0, "items": []}))
    tech = root / f"output/technicals/technicals_{D_OLD}.csv"
    _write_csv(tech, pd.DataFrame([{"trade_date": "2026-09-21", "ts_code": "600000.SH",
                                    "close": 10.0}]))
    _utime_after_close(tech, D_OLD, hour=16)

    res = pubs(root, asof=D_OLD)
    assert res["status"] == P.ST_STALE
    assert res["published"] is False
    assert "STALE_ASOF_NOT_LATEST" in {h["code"] for h in res["manifest"]["hard_failures"]}
    # 硬失败里不包含「文件缺失」→ 证明是陈旧而非缺件
    assert "V5_ROLE_FILE_MISSING" not in {h["code"] for h in res["manifest"]["hard_failures"]}
    assert not (root / "output/latest" / P.MANIFEST_NAME).exists()


# ── 附加 C：白名单内 FAIL 降级放行；--strict 忽略白名单阻断 ─────────────────

def test_degraded_publishes_with_caveats_and_strict_blocks(tmp_path):
    # 当日唯一 FAIL = C2（在白名单内）→ 允许降级发布
    root = build_root(tmp_path, fail_ids=("C2",), n_warn=3)

    # 默认（非 strict）：照常发布，但状态 DEGRADED 且 caveat 全量落盘
    lax = pubs(root)
    assert lax["status"] == P.ST_DEGRADED
    assert lax["published"] is True
    man = json.loads((root / "output/latest" / P.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert "V7_RUN_AUDIT_FAIL_ALLOWLISTED" in {c["code"] for c in man["caveats"]}
    assert man["run_audit_summary"]["n_fail"] == 1
    assert man["publisher"]["strict_mode"] is False
    audit = json.loads((root / f"output/audit/{P.AUDIT_PREFIX}{D}.json").read_text(encoding="utf-8"))
    assert audit["last_status"] == P.ST_DEGRADED

    # strict：零容忍 + 忽略白名单 → FAILED，且不覆盖上一版（DEGRADED 那份）
    before = (root / "output/latest" / P.MANIFEST_NAME).read_bytes()
    strict = pubs(root, strict=True, now=datetime(2026, 9, 22, 21, 30, 0))
    assert strict["status"] == P.ST_FAILED
    assert strict["published"] is False
    assert "V8_RUN_AUDIT_FAIL_STRICT" in {h["code"] for h in strict["manifest"]["hard_failures"]}
    assert (root / "output/latest" / P.MANIFEST_NAME).read_bytes() == before


# ── 附加 D：非交易日 ────────────────────────────────────────────────────────

def test_non_trading_day_rejected(tmp_path):
    root = build_root(tmp_path, cal_open=0)
    res = pubs(root)
    assert res["status"] == P.ST_FAILED
    assert "V1_NOT_TRADING_DAY" in {h["code"] for h in res["manifest"]["hard_failures"]}


# ── 附加 E：发布不改动任何输入业务文件 ──────────────────────────────────────

def test_inputs_not_modified(tmp_path):
    root = build_root(tmp_path)
    before = _hash_tree(root, INPUT_RELS)
    pubs(root)
    after = _hash_tree(root, INPUT_RELS)
    assert before == after, "发布器不得改写任何输入产物"
    assert len(before) == len(INPUT_RELS)

    # 历史日期快照目录不得被删改
    assert (root / f"data/ranking_snapshots/RANKSNAP-{D}.parquet").is_file()
    assert (root / f"data/pool_snapshots/POOLSNAP-{D}.parquet").is_file()


# ── 附加 F：CLI 角色覆盖（任何日度评分链都能接） ────────────────────────────

def test_role_override_and_none_publish_mode(tmp_path):
    root = build_root(tmp_path)
    alt = _write(root / "custom/cand.md",
                 f"# 候选清单 · {D[:4]}-{D[4:6]}-{D[6:]}\n\n| # | 代码 |\n|--:|------|\n| 1 | 600001.SH |\n")
    res = pubs(root, overrides={P.ROLE_CANDIDATE: str(alt)}, publish_mode="none")
    assert res["status"] == P.ST_SUCCESS
    man = json.loads((root / "output/latest" / P.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert man["roles"][P.ROLE_CANDIDATE]["resolved_via"] == "CLI_OVERRIDE"
    assert man["latest_pointers"] == {}
    assert not list((root / "output/latest").glob("latest_*.md"))


def test_node_modules_free_import():
    """模块必须是纯脚本可导入（不依赖第三方包导入期副作用）。"""
    assert P.PUBLISHER_VERSION.startswith("PUBLISH_SCORE_SNAPSHOT/")
    assert set(P.ROLES) == {"candidate_report", "ranking_snapshot", "score_snapshot", "run_audit"}
    assert P.MANIFEST_NAME == "latest_score_manifest.json"
    # 白名单策略必须来自配置文件，不得硬编码在脚本里
    assert P.POLICY_REL_PATH == "data/latest_snapshot_policy.json"
    assert P.POLICY_ENV_VAR == "LATEST_SNAPSHOT_POLICY"
    assert not hasattr(P, "SAFE_DEGRADE_ALLOWLIST"), \
        "白名单不得硬编码为模块常量；必须从配置文件加载"


# ══ V8 降级白名单（任务书第二轮） ═══════════════════════════════════════════
#
# 裁决规则：FAIL id 全部 ∈ safe_degrade_allowlist → DEGRADED 放行；
#           存在任一非白名单 FAIL → FAILED 拒发并保留上一次成功快照；
#           --strict / STRICT=1 → 忽略白名单；策略不可读 → fail-closed。

def _sanity_path(root: Path, d: str = D) -> Path:
    return root / f"output/sanity_check/sanity_{d}.json"


def _republish_with_fails(root: Path, fail_ids: tuple, *, n_warn: int = 0) -> None:
    """就地改写 sanity 的 FAIL 集合（items 与 n_fail 保持自洽）。"""
    doc = json.loads(_sanity_path(root).read_text(encoding="utf-8"))
    fs = {str(x).upper() for x in fail_ids}
    items = []
    for it in doc["items"]:
        it = dict(it)
        it["status"] = "FAIL" if it["id"] in fs else "PASS"
        if it["id"] in fs:
            it["detail"] = f"{it['id']} 明细：改写后 FAIL"
        items.append(it)
    doc["items"] = items
    doc["n_fail"] = sum(1 for i in items if i["status"] == "FAIL")
    doc["n_warn"] = n_warn
    _write(_sanity_path(root), json.dumps(doc, ensure_ascii=False, indent=2))


# ── 8. 非白名单 FAIL → FAILED，保留上一次成功快照 ──────────────────────────

def test_non_allowlisted_fail_rejects_and_keeps_previous(tmp_path):
    root = build_root(tmp_path, fail_ids=("C2",))          # 先成功降级发布一次
    ok = pubs(root, now=datetime(2026, 9, 22, 20, 45, 0))
    assert ok["status"] == P.ST_DEGRADED
    latest_before = (root / "output/latest" / P.MANIFEST_NAME).read_bytes()
    ptr_before = {fn: (root / "output/latest" / fn).read_bytes()
                  for fn in P.LATEST_FILENAMES.values()}

    # 换成核心链检查 C1 FAIL
    _republish_with_fails(root, ("C1",))
    res = pubs(root, now=datetime(2026, 9, 22, 21, 20, 0))

    assert res["status"] == P.ST_FAILED
    assert res["published"] is False
    codes = {h["code"] for h in res["manifest"]["hard_failures"]}
    assert "V8_RUN_AUDIT_FAIL_NOT_ALLOWLISTED" in codes
    afd = res["manifest"]["run_audit_fail_detail"]
    assert afd["fail_ids"] == ["C1"]
    assert afd["non_allowlisted_ids"] == ["C1"]
    assert afd["allowlisted_ids"] == []
    assert afd["adjudication"] == "NOT_ALLOWLISTED_REJECT"
    # 上一个成功快照与全部附属指针字节级不变
    assert (root / "output/latest" / P.MANIFEST_NAME).read_bytes() == latest_before
    for fn, blob in ptr_before.items():
        assert (root / "output/latest" / fn).read_bytes() == blob, fn
    # 审计留痕并记录白名单版本
    audit = json.loads((root / f"output/audit/{P.AUDIT_PREFIX}{D}.json").read_text(encoding="utf-8"))
    assert audit["last_status"] == P.ST_FAILED
    assert audit["entries"][-1]["latest_pointer_unchanged"] is True
    assert audit["entries"][-1]["degrade_policy"]["allowlist_version"]


# ── 9. 白名单项与核心项同时 FAIL → 仍然拒发 ────────────────────────────────

def test_mixed_fail_with_one_non_allowlisted_rejects(tmp_path):
    root = build_root(tmp_path, fail_ids=("C2", "C9"), n_warn=3)
    res = pubs(root)
    assert res["status"] == P.ST_FAILED
    assert res["published"] is False
    afd = res["manifest"]["run_audit_fail_detail"]
    assert set(afd["fail_ids"]) == {"C2", "C9"}
    assert afd["allowlisted_ids"] == ["C2"]
    assert afd["non_allowlisted_ids"] == ["C9"]
    assert not (root / "output/latest" / P.MANIFEST_NAME).exists()


# ── 10. 策略不可读 → fail-closed ────────────────────────────────────────────

def test_policy_unreadable_is_hard_fail(tmp_path):
    # (a) 文件缺失
    root = build_root(tmp_path, fail_ids=("C2",), write_policy=False)
    res = pubs(root)
    assert res["status"] == P.ST_FAILED
    assert "V8_POLICY_UNREADABLE" in {h["code"] for h in res["manifest"]["hard_failures"]}
    assert not (root / "output/latest" / P.MANIFEST_NAME).exists()

    # (b) JSON 非法
    root = build_root(tmp_path / "b", fail_ids=("C2",))
    _write(root / P.POLICY_REL_PATH, "{ this is not json ")
    res = pubs(root)
    assert res["status"] == P.ST_FAILED
    assert "V8_POLICY_UNREADABLE" in {h["code"] for h in res["manifest"]["hard_failures"]}

    # (c) 缺 safe_degrade_allowlist 键
    root = build_root(tmp_path / "c", fail_ids=("C2",))
    _write(root / P.POLICY_REL_PATH, json.dumps({"policy_version": "v1"}))
    res = pubs(root)
    assert res["status"] == P.ST_FAILED
    assert "V8_POLICY_UNREADABLE" in {h["code"] for h in res["manifest"]["hard_failures"]}

    # (d) allowlist 类型错误（字符串而非列表）
    root = build_root(tmp_path / "d", fail_ids=("C2",))
    _write(root / P.POLICY_REL_PATH, json.dumps(
        {"policy_version": "v1", "safe_degrade_allowlist": "C2"}))
    res = pubs(root)
    assert res["status"] == P.ST_FAILED
    assert "V8_POLICY_UNREADABLE" in {h["code"] for h in res["manifest"]["hard_failures"]}

    # (e) 策略不可读是 fail-closed：**即使没有任何 FAIL** 也拒绝发布
    root = build_root(tmp_path / "e", fail_ids=(), write_policy=False)
    res = pubs(root)
    assert res["status"] == P.ST_FAILED
    assert "V8_POLICY_UNREADABLE" in {h["code"] for h in res["manifest"]["hard_failures"]}


# ── 11. 空白名单 [] 是合法策略（≠ 缺失文件） ────────────────────────────────

def test_empty_allowlist_is_valid_policy_not_missing(tmp_path):
    # 无 FAIL + [] → 正常 SUCCESS，且 manifest 有白名单版本
    root = build_root(tmp_path, fail_ids=(), allowlist=())
    res = pubs(root)
    assert res["status"] == P.ST_SUCCESS
    assert "V8_POLICY_UNREADABLE" not in {h["code"] for h in res["manifest"]["hard_failures"]}
    assert res["manifest"]["degrade_policy"]["safe_degrade_allowlist"] == []
    assert res["manifest"]["degrade_policy"]["allowlist_version"]

    # 有 FAIL（C2）+ [] → 拒发，原因必须是「非白名单」而不是「策略不可读」
    root2 = build_root(tmp_path / "b", fail_ids=("C2",), allowlist=())
    res2 = pubs(root2)
    assert res2["status"] == P.ST_FAILED
    codes = {h["code"] for h in res2["manifest"]["hard_failures"]}
    assert "V8_RUN_AUDIT_FAIL_NOT_ALLOWLISTED" in codes
    assert "V8_POLICY_UNREADABLE" not in codes


# ── 12. 改白名单 → 裁决随之改变（证明来自配置，非硬编码） ──────────────────

def test_allowlist_edit_changes_verdict(tmp_path):
    # 不白名单 C2：当日 C2 FAIL → 拒发
    root_a = build_root(tmp_path / "a", fail_ids=("C2",), allowlist=())
    assert pubs(root_a)["status"] == P.ST_FAILED

    # 把 C2 放进白名单 → 同一份 sanity 改为放行
    root_b = build_root(tmp_path / "b", fail_ids=("C2",), allowlist=("C2",))
    assert pubs(root_b)["status"] == P.ST_DEGRADED

    # 反向：把 C9 也放进白名单 → C2+C9 组合放行
    root_c = build_root(tmp_path / "c", fail_ids=("C2", "C9"), allowlist=("C2", "C9"))
    res = pubs(root_c)
    assert res["status"] == P.ST_DEGRADED
    assert res["manifest"]["run_audit_fail_detail"]["non_allowlisted_ids"] == []


# ── 13/14. manifest 回显白名单版本；内容一变版本就变 ────────────────────────

def test_manifest_echoes_allowlist_version(tmp_path):
    root = build_root(tmp_path, fail_ids=("C2",), allowlist=("C2",))
    pubs(root)
    man = json.loads((root / "output/latest" / P.MANIFEST_NAME).read_text(encoding="utf-8"))
    dp = man["degrade_policy"]

    assert dp["file"] == P.POLICY_REL_PATH
    assert dp["loaded"] is True
    assert dp["policy_version"] == "LATEST_SNAPSHOT_POLICY/v1"
    assert dp["safe_degrade_allowlist"] == ["C2"]
    assert dp["strict_bypasses_allowlist"] is False
    assert dp["effective"] is True
    # allowlist_version = 策略版本 @ 配置文件 sha256 前 12
    sha = hashlib.sha256((root / P.POLICY_REL_PATH).read_bytes()).hexdigest()
    assert dp["file_sha256"] == sha
    assert dp["allowlist_version"] == f"LATEST_SNAPSHOT_POLICY/v1@{sha[:12]}"
    # 核心链检查清单来自配置（用于拒发时的措辞），C2 不在其中、C9 在其中
    assert "C2" not in dp["core_check_ids"]
    assert "C9" in dp["core_check_ids"]


def test_allowlist_version_changes_when_policy_content_changes(tmp_path):
    root_a = build_root(tmp_path / "a", fail_ids=(), allowlist=("C2",))
    pubs(root_a)
    va = json.loads((root_a / "output/latest" / P.MANIFEST_NAME).read_text(
        encoding="utf-8"))["degrade_policy"]["allowlist_version"]

    root_b = build_root(tmp_path / "b", fail_ids=(), allowlist=("C2", "C9"))
    pubs(root_b)
    vb = json.loads((root_b / "output/latest" / P.MANIFEST_NAME).read_text(
        encoding="utf-8"))["degrade_policy"]["allowlist_version"]

    assert va != vb, "策略内容变化必须反映到 allowlist_version（否则审计无法追溯口径）"
    assert va.startswith("LATEST_SNAPSHOT_POLICY/v1@") and vb.startswith("LATEST_SNAPSHOT_POLICY/v1@")


# ── 15/16. FAIL 无法枚举 / 计数不一致 → 拒发（fail-closed） ─────────────────

def test_audit_items_missing_rejects(tmp_path):
    root = build_root(tmp_path, fail_ids=("C2",), audit_items=False)
    res = pubs(root)
    assert res["status"] == P.ST_FAILED
    assert "V8_AUDIT_FAIL_IDS_UNVERIFIABLE" in {h["code"] for h in res["manifest"]["hard_failures"]}
    assert not (root / "output/latest" / P.MANIFEST_NAME).exists()


def test_audit_nfail_count_mismatch_rejects(tmp_path):
    # items 里没有任何 FAIL，但 n_fail 声称 1 → 枚举与计数矛盾
    root = build_root(tmp_path, fail_ids=(), n_fail_override=1)
    res = pubs(root)
    assert res["status"] == P.ST_FAILED
    assert "V8_AUDIT_FAIL_COUNT_MISMATCH" in {h["code"] for h in res["manifest"]["hard_failures"]}


# ── 17. --policy / 环境变量覆盖策略路径 ─────────────────────────────────────

def test_policy_path_override_cli_and_env(tmp_path, monkeypatch):
    root = build_root(tmp_path, fail_ids=("C2",), allowlist=())   # 项目内策略：不放行 C2
    alt = _write(root / "alt/policy.json", json.dumps(
        {"policy_version": "LATEST_SNAPSHOT_POLICY/alt",
         "safe_degrade_allowlist": ["C2"]}, ensure_ascii=False))

    # 项目内策略 → 拒发
    assert pubs(root, now=datetime(2026, 9, 22, 20, 45, 0))["status"] == P.ST_FAILED

    # --policy 指向备用策略 → 放行
    res = pubs(root, now=datetime(2026, 9, 22, 20, 50, 0), policy_path=str(alt))
    assert res["status"] == P.ST_DEGRADED
    assert res["manifest"]["degrade_policy"]["policy_version"] == "LATEST_SNAPSHOT_POLICY/alt"
    assert res["manifest"]["degrade_policy"]["safe_degrade_allowlist"] == ["C2"]

    # 环境变量同样生效；显式参数优先于环境变量
    monkeypatch.setenv(P.POLICY_ENV_VAR, str(alt))
    assert P.load_policy(root)["policy_version"] == "LATEST_SNAPSHOT_POLICY/alt"
    explicit = P.load_policy(root, str(root / P.POLICY_REL_PATH))
    assert explicit["loaded"] is True
    assert explicit["allowlist"] == ()
    assert explicit["policy_version"] == "LATEST_SNAPSHOT_POLICY/v1"


def test_load_policy_reports_errors_without_raising(tmp_path):
    """load_policy 永不抛异常（失败信息进 errors，由调用方转硬失败）。"""
    root = build_root(tmp_path, fail_ids=(), write_policy=False)
    pol = P.load_policy(root)
    assert pol["loaded"] is False
    assert pol["errors"] and "不存在" in pol["errors"][0]
    assert pol["allowlist"] == ()
    assert pol["allowlist_version"] is None
