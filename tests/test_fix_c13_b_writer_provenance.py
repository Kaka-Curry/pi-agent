# -*- coding: utf-8 -*-
"""FIX-C13-B 写入者自证（Writer Provenance）验收测试。

范围与纪律
----------
· 只验证「附加的 provenance 字段」与「C13 的 provenance 优先判定分支」，
  不验证任何业务数字、不进入任何打分入参；
· **不运行**刷新器、日链、`daily_sanity_check.py`（本文件只 import 其函数）；
· 所有写出都落在 pytest 的 `tmp_path`，绝不触碰仓库 `output/`、`data/`；
· 对应提案 §F：T-1（刷新器写入）/ T-2（日链写入）/ T-3（未知写入）/ T-4（老 JSON 回归）。

调用方式（授权命令）：
    /Users/kaka/miniconda3/bin/python -m pytest tests/test_fix_c13_b_writer_provenance.py -q
"""
from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
import types
from datetime import datetime
from pathlib import Path

import pytest

pd = pytest.importorskip("pandas")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

REFRESH_SH = REPO_ROOT / "refresh_audit_lenses.sh"
ML_LENS_PY = REPO_ROOT / "feedback" / "ml_rank_lens.py"

# §D-1 已批准名单（与 daily_sanity_check.KNOWN_WRITERS 逐字比对）
KNOWN_WRITERS_APPROVED = {
    "ml_rank_lens.json": {"feedback/ml_rank_lens.py"},
    "triad_board.json": {"triad_dispatch.py"},
    "a_stock_ml_lens.json": {"refresh_audit_lenses.sh"},
    "kronos_lens.json": {"refresh_audit_lenses.sh"},
}

ISO_TZ_RE = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}"
ISO_LOCAL_RE = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}"
WRITER_FIELDS = {"written_by", "written_at", "writer_run_id", "source_asof"}


@pytest.fixture(autouse=True)
def _clean_writer_env(monkeypatch):
    """默认清空共享运行标识，避免测试受外部环境变量影响（需要的用例自己 setenv）。"""
    monkeypatch.delenv("LENS_WRITER_RUN_ID", raising=False)


# ── 载入被测模块 ───────────────────────────────────────────────────────────
def _load_ml_rank_lens():
    """import feedback.ml_rank_lens；缺 feedback/ml_rank_model.py 时注入最小 stub。

    只替换**依赖模块**（沙箱内不在允许修改清单里），被测的 `_provenance` /
    `_attach_provenance` / 三个写入点全部是真代码。
    """
    try:
        return importlib.import_module("feedback.ml_rank_lens")
    except ImportError:
        stub = types.ModuleType("feedback.ml_rank_model")
        stub.MODEL_PATH = Path("/nonexistent/ml_rank_model.joblib")
        stub.SCORE_ML_COL = "score_ml"
        stub.SCORE_V3_ML_COL = "score_v3_ml"
        stub.V3_ML_W_ML = 0.25
        stub.V3_ML_W_V3 = 0.75
        for fn in ("attach_score_ml", "feature_importance", "load_bundle",
                   "load_factor_panel", "mainline_emit", "score_day_frame"):
            setattr(stub, fn, lambda *a, **k: None)
        sys.modules["feedback.ml_rank_model"] = stub
        sys.modules.pop("feedback.ml_rank_lens", None)
        return importlib.import_module("feedback.ml_rank_lens")


@pytest.fixture()
def ml_lens():
    return _load_ml_rank_lens()


@pytest.fixture()
def dsc():
    return importlib.import_module("daily_sanity_check")


def _mtime_iso(p: Path) -> str:
    return datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%dT%H:%M:%S")


def _patch_ml_lens_paths(monkeypatch, ml_lens, out_dir: Path) -> dict[str, Path]:
    paths = {
        "OUTPUT": out_dir,
        "OUT_JSON": out_dir / "ml_rank_lens.json",
        "OUT_MD": out_dir / "ml_rank_lens.md",
        "TOP10_CSV": out_dir / "signal_demo_top10.csv",
    }
    for key, val in paths.items():
        monkeypatch.setattr(ml_lens, key, val, raising=True)
    return paths


