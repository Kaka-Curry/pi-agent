# -*- coding: utf-8 -*-
"""三方状态看板：小7 / DSH / WorkBuddy。

不是第二套总控。席位以 SYSTEM_ROLE_CONTRACT.md 为准。
Hermes 负责任务编排，不出现在这张板的 roles 里。

用法:
  .venv/bin/python triad_dispatch.py --board-only
  .venv/bin/python triad_dispatch.py --dispatch dsh-ml
  .venv/bin/python triad_dispatch.py --dispatch dsh-audit
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
BOARD_JSON = OUTPUT / "triad_board.json"
BOARD_MD = OUTPUT / "triad_board.md"
CST = timezone(timedelta(hours=8))

PROMOTE_IC = 0.04
PAPER_WINDOW = 10
PAPER_MIN_N = 8
STRETCH_MONTHLY = 0.20
MID_MONTHLY = 0.08


def _now() -> datetime:
    return datetime.now(CST)


def _read_json(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


# ── 写入者自证（FIX-C13-B）─────────────────────────────────────────────────
# 只**附加**字段：不改写出时机、不改写出内容语义、不进任何打分入参。
# ⚠️ `asof` 原字段**保留不动**（历史语义 = 写入时刻）；规范的写入时刻放
#    `provenance.written_at`（带时区），数据时点放 `provenance.source_asof`。
LENS_WRITER = "triad_dispatch.py"   # 自证标识 = 仓库相对路径（稳定，不用 pid/主机名）
WRITER_HISTORY_MAX = 10             # writers[] 追加式历史上限


def _prior_writers():
    """延续上一版看板的 writers 历史；读不动一律当空，绝不阻塞写出。"""
    data = _read_json(BOARD_JSON)
    prev = data.get("provenance") if isinstance(data, dict) else None
    return prev.get("writers") if isinstance(prev, dict) else None


def _provenance(*, source_asof, prior=None) -> dict:
    """写入者自证块（FIX-C13-B：写入者自报身份 + 运行 id + 数据时点）。

    · `written_at` 带时区（CST），是**写入时点**，不得用于新鲜度判定；
    · `source_asof` / `signal_date` 是**数据时点**，与写入时点严格分离；
    · `writers` 为追加式历史，按上限 10 条截断。
    """
    now = _now().isoformat(timespec="seconds")
    run_id = str(
        os.environ.get("LENS_WRITER_RUN_ID")
        or f"daily_decision_{datetime.now(CST).strftime('%Y%m%d_%H%M%S')}"
    )
    asof = str(source_asof or "")
    rec = {
        "written_by": LENS_WRITER,
        "written_at": now,
        "writer_run_id": run_id,
        "source_asof": asof,
    }
    hist = [r for r in (prior or []) if isinstance(r, dict)]
    if not hist or hist[-1].get("writer_run_id") != run_id:
        hist.append(rec)
    return {**rec, "signal_date": asof, "writers": hist[-WRITER_HISTORY_MAX:]}


def _csv_last_date(path: Path, col: str) -> str | None:
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path, usecols=[col])
        if df.empty:
            return None
        return str(df[col].iloc[-1])[:10]
    except Exception:
        return None


def _paper_window(path: Path, days: int = PAPER_WINDOW) -> dict:
    empty = {
        "n_5d": 0,
        "pick5d_baseline": None,
        "hit5d_baseline": None,
        "pick5d_ml": None,
        "pick5d_v3ml": None,
        "best_arm": None,
        "best_pick5d": None,
        "baseline_is_best": None,
    }
    if not path.exists():
        return empty
    df = pd.read_csv(path)
    if df.empty or "reco_date" not in df.columns:
        return empty
    df["reco_date"] = pd.to_datetime(df["reco_date"], errors="coerce")
    df = df.dropna(subset=["reco_date"]).sort_values("reco_date")
    tail = df.tail(days)

    def _mean(col: str):
        if col not in tail.columns:
            return None
        s = pd.to_numeric(tail[col], errors="coerce").dropna()
        if s.empty:
            return None
        return float(s.mean()), int(len(s))

    base = _mean("pick_avg_5d_baseline")
    hit = _mean("pick_hit_5d_baseline")
    # ML 臂历史数字含前视偏差，看板不展示、不参与最佳臂
    ml = None
    v3ml = None

    _ML_HIDE = {
        "experiment_ml_rank",
        "experiment_ml_rank_gated",
        "experiment_v3_ml",
    }
    arm_means: dict[str, float] = {}
    for col in tail.columns:
        if col.startswith("pick_avg_5d_"):
            arm_name = col.replace("pick_avg_5d_", "")
            if arm_name in _ML_HIDE:
                continue
            s = pd.to_numeric(tail[col], errors="coerce").dropna()
            if len(s) >= 1:
                arm_means[arm_name] = float(s.mean())
    best_arm = max(arm_means, key=arm_means.get) if arm_means else None
    best_val = arm_means.get(best_arm) if best_arm else None
    base_val = base[0] if base else None

    return {
        "n_5d": base[1] if base else 0,
        "pick5d_baseline": base_val,
        "hit5d_baseline": hit[0] if hit else None,
        "pick5d_ml": ml[0] if ml else None,
        "pick5d_v3ml": v3ml[0] if v3ml else None,
        "best_arm": best_arm,
        "best_pick5d": best_val,
        "baseline_is_best": (
            best_arm in {"baseline", "baseline_tech"} if best_arm else None
        ),
    }


def _latest_retrain(path: Path) -> dict:
    data = _read_json(path)
    if not data:
        return {}
    rows = data if isinstance(data, list) else [data]
    if not rows:
        return {}
    last = rows[-1]
    return {
        "retrain_time": last.get("retrain_time"),
        "train_end": last.get("train_end"),
        "walk_forward_ic": last.get("walk_forward_ic"),
        "n_rows": last.get("n_rows"),
        "n_features": last.get("n_features"),
    }


def _ml_overlap(path: Path) -> int | None:
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    return text.count("| Y |")


def build_board() -> dict:
    signal_date = _csv_last_date(OUTPUT / "signal_demo_all.csv", "trade_date")
    paper = _paper_window(OUTPUT / "paper_ab_daily.csv")
    retrain = _latest_retrain(OUTPUT / "ml_retrain_log.json")
    summary = _read_json(OUTPUT / "ml_rank_train_summary.json") or {}
    fm = summary.get("final_model") or {}
    metrics = fm.get("metrics") or {}
    ml_rank = {
        "train_end": fm.get("train_end"),
        "walk_forward_ic": metrics.get("oos_ic_mean"),
        "n_rows": fm.get("n_train_rows"),
    }
    full_ic = _read_json(OUTPUT / "ml_ic_fullmarket.json") or {}
    l1 = _read_json(OUTPUT / "l1_market_timing.json") or {}
    ic = ml_rank.get("walk_forward_ic")
    if ic is None:
        ic = retrain.get("walk_forward_ic")
    n5 = paper.get("n_5d") or 0
    base_pick = paper.get("pick5d_baseline")
    hit = paper.get("hit5d_baseline")

    promote_ml = bool(
        ic is not None
        and ic >= PROMOTE_IC
        and n5 >= PAPER_MIN_N
        and paper.get("pick5d_ml") is not None
        and base_pick is not None
        and paper["pick5d_ml"] > base_pick
    )
    switch_arm = bool(
        n5 >= PAPER_MIN_N
        and paper.get("baseline_is_best") is False
        and paper.get("best_arm") not in {None, "baseline", "baseline_tech"}
    )

    board = {
        "asof": _now().isoformat(timespec="seconds"),
        "signal_date": signal_date,
        "l1": {
            "trade_date": l1.get("trade_date"),
            "state": l1.get("state"),
            "position_factor": l1.get("position_factor"),
            "sse_close": l1.get("sse_close"),
        },
        "ml": {
            "retrain_time": retrain.get("retrain_time"),
            "train_end": ml_rank.get("train_end") or retrain.get("train_end"),
            # 2026-10-01 修复：原 board 把「生产重训 retrain_time」与「透镜模型 train_end」
            # 拼在同一行（两个不同模型字段混用）。以下两个显式键分别承载各自口径，
            # 上方 train_end 保留以兼容历史消费者。
            "retrain_train_end": retrain.get("train_end"),
            "lens_train_end": ml_rank.get("train_end"),
            "lens_oos_ic": ml_rank.get("walk_forward_ic"),
            "walk_forward_ic": ic,
            "shap_walk_forward_ic": retrain.get("walk_forward_ic"),
            "fullmarket_ic": full_ic.get("walk_forward_ic"),
            "n_rows": ml_rank.get("n_rows") or retrain.get("n_rows"),
            "overlap_in_top10": _ml_overlap(OUTPUT / "ml_rank_lens.md"),
        },
        "paper": paper,
        "targets": {
            "stretch_live_monthly": STRETCH_MONTHLY,
            "mid_live_monthly": MID_MONTHLY,
            "promote_ic": PROMOTE_IC,
            "paper_window_days": PAPER_WINDOW,
            "paper_min_n": PAPER_MIN_N,
        },
        "gates": {
            "promote_ml": promote_ml,
            "switch_arm": switch_arm,
            "write_hermes": False,
        },
        "roles": {
            "xiao7": "research_advisor",
            "dsh": "experiment_audit",
            "workbuddy": "data_file_flow",
            "framework": "SYSTEM_ROLE_CONTRACT.md",
        },
        "this_week": [
            "维持生产 baseline，不写 Hermes 提案",
            "ML 继续透镜；WF IC 未到 0.04 晋升线",
            "周一收盘后刷新 L1 数据源并确认 paper_ab 三件套仍在 output/ 根目录",
        ],
    }
    if hit is not None and base_pick is not None and n5 >= PAPER_MIN_N:
        if base_pick >= 0.08 and hit >= 0.70:
            board["this_week"][0] = "纸面层达标：继续累积 20 日窗口，仍不切 arm"
    # FIX-C13-B：附加写入者自证（`asof` 原字段保留不动，供存量消费者继续读）
    board["provenance"] = _provenance(source_asof=signal_date, prior=_prior_writers())
    return board


def render_md(board: dict) -> str:
    l1 = board.get("l1") or {}
    ml = board.get("ml") or {}
    paper = board.get("paper") or {}
    gates = board.get("gates") or {}

    def _pct(v):
        if v is None:
            return "数据未覆盖"
        return f"{v:.2%}"

    lines = [
        "# 三方调度看板",
        "",
        f"> 生成：{board.get('asof')} ｜ 信号日：{board.get('signal_date') or '数据未覆盖'}",
        "",
        "## 闸门",
        "",
        f"- 晋升 ML 写回主分：`{gates.get('promote_ml')}`",
        f"- 切换 experiment arm：`{gates.get('switch_arm')}`",
        f"- 起草 Hermes：`{gates.get('write_hermes')}`（默认关）",
        "",
        "## L1 / 模型 / Paper",
        "",
        f"- L1：{l1.get('state')} ×{l1.get('position_factor')} ｜ trade_date={l1.get('trade_date')} ｜ sse={l1.get('sse_close')}",
        f"- 晋升判据 IC（透镜 oos_ic_mean）：{_pct(ml.get('walk_forward_ic'))}（晋升线 4%）｜ fullmarket IC：{_pct(ml.get('fullmarket_ic'))}",
        f"- 生产重训（shap_lgbm_model_v2）：{ml.get('retrain_time') or '数据未覆盖'} ｜ train_end={ml.get('retrain_train_end') or '数据未覆盖'} ｜ WF IC={_pct(ml.get('shap_walk_forward_ic'))}",
        f"- 透镜模型（ml_rank_latest）：train_end={ml.get('lens_train_end') or '数据未覆盖'} ｜ OOS IC={_pct(ml.get('lens_oos_ic'))}",
        f"- ML∩生产 Top：{ml.get('overlap_in_top10') if ml.get('overlap_in_top10') is not None else '数据未覆盖'}/10",
        f"- paper 近 {PAPER_WINDOW} 日 pick_5d baseline：{_pct(paper.get('pick5d_baseline'))}（n={paper.get('n_5d')}）",
        f"- paper ml_rank / v3+ml：作废（前视偏差，不展示）",
        f"- 最佳臂：{paper.get('best_arm') or '数据未覆盖'} {_pct(paper.get('best_pick5d'))} ｜ baseline 是否第一：{paper.get('baseline_is_best')}",
        "",
        "## 拉伸目标",
        "",
        "- 实盘月收益 20% 是拉伸层，不是本周 KPI。纸面 pick_5d ≠ 组合月收益。",
        "",
        "## 本周 3 件事",
        "",
    ]
    for i, item in enumerate(board.get("this_week") or [], 1):
        lines.append(f"{i}. {item}")
    lines.extend(
        [
            "",
            "## 这张板覆盖谁",
            "",
            "- 小7：读本看板，对 kaka 做持仓建议。不编排任务。",
            "- DSH：`prompts/dsh_ml_train_loop.md` / `prompts/dsh_system_optimize.md`。实验不过闸不进生产。",
            "- WorkBuddy：`prompts/workbuddy_monitor.md`。数据与文件，只读本看板。",
            "- 全席位见 `SYSTEM_ROLE_CONTRACT.md`。Hermes 不在这张板上。",
            "",
        ]
    )
    return "\n".join(lines)


def write_board() -> dict:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    board = build_board()
    BOARD_JSON.write_text(
        json.dumps(board, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    BOARD_MD.write_text(render_md(board), encoding="utf-8")
    print(f"triad board -> {BOARD_MD}")
    return board


def _dsh_bin() -> str | None:
    return shutil.which("dsh")


def dispatch_dsh(kind: str) -> int:
    dsh = _dsh_bin()
    if not dsh:
        print("未找到 dsh。先: npm install -g @deepseek-ai/dsh")
        return 2
    prompt_name = {
        "dsh-ml": "dsh_ml_train_loop.md",
        "dsh-audit": "dsh_system_optimize.md",
    }.get(kind)
    if not prompt_name:
        print(f"未知 dispatch: {kind}")
        return 2
    prompt_path = ROOT / "prompts" / prompt_name
    text = prompt_path.read_text(encoding="utf-8")
    env = os.environ.copy()
    env.setdefault("DSH_HOME", str(Path.home() / ".dsh"))
    print(f"启动 DSH headless ← {prompt_path}")
    proc = subprocess.run(
        [dsh, "--profile", "headless", text],
        cwd=ROOT,
        env=env,
    )
    return int(proc.returncode)


def main() -> int:
    parser = argparse.ArgumentParser(description="三方调度看板 / DSH 拉起")
    parser.add_argument("--board-only", action="store_true", help="只写 triad_board")
    parser.add_argument(
        "--dispatch",
        choices=("dsh-ml", "dsh-audit"),
        help="写看板后拉起 DSH headless",
    )
    args = parser.parse_args()
    write_board()
    if args.board_only or not args.dispatch:
        return 0
    return dispatch_dsh(args.dispatch)


if __name__ == "__main__":
    sys.exit(main())