# ══════════════════════════════════════════════════════════════════════════
# M-1 feedback/ml_rank_lens.py —— provenance 形态与 writers 历史
# ══════════════════════════════════════════════════════════════════════════
def test_provenance_is_nested_tz_aware_and_minimal(ml_lens):
    """嵌套单键 + 带时区 written_at + 数据时点与写入时点分离。"""
    prov = ml_lens._provenance(source_asof="20260922")

    assert set(prov) == WRITER_FIELDS | {"signal_date", "writers"}
    assert prov["written_by"] == "feedback/ml_rank_lens.py"
    assert prov["source_asof"] == "20260922"
    assert prov["signal_date"] == "20260922"
    assert re.fullmatch(ISO_TZ_RE, prov["written_at"]), prov["written_at"]
    # 挂载形态为嵌套：顶层只多一个 provenance 键（由写入点保证，见写入点用例）
    assert isinstance(prov["writers"], list) and len(prov["writers"]) == 1
    assert set(prov["writers"][0]) == WRITER_FIELDS


def test_provenance_run_id_comes_from_shared_env(ml_lens, monkeypatch):
    """刷新器导出的 LENS_WRITER_RUN_ID 被写入者复用（同一次运行可聚合）。"""
    monkeypatch.setenv("LENS_WRITER_RUN_ID", "audit_lens_20260920_111534")
    prov = ml_lens._provenance(source_asof="20260922")

    assert prov["writer_run_id"] == "audit_lens_20260920_111534"
    assert prov["writers"][-1]["writer_run_id"] == "audit_lens_20260920_111534"


def test_provenance_run_id_fallback_without_env(ml_lens):
    """未导出标识时用脚本名 + 时间戳兜底（不得因此失败）。"""
    prov = ml_lens._provenance(source_asof="20260922")
    assert prov["writer_run_id"].startswith("ml_rank_lens_")


def test_writers_history_appends_dedupes_and_caps_at_10(ml_lens, monkeypatch):
    monkeypatch.setenv("LENS_WRITER_RUN_ID", "audit_lens_new")
    prior = [
        {"written_by": "feedback/ml_rank_lens.py", "written_at": "2026-09-20T09:00:00+08:00",
         "writer_run_id": f"run_{i}", "source_asof": "20260919"}
        for i in range(10)
    ]

    prov = ml_lens._provenance(source_asof="20260922", prior=prior)

    assert len(prov["writers"]) == 10                      # 上限 10 条
    assert prov["writers"][-1]["writer_run_id"] == "audit_lens_new"
    assert prov["writers"][0]["writer_run_id"] == "run_1"  # 最旧一条被截掉

    again = ml_lens._provenance(source_asof="20260922", prior=prov["writers"])
    assert len(again["writers"]) == 10
    assert [w["writer_run_id"] for w in again["writers"]].count("audit_lens_new") == 1


def test_ml_rank_lens_write_injects_provenance_and_keeps_prior_history(
    ml_lens, monkeypatch, tmp_path
):
    """真实走 run() 的早退写入点（无因子面板）——产物落到 tmp，不进业务目录。"""
    out_dir = tmp_path / "output"
    out_dir.mkdir()
    paths = _patch_ml_lens_paths(monkeypatch, ml_lens, out_dir)
    paths["OUT_JSON"].write_text(
        json.dumps({"provenance": {"writers": [
            {"written_by": "feedback/ml_rank_lens.py",
             "written_at": "2026-09-20T09:00:00+08:00",
             "writer_run_id": "audit_lens_20260920_111534",
             "source_asof": "20260919"}]}}, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(ml_lens, "load_factor_panel", lambda: pd.DataFrame(), raising=True)

    payload = ml_lens.run()

    assert payload["model_status"] == "no_factor_panel"
    on_disk = json.loads(paths["OUT_JSON"].read_text(encoding="utf-8"))
    assert on_disk["model_status"] == "no_factor_panel"        # 原字段不变
    assert on_disk["generated_at"] == payload["generated_at"]
    prov = on_disk["provenance"]
    assert prov["written_by"] == "feedback/ml_rank_lens.py"
    assert re.fullmatch(ISO_TZ_RE, prov["written_at"])
    runs = [w["writer_run_id"] for w in prov["writers"]]
    assert runs[0] == "audit_lens_20260920_111534"             # 历史被延续
    assert len(runs) == 2 and runs[1].startswith("ml_rank_lens_")


def test_ml_rank_lens_missing_model_branch_carries_data_asof(
    ml_lens, monkeypatch, tmp_path
):
    """第二个写入点（缺模型早退）：source_asof == 既有 signal_date（数据时点）。"""
    out_dir = tmp_path / "output"
    out_dir.mkdir()
    paths = _patch_ml_lens_paths(monkeypatch, ml_lens, out_dir)
    prices = pd.DataFrame({"trade_date": ["2026-09-22"], "ts_code": ["000001.SZ"]})
    monkeypatch.setattr(ml_lens, "load_factor_panel", lambda: prices, raising=True)
    monkeypatch.setattr(ml_lens, "load_bundle", lambda: None, raising=True)
    monkeypatch.setenv("LENS_WRITER_RUN_ID", "daily_decision_20260923_090000")

    payload = ml_lens.run()

    assert payload["model_status"] == "missing_model"
    assert payload["signal_date"] == "2026-09-22"
    prov = json.loads(paths["OUT_JSON"].read_text(encoding="utf-8"))["provenance"]
    assert prov["source_asof"] == "2026-09-22"
    assert prov["signal_date"] == "2026-09-22"
    assert prov["writer_run_id"] == "daily_decision_20260923_090000"


def test_every_ml_rank_write_point_attaches_provenance():
    """结构断言：每个 OUT_JSON 写入点之前都必须先注入 provenance（不漏写）。

    ⚠️ 提案 §A-1 记「2 个写入点」，实测原文件 `grep -c OUT_JSON.write_text` = **3**
    （早退分支×2 + 主线×1）。本测试按实测值断言，新增写入点必须一并带上 provenance。
    """
    lines = ML_LENS_PY.read_text(encoding="utf-8").splitlines()
    hits = [i for i, ln in enumerate(lines) if "OUT_JSON.write_text" in ln]

    assert len(hits) == 3
    for i in hits:
        assert "_attach_provenance(payload)" in "\n".join(lines[max(0, i - 3):i]), i


# ══════════════════════════════════════════════════════════════════════════
# M-2 triad_dispatch.py —— 保留 asof，新增 provenance
# ══════════════════════════════════════════════════════════════════════════
def _patch_triad(monkeypatch, tmp_path):
    td = importlib.import_module("triad_dispatch")
    out_dir = tmp_path / "output"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "signal_demo_all.csv").write_text(
        "trade_date,ts_code\n2026-09-22,000001.SZ\n", encoding="utf-8"
    )
    monkeypatch.setattr(td, "OUTPUT", out_dir, raising=True)
    monkeypatch.setattr(td, "BOARD_JSON", out_dir / "triad_board.json", raising=True)
    monkeypatch.setattr(td, "BOARD_MD", out_dir / "triad_board.md", raising=True)
    return td, out_dir


def test_triad_board_keeps_asof_and_adds_provenance(monkeypatch, tmp_path):
    td, out_dir = _patch_triad(monkeypatch, tmp_path)
    monkeypatch.setenv("LENS_WRITER_RUN_ID", "daily_decision_20260923_090000")

    board = td.write_board()

    # 原字段保留不动（D-4 a）：asof 仍是「写入时刻」，格式不变
    assert re.fullmatch(ISO_TZ_RE, board["asof"]), board["asof"]
    assert board["signal_date"] == "2026-09-22"
    prov = board["provenance"]
    assert prov["written_by"] == "triad_dispatch.py"
    assert prov["source_asof"] == "2026-09-22"
    assert prov["signal_date"] == "2026-09-22"
    assert prov["writer_run_id"] == "daily_decision_20260923_090000"
    assert re.fullmatch(ISO_TZ_RE, prov["written_at"])
    # 写入时刻与数据时点分离：两者不得相等/混用
    assert prov["written_at"][:10] != prov["source_asof"][:4] + "-" + prov["source_asof"][4:6]
    on_disk = json.loads((out_dir / "triad_board.json").read_text(encoding="utf-8"))
    assert on_disk["provenance"] == prov
    assert on_disk["asof"] == board["asof"]


def test_triad_board_writers_history_appends_across_runs(monkeypatch, tmp_path):
    td, out_dir = _patch_triad(monkeypatch, tmp_path)

    monkeypatch.setenv("LENS_WRITER_RUN_ID", "daily_decision_A")
    td.write_board()
    monkeypatch.setenv("LENS_WRITER_RUN_ID", "daily_decision_B")
    board2 = td.write_board()

    assert [w["writer_run_id"] for w in board2["provenance"]["writers"]] == [
        "daily_decision_A", "daily_decision_B"]

    board3 = td.write_board()          # 同一次运行重复写不重复登记
    assert [w["writer_run_id"] for w in board3["provenance"]["writers"]] == [
        "daily_decision_A", "daily_decision_B"]


def test_triad_board_legacy_asof_semantics_untouched():
    """结构断言：build_board 只新增 provenance，不删改 asof / signal_date 原字段。"""
    src = (REPO_ROOT / "triad_dispatch.py").read_text(encoding="utf-8")
    assert '"asof": _now().isoformat(timespec="seconds"),' in src
    assert 'board["provenance"] = _provenance(source_asof=signal_date' in src


# ══════════════════════════════════════════════════════════════════════════
# M-3 refresh_audit_lenses.sh —— 带时区 generated_at + 共享 writers 台账
# ══════════════════════════════════════════════════════════════════════════
def test_refresh_script_passes_bash_syntax_check():
    r = subprocess.run(["bash", "-n", str(REFRESH_SH)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_refresh_script_exports_shared_run_id_before_lenses():
    src = REFRESH_SH.read_text(encoding="utf-8")
    assert 'LENS_RUN_TS="$(basename "${LOG_DIR}" | sed \'s/^audit_lens_//\')"' in src
    assert 'export LENS_WRITER_RUN_ID="audit_lens_${LENS_RUN_TS}"' in src
    assert src.index("export LENS_WRITER_RUN_ID") < src.index('for entry in "${LENSES[@]}"')


def _summary_body() -> str:
    """从刷新器里取出汇总 heredoc 的 python 正文（只做语法检查/隔离执行，不跑刷新器）。"""
    src = REFRESH_SH.read_text(encoding="utf-8")
    m = re.search(r"<<'PYEOF'\n(.*?)\nPYEOF", src, re.S)
    assert m, "刷新器汇总 heredoc 未找到"
    body = m.group(1)
    compile(body, "refresh_audit_lenses_summary", "exec")   # 语法检查
    return body


def _exec_summary(body: str, tmp_path: Path) -> dict:
    """在 tmp 隔离执行汇总片段：只写 tmp_path 下的 out，不碰任何业务产物。"""
    tsv = tmp_path / "_summary.tsv"
    tsv.write_text("ml_rank|成功|-|3s\n", encoding="utf-8")
    logdir = tmp_path / "audit_lens_20260923_060000"
    logdir.mkdir(exist_ok=True)
    out = tmp_path / "output" / "audit_lens_last_run.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    argv = ["-", str(tsv), str(logdir), str(out), "/usr/bin/python3", "1", "0", "0", "0"]
    old_argv = sys.argv
    try:
        sys.argv = argv
        exec(compile(body, "refresh_audit_lenses_summary", "exec"),
             {"__name__": "lens_summary"})
    finally:
        sys.argv = old_argv
    return json.loads(out.read_text(encoding="utf-8"))


def test_summary_generated_at_tz_aware_and_window_compatible(monkeypatch, tmp_path):
    body = _summary_body()
    monkeypatch.setenv("LENS_WRITER_RUN_ID", "audit_lens_20260923_060000")

    doc = _exec_summary(body, tmp_path)

    gen = doc["generated_at"]
    assert re.fullmatch(ISO_TZ_RE, gen), gen
    # C-3 兼容性：_refresher_window 取前 19 字符 ⇒ 带时区后窗口判定不变
    assert re.fullmatch(ISO_LOCAL_RE, gen[:19])
    assert isinstance(doc["counts"]["ok"], int) and doc["log_dir"].endswith("audit_lens_20260923_060000")


def test_summary_writers_ledger_registers_refresher_and_files(monkeypatch, tmp_path):
    body = _summary_body()
    monkeypatch.setenv("LENS_WRITER_RUN_ID", "audit_lens_20260923_060000")

    doc = _exec_summary(body, tmp_path)

    assert len(doc["writers"]) == 1
    rec = doc["writers"][0]
    assert rec["written_by"] == "refresh_audit_lenses.sh"
    assert rec["writer_run_id"] == "audit_lens_20260923_060000"
    assert re.fullmatch(ISO_TZ_RE, rec["written_at"])
    assert rec["written_at"] == doc["generated_at"]
    assert rec["files"] == ["a_stock_ml_lens.json", "kronos_lens.json", "ml_rank_lens.json"]
    # 刷新器不写 triad_board ⇒ 台账不得把它算作本轮写入
    assert "triad_board.json" not in rec["files"]


def test_summary_writers_ledger_appends_and_caps_at_50(monkeypatch, tmp_path):
    body = _summary_body()
    out = tmp_path / "output" / "audit_lens_last_run.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"writers": [
        {"written_by": "refresh_audit_lenses.sh", "written_at": "2026-09-01T06:00:00+08:00",
         "writer_run_id": f"audit_lens_old_{i:02d}", "files": []} for i in range(60)]},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("LENS_WRITER_RUN_ID", "audit_lens_new_run")

    doc = _exec_summary(body, tmp_path)
    ids = [w["writer_run_id"] for w in doc["writers"]]
    assert len(ids) == 50                     # 上限 50（60 + 1 → 只留最新 50）
    assert ids[0] == "audit_lens_old_11"
    assert ids[-1] == "audit_lens_new_run"

    doc2 = _exec_summary(body, tmp_path)      # 同一次运行重复落盘不重复登记
    assert [w["writer_run_id"] for w in doc2["writers"]].count("audit_lens_new_run") == 1


def test_summary_keeps_legacy_fields(monkeypatch, tmp_path):
    """汇总产物原有字段一个不少（只加不改）。"""
    body = _summary_body()
    monkeypatch.setenv("LENS_WRITER_RUN_ID", "audit_lens_20260923_060000")
    doc = _exec_summary(body, tmp_path)

    for key in ("generated_at", "python", "counts", "attention", "log_dir", "lenses"):
        assert key in doc, key
    assert [ln["lens"] for ln in doc["lenses"]] == ["ml_rank"]


# ══════════════════════════════════════════════════════════════════════════
# M-4 daily_sanity_check.py —— C13 provenance 优先判定
# ══════════════════════════════════════════════════════════════════════════
WINDOW_LOG_DIR = "/tmp/audit_lens_20260923_060000"
WINDOW_START = "2026-09-23T06:00:00"
WINDOW_END = "2026-09-23T06:05:00"
ASOF = "20260922"
COVERED = [
    ("ml_rank_lens.json", "ML 排名透镜"),
    ("triad_board.json", "三剑客"),
]


def _prepare_c13(monkeypatch, dsc, tmp_path, *, summary_generated_at=WINDOW_END):
    out = tmp_path / "output"
    out.mkdir(exist_ok=True)
    summary = out / "audit_lens_last_run.json"
    summary.write_text(json.dumps(
        {"generated_at": summary_generated_at, "log_dir": WINDOW_LOG_DIR},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(dsc, "ROOT", tmp_path, raising=True)
    monkeypatch.setattr(dsc, "LENS_LAST_RUN", summary, raising=True)
    monkeypatch.setattr(dsc, "LATEST_WINS_SOURCES", list(COVERED), raising=True)
    monkeypatch.setattr(dsc, "data_asof", lambda: ASOF, raising=True)
    return out


def _write_lens(out: Path, name: str, doc: dict, mtime: float | None = None) -> Path:
    p = out / name
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ts = p.stat().st_mtime if mtime is None else mtime
    os.utime(p, (ts, ts))
    return p


def _write_lens_prov(out: Path, name: str, written_by: str, *, signal_date=ASOF,
                     written_at: str | None = None,
                     run_id: str = "daily_decision_20260923_090000",
                     mtime: float | None = None) -> Path:
    """写一个带 provenance 的透镜产物。

    `written_at=None` ⇒ 落盘后用**真实 mtime** 回填（与 `_mtime_iso` 同口径），
    这样除非显式指定，written_at 与 mtime 天然一致、不触发 mismatch 告警。
    """
    p = out / name
    ts = _now_mtime() if mtime is None else mtime
    doc: dict = {}
    if signal_date is not None:
        doc["signal_date"] = signal_date
    doc["provenance"] = _prov(written_by, written_at or "", run_id=run_id)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.utime(p, (ts, ts))
    doc["provenance"]["written_at"] = written_at or _mtime_iso(p)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.utime(p, (ts, ts))
    return p


def _now_mtime() -> float:
    return datetime.now().timestamp()


def _prov(written_by: str, written_at: str, run_id: str = "daily_decision_20260923_090000") -> dict:
    return {"written_by": written_by, "written_at": written_at, "writer_run_id": run_id,
            "source_asof": ASOF, "signal_date": ASOF, "writers": []}


def _run_c13(dsc) -> dict:
    ck = dsc.Check()
    dsc.check_latest_wins_sources(ck)
    return ck.items[-1]


def test_known_writers_matches_approved_roster(dsc):
    assert dsc.KNOWN_WRITERS == KNOWN_WRITERS_APPROVED


def test_refresher_window_survives_tz_aware_generated_at(dsc):
    """C-3：带时区后 `str(...)[:19]` 仍能推出窗口（老格式也照旧）。"""
    assert dsc._refresher_window(
        {"generated_at": WINDOW_END + "+08:00", "log_dir": WINDOW_LOG_DIR}
    ) == (WINDOW_START, WINDOW_END)
    assert dsc._refresher_window(
        {"generated_at": WINDOW_END, "log_dir": WINDOW_LOG_DIR}
    ) == (WINDOW_START, WINDOW_END)


def test_t2_day_chain_write_no_longer_flagged_as_second_writer(monkeypatch, dsc, tmp_path):
    """T-2（本次核心收益）：日链合法写入、mtime 在窗口外 ⇒ 不再误报第二写者。"""
    out = _prepare_c13(monkeypatch, dsc, tmp_path)
    _write_lens_prov(out, "ml_rank_lens.json", "feedback/ml_rank_lens.py")
    _write_lens_prov(out, "triad_board.json", "triad_dispatch.py")

    item = _run_c13(dsc)

    assert item["status"] == dsc.PASS, item
    assert "第二写者" not in item["detail"]
    assert "写入者自证在册" in item["detail"]


def test_t3a_unknown_writer_warns(monkeypatch, dsc, tmp_path):
    out = _prepare_c13(monkeypatch, dsc, tmp_path)
    _write_lens_prov(out, "ml_rank_lens.json", "rogue.sh")

    item = _run_c13(dsc)

    assert item["status"] == dsc.WARN
    assert "UNKNOWN_WRITER" in item["detail"]
    assert "rogue.sh" in item["detail"]


def test_t3b_legacy_json_out_of_window_still_reports_second_writer(monkeypatch, dsc, tmp_path):
    """T-4 兼容：无 provenance 的老 JSON 逐字保持现行判定。"""
    out = _prepare_c13(monkeypatch, dsc, tmp_path)
    _write_lens(out, "ml_rank_lens.json", {"signal_date": "2026-09-22"},
                mtime=datetime(2026, 9, 23, 20, 8, 30).timestamp())

    item = _run_c13(dsc)

    assert item["status"] == dsc.WARN
    assert "20:08:30 不在刷新窗口 06:00~06:05" in item["detail"]
    assert item["detail"].startswith("受检 1 个；")
    assert "⇒ 读取这些文件的下游可能在不同时刻拿到不同结果" in item["detail"]


def test_t4_legacy_json_inside_window_passes_word_for_word(monkeypatch, dsc, tmp_path):
    out = _prepare_c13(monkeypatch, dsc, tmp_path)
    _write_lens(out, "ml_rank_lens.json", {"signal_date": "2026-09-22"},
                mtime=datetime(2026, 9, 23, 6, 2, 0).timestamp())

    item = _run_c13(dsc)

    assert item["status"] == dsc.PASS
    assert item["detail"] == f"1 个透镜 signal_date 齐平数据日 {ASOF}，且 mtime 落在刷新窗口内"


def test_provenance_mtime_mismatch_is_flagged(monkeypatch, dsc, tmp_path):
    out = _prepare_c13(monkeypatch, dsc, tmp_path)
    _write_lens_prov(out, "ml_rank_lens.json", "feedback/ml_rank_lens.py",
                     written_at="2026-09-20T09:00:00+08:00")   # 自报写入时刻与真实 mtime 不符

    item = _run_c13(dsc)

    assert item["status"] == dsc.WARN
    assert "PROVENANCE_MTIME_MISMATCH" in item["detail"]
    assert "UNKNOWN_WRITER" not in item["detail"]


def test_known_writer_missing_signal_date_still_reported(monkeypatch, dsc, tmp_path):
    """在册写入者也不能掩盖「无 signal_date ⇒ 无从判定新鲜度」。"""
    out = _prepare_c13(monkeypatch, dsc, tmp_path)
    _write_lens_prov(out, "ml_rank_lens.json", "feedback/ml_rank_lens.py", signal_date=None)

    item = _run_c13(dsc)

    assert item["status"] == dsc.WARN
    assert "无 signal_date" in item["detail"]
    assert "UNKNOWN_WRITER" not in item["detail"]


def test_c13_zero_coverage_warns_not_passes(monkeypatch, dsc, tmp_path):
    """C1 同族纪律：覆盖 0 个产物必须告警，不许报绿。"""
    _prepare_c13(monkeypatch, dsc, tmp_path)

    item = _run_c13(dsc)

    assert item["status"] == dsc.WARN
    assert "0 个透镜产物存在" in item["detail"]


def test_c13_unknown_writer_severity_is_warn_not_fail(monkeypatch, dsc, tmp_path):
    """D-5(a)：未知写入者维持 WARN，不新增更严档（不改变门控语义）。"""
    out = _prepare_c13(monkeypatch, dsc, tmp_path)
    _write_lens_prov(out, "triad_board.json", "who_knows")

    item = _run_c13(dsc)

    assert item["status"] == dsc.WARN
    assert item["status"] != dsc.FAIL


def test_module_import_has_no_side_effects_on_business_paths(dsc):
    """自检模块只被 import（不执行 main），其产物路径仍在仓库根下（未被本测试改写）。"""
    assert (dsc.ROOT / "output") == REPO_ROOT / "output"
