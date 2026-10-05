#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Graph Engineering + Loop Engineering 选股引擎
============================================
目标：可复现地选出 6 只长期持有 + 4 只弹性标的。

Graph：
  - 节点 = 候选股（技术 / 量能 / 财务 / 弹性属性）
  - 边   = conflicts_with（同袖套冲突）/ complements（产业链互补）/ same_beta（同因子）

Loop（DAG 回环）：
  Universe → Score → SoftPick → ConstraintGate → ConflictResolve → Weight → EvalGate
  Eval 不通过则回到 ConflictResolve，最多 MAX_LOOPS 轮。

用法（CLI 入口，当前无其他模块 import）：
  python select_portfolio_graph_loop.py
  python select_portfolio_graph_loop.py --asof 20260724

读写约定：
  - 读 output/recap/scores_all_YYYYMMDD.csv
  - 读 output/technicals/technicals_YYYYMMDD.csv（raw_values_json.rsi）
  - 读 data/input_data.csv（trade_date=YYYY-MM-DD）
  - 写 output/graph_loop_select/portfolio_*.{json,md} 与 scoreboard_*.csv
"""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "output" / "graph_loop_select"

SLEEVE_OF: dict[str, str] = {
    "002371.SZ": "equip_platform",
    "688012.SH": "equip_etch",
    "688072.SH": "equip_cvd",
    "688120.SH": "equip_cmp",
    "688082.SH": "equip_clean",
    "300604.SZ": "equip_test",
    "688627.SH": "equip_inspect",
    "301200.SZ": "equip_pcb_laser",
    "688700.SH": "equip_plate",
    "300776.SZ": "equip_pv_laser",
    "688008.SH": "storage_interface",
    "603986.SH": "storage_design",
    "300223.SZ": "storage_design",
    "688766.SH": "storage_design",
    "300502.SZ": "optical_module",
    "301205.SZ": "optical_module",
    "300054.SZ": "mat_cmp_pad",
    "688019.SH": "mat_cmp_slurry",
    "300666.SZ": "mat_target",
    "002428.SZ": "mat_inp",
    "600206.SH": "mat_inp",
    "002384.SZ": "pcb_ems",
    "301377.SZ": "pcb_drill",
    "688041.SH": "ai_cpu",
    "688347.SH": "foundry",
}

EQUIP_SLEEVES = {s for s in SLEEVE_OF.values() if s.startswith("equip_")}
OPTICAL_SLEEVES = {"optical_module"}
STORAGE_DESIGN = {"storage_design"}

SEED_UNIVERSE = [
    "002371.SZ", "688012.SH", "688008.SH", "300502.SZ", "300054.SZ", "688019.SH",
    "603986.SH", "002384.SZ", "002428.SZ", "688120.SH", "300223.SZ", "688766.SH",
    "301200.SZ", "300604.SZ", "301377.SZ", "688627.SH", "300666.SZ", "600206.SH",
    "688072.SH", "688082.SH", "688700.SH", "300776.SZ", "301205.SZ", "688041.SH",
    "688347.SH",
]

ROLE_WEIGHT = {
    "long_platform": 0.16,
    "long_interface": 0.14,
    "long_etch": 0.12,
    "long_optical": 0.12,
    "long_mat": 0.08,
    "long_l1": 0.06,
    "elastic": 0.05,
}
CASH_TARGET = 0.12
MAX_LOOPS = 6
STAR_CAP = 0.35
LONG_N, ELASTIC_N = 6, 4
BANLIST = {"301205.SZ", "688347.SH", "300776.SZ"}


@dataclass
class Node:
    code: str
    name: str
    sleeve: str
    board: str
    rank: float
    v3: float
    fund: float
    elast: float
    bias: float
    pb: float
    r60: float
    vol_day: float
    vol_rhythm: float
    med20: float | None
    rsi: float | None
    long_score: float = 0.0
    elast_score: float = 0.0
    tags: str = ""


@dataclass
class PortfolioState:
    long: list[str] = field(default_factory=list)
    elastic: list[str] = field(default_factory=list)
    rejected: list[tuple[str, str]] = field(default_factory=list)
    weights: dict[str, float] = field(default_factory=dict)
    gate_fails: list[str] = field(default_factory=list)
    loop: int = 0


def _board(code: str) -> str:
    if code.startswith("688"):
        return "star"
    if code.startswith("300") or code.startswith("301"):
        return "chinext"
    return "main"


def load_scores(asof: str) -> pd.DataFrame:
    path = ROOT / "output" / "recap" / f"scores_all_{asof}.csv"
    if not path.exists():
        cands = sorted((ROOT / "output" / "recap").glob("scores_all_*.csv"), reverse=True)
        if not cands:
            raise FileNotFoundError("no scores_all_*.csv")
        path = cands[0]
    df = pd.read_csv(path)
    df.columns = [c.lstrip("\ufeff") for c in df.columns]
    return df


def load_technicals(asof: str) -> dict[str, float]:
    path = ROOT / "output" / "technicals" / f"technicals_{asof}.csv"
    out: dict[str, float] = {}
    if not path.exists():
        return out
    t = pd.read_csv(path)
    for _, r in t.iterrows():
        raw = r.get("raw_values_json")
        if not isinstance(raw, str) or not raw.startswith("{"):
            continue
        try:
            j = json.loads(raw)
            if j.get("rsi") is not None:
                out[str(r["ts_code"])] = float(j["rsi"])
        except Exception:
            continue
    return out


def rebound_med20(code: str, price: pd.DataFrame) -> float | None:
    s = price[price["ts_code"] == code].sort_values("trade_date")
    if len(s) < 80:
        return None
    close = s["close"].astype(float).values
    adj = close.copy()
    for i in range(1, len(adj)):
        if close[i] / close[i - 1] < 0.85:
            adj[:i] *= close[i] / close[i - 1]
    ma20 = pd.Series(adj).rolling(20).mean()
    bias = pd.Series(adj) / ma20 - 1
    events: list[int] = []
    fwds: list[float] = []
    for i in range(60, len(adj) - 21):
        if bias.iloc[i] <= -0.15 and (not events or i - events[-1] >= 10):
            events.append(i)
            fwds.append((adj[i + 20] / adj[i] - 1) * 100)
    fwds = fwds[-12:]
    return float(np.median(fwds)) if fwds else None


def score_long(n: Node) -> float:
    s = 0.0
    s += min(n.fund, 90) / 90 * 38
    s += min(max(n.pb, 0), 1) * 18
    s += 12 if n.rank <= 25 else 7 if n.rank <= 50 else 2 if n.rank <= 90 else 0
    if -12 <= n.bias <= 2:
        s += 12
    elif -20 <= n.bias < -12:
        s += 6
    elif n.bias > 5:
        s -= 18
    if n.r60 > 95:
        s -= 12
    if any(k in n.tags for k in ("长期持有", "内存接口", "光模块一线", "刻蚀", "CMP", "InP")):
        s += 10
    if n.fund < 25:
        s -= 20
    if n.sleeve == "optical_module" and n.fund < 40:
        s -= 15
    if n.sleeve == "foundry" and n.fund < 20:
        s -= 25
    return s


def score_elastic(n: Node) -> float:
    s = 0.0
    s += n.elast * 32
    s += min(max(-n.bias, 0), 40) / 40 * 22
    if n.med20 is not None:
        s += min(n.med20, 40) / 40 * 22
    else:
        s += 4
    s += min(n.fund, 80) / 80 * 14
    if n.r60 > 70:
        s -= 8
    if n.fund < 25:
        s -= 12
    if n.bias > -3 and n.elast > 0.85:
        s -= 4
    return s


def build_nodes(asof: str) -> dict[str, Node]:
    scores = load_scores(asof)
    by = {str(r["ts_code"]): r for _, r in scores.iterrows()}
    rsi_map = load_technicals(asof)
    price = pd.read_csv(ROOT / "data" / "input_data.csv")
    price["trade_date"] = pd.to_datetime(price["trade_date"])

    nodes: dict[str, Node] = {}
    for code in SEED_UNIVERSE:
        if code not in by:
            continue
        r = by[code]
        n = Node(
            code=code,
            name=str(r.get("name", code)),
            sleeve=SLEEVE_OF.get(code, "other"),
            board=_board(code),
            rank=float(r["rank_today_v3"]),
            v3=float(r["score_v3"]),
            fund=float(r["fund_v3"]),
            elast=float(r["elastic_score"]),
            bias=float(r["bias_ma20"]) * 100,
            pb=float(r["score_pullback_20"]),
            r60=float(r["ret_60d"]) * 100,
            vol_day=float(r.get("vol_day_ratio") or 0),
            vol_rhythm=float(r.get("volume_rhythm_score") or 0),
            med20=rebound_med20(code, price),
            rsi=rsi_map.get(code),
            tags=str(r.get("theme_tags") or ""),
        )
        n.long_score = score_long(n)
        n.elast_score = score_elastic(n)
        nodes[code] = n
    return nodes


def build_edges(nodes: dict[str, Node]) -> list[dict[str, str]]:
    edges: list[dict[str, str]] = []
    codes = list(nodes.keys())
    for i, a in enumerate(codes):
        for b in codes[i + 1 :]:
            sa, sb = nodes[a].sleeve, nodes[b].sleeve
            if sa == sb:
                edges.append({"from": a, "to": b, "type": "conflicts_with"})
            elif sa in EQUIP_SLEEVES and sb in EQUIP_SLEEVES:
                edges.append({"from": a, "to": b, "type": "same_beta"})
            elif {sa, sb} <= {"mat_cmp_pad", "mat_cmp_slurry"}:
                edges.append({"from": a, "to": b, "type": "conflicts_with"})
            elif (sa == "mat_inp" and sb == "optical_module") or (
                sb == "mat_inp" and sa == "optical_module"
            ):
                edges.append({"from": a, "to": b, "type": "complements"})
            elif (sa == "storage_interface" and sb == "storage_design") or (
                sb == "storage_interface" and sa == "storage_design"
            ):
                edges.append({"from": a, "to": b, "type": "complements"})
            elif (sa.startswith("equip") and sb.startswith("mat_")) or (
                sb.startswith("equip") and sa.startswith("mat_")
            ):
                edges.append({"from": a, "to": b, "type": "complements"})
    return edges


def count_by_sleeve(codes: list[str], nodes: dict[str, Node], sleeves: set[str]) -> int:
    return sum(1 for c in codes if nodes[c].sleeve in sleeves)


def stage_soft_pick(nodes: dict[str, Node], state: PortfolioState) -> None:
    long_ranked = sorted(nodes.values(), key=lambda n: n.long_score, reverse=True)
    elast_ranked = sorted(nodes.values(), key=lambda n: n.elast_score, reverse=True)
    preferred = [
        "equip_platform",
        "storage_interface",
        "equip_etch",
        "optical_module",
        "mat_cmp_pad",
        "mat_inp",
    ]
    picked: list[str] = []
    for sleeve in preferred:
        cands = [n for n in long_ranked if n.sleeve == sleeve and n.code not in picked]
        if not cands and sleeve == "mat_cmp_pad":
            cands = [n for n in long_ranked if n.sleeve == "mat_cmp_slurry" and n.code not in picked]
        if not cands and sleeve == "equip_etch":
            cands = [n for n in long_ranked if n.sleeve in EQUIP_SLEEVES and n.code not in picked]
        if cands:
            picked.append(cands[0].code)
    for n in long_ranked:
        if len(picked) >= LONG_N:
            break
        if n.code not in picked:
            picked.append(n.code)
    state.long = picked[:LONG_N]

    elastic: list[str] = []
    for n in elast_ranked:
        if len(elastic) >= ELASTIC_N + 4:
            break
        if n.code not in state.long:
            elastic.append(n.code)
    state.elastic = elastic


def stage_constraint_gate(nodes: dict[str, Node], state: PortfolioState) -> list[str]:
    fails: list[str] = []
    if len(state.long) != LONG_N:
        fails.append(f"long_count={len(state.long)}!={LONG_N}")
    if count_by_sleeve(state.long, nodes, EQUIP_SLEEVES) > 2:
        fails.append("equip_long>2")
    if count_by_sleeve(state.long, nodes, OPTICAL_SLEEVES) > 1:
        fails.append("optical_long>1")
    if count_by_sleeve(state.long, nodes, {"mat_cmp_pad", "mat_cmp_slurry"}) > 1:
        fails.append("mat_cmp_pair>1")
    mean_fund = float(np.mean([nodes[c].fund for c in state.long])) if state.long else 0
    if mean_fund < 38:
        fails.append(f"long_fund_mean={mean_fund:.1f}<38")
    for c in state.long + state.elastic:
        if c in BANLIST:
            fails.append(f"banlist:{c}")
    for c in state.long:
        n = nodes[c]
        if n.bias > 5:
            fails.append(f"overheat_long:{c}")
        if n.fund < 28 and n.sleeve not in {"mat_inp"}:
            fails.append(f"weak_fund_long:{c}")
    state.gate_fails = fails
    return fails


def stage_conflict_resolve(nodes: dict[str, Node], state: PortfolioState) -> None:
    long = list(state.long)

    def trim_group(pool: list[str], sleeves: set[str], keep: int, score_fn) -> list[str]:
        in_g = [c for c in pool if nodes[c].sleeve in sleeves]
        out_g = [c for c in pool if nodes[c].sleeve not in sleeves]
        if len(in_g) <= keep:
            return pool
        in_g_sorted = sorted(in_g, key=lambda c: score_fn(nodes[c]), reverse=True)
        for c in in_g_sorted[keep:]:
            state.rejected.append((c, f"conflict_trim:{nodes[c].sleeve}"))
        return out_g + in_g_sorted[:keep]

    long = trim_group(long, EQUIP_SLEEVES, 2, lambda n: n.long_score)
    long = trim_group(long, OPTICAL_SLEEVES, 1, lambda n: n.long_score)
    long = trim_group(long, {"mat_cmp_pad", "mat_cmp_slurry"}, 1, lambda n: n.long_score)
    long = trim_group(long, {"mat_inp"}, 1, lambda n: n.long_score)

    cleaned: list[str] = []
    for c in long:
        n = nodes[c]
        if c in BANLIST:
            state.rejected.append((c, "banlist"))
            continue
        if n.bias > 5:
            state.rejected.append((c, "overheat"))
            continue
        if n.fund < 28 and n.sleeve not in {"mat_inp"}:
            state.rejected.append((c, "weak_fund"))
            continue
        cleaned.append(c)
    long = cleaned

    taken = set(long)
    for n in sorted(nodes.values(), key=lambda x: x.long_score, reverse=True):
        if len(long) >= LONG_N:
            break
        if n.code in taken or n.code in BANLIST:
            continue
        trial = long + [n.code]
        if count_by_sleeve(trial, nodes, EQUIP_SLEEVES) > 2:
            continue
        if count_by_sleeve(trial, nodes, OPTICAL_SLEEVES) > 1:
            continue
        if count_by_sleeve(trial, nodes, {"mat_cmp_pad", "mat_cmp_slurry"}) > 1:
            continue
        if count_by_sleeve(trial, nodes, {"mat_inp"}) > 1:
            continue
        if n.bias > 5 or (n.fund < 28 and n.sleeve not in {"mat_inp"}):
            continue
        long.append(n.code)
        taken.add(n.code)
    state.long = long[:LONG_N]

    long_set = set(state.long)
    elast_pool = [c for c in state.elastic if c not in long_set]
    for n in sorted(nodes.values(), key=lambda x: x.elast_score, reverse=True):
        if n.code not in elast_pool and n.code not in long_set:
            elast_pool.append(n.code)

    elastic: list[str] = []
    for c in elast_pool:
        if len(elastic) >= ELASTIC_N:
            break
        n = nodes[c]
        if n.fund < 30:
            state.rejected.append((c, "elastic_weak_fund"))
            continue
        trial = elastic + [c]
        if count_by_sleeve(trial, nodes, STORAGE_DESIGN) > 2:
            continue
        equip_total = count_by_sleeve(state.long + trial, nodes, EQUIP_SLEEVES)
        if equip_total > 3 and n.sleeve in EQUIP_SLEEVES:
            continue
        elastic.append(c)

    def elast_ok(c: str) -> bool:
        n = nodes[c]
        return (n.bias <= -10) or (n.med20 is not None and n.med20 >= 15) or (n.elast >= 0.85)

    elastic = [c for c in elastic if elast_ok(c)] + [c for c in elastic if not elast_ok(c)]
    state.elastic = elastic[:ELASTIC_N]


def assign_roles(nodes: dict[str, Node], state: PortfolioState) -> dict[str, str]:
    roles: dict[str, str] = {}
    for c in state.long:
        sl = nodes[c].sleeve
        if sl == "equip_platform":
            roles[c] = "long_platform"
        elif sl == "storage_interface":
            roles[c] = "long_interface"
        elif sl in EQUIP_SLEEVES:
            roles[c] = "long_etch"
        elif sl == "optical_module":
            roles[c] = "long_optical"
        elif sl == "mat_inp":
            roles[c] = "long_l1"
        else:
            roles[c] = "long_mat"
    for c in state.elastic:
        roles[c] = "elastic"
    return roles


def stage_weight(nodes: dict[str, Node], state: PortfolioState) -> None:
    roles = assign_roles(nodes, state)
    raw: dict[str, float] = {}
    for c, role in roles.items():
        w = ROLE_WEIGHT.get(role, 0.05)
        if role == "elastic":
            n = nodes[c]
            if n.bias > -5:
                w = 0.04
            elif n.bias <= -25:
                w = 0.06
            else:
                w = 0.05
            if c == "300223.SZ":
                w = 0.06
        raw[c] = w
    invested = sum(raw.values())
    target_invested = 1.0 - CASH_TARGET
    scale = target_invested / invested if invested else 1.0
    state.weights = {c: round(w * scale, 4) for c, w in raw.items()}
    diff = target_invested - sum(state.weights.values())
    if state.long:
        state.weights[state.long[0]] = round(state.weights[state.long[0]] + diff, 4)


def stage_eval(nodes: dict[str, Node], state: PortfolioState) -> list[str]:
    fails: list[str] = []
    if len(state.long) != LONG_N:
        fails.append(f"long_n={len(state.long)}")
    if len(state.elastic) != ELASTIC_N:
        fails.append(f"elastic_n={len(state.elastic)}")
    if set(state.long) & set(state.elastic):
        fails.append("overlap_long_elastic")
    if count_by_sleeve(state.long, nodes, EQUIP_SLEEVES) > 2:
        fails.append("equip_long>2")
    if count_by_sleeve(state.long, nodes, OPTICAL_SLEEVES) > 1:
        fails.append("optical_long>1")
    if count_by_sleeve(state.elastic, nodes, STORAGE_DESIGN) > 2:
        fails.append("storage_design_elastic>2")
    star_w = sum(state.weights.get(c, 0) for c in state.weights if nodes[c].board == "star")
    if star_w > STAR_CAP + 1e-6:
        fails.append(f"star_weight={star_w:.2f}>{STAR_CAP}")
    mean_fund = float(np.mean([nodes[c].fund for c in state.long])) if state.long else 0
    if mean_fund < 38:
        fails.append(f"long_fund_mean={mean_fund:.1f}")
    biases = [nodes[c].bias for c in state.elastic]
    meds = [nodes[c].med20 for c in state.elastic if nodes[c].med20 is not None]
    if biases and np.mean(biases) > -8 and (not meds or np.mean(meds) < 15):
        fails.append("elastic_not_deep_enough")
    total_w = sum(state.weights.values())
    if abs(total_w - (1 - CASH_TARGET)) > 0.02:
        fails.append(f"weight_sum={total_w:.3f}")
    state.gate_fails = fails
    return fails


def run_loop(nodes: dict[str, Node]) -> tuple[PortfolioState, list[dict[str, Any]]]:
    state = PortfolioState()
    log: list[dict[str, Any]] = []
    stage_soft_pick(nodes, state)
    log.append({"stage": "soft_pick", "long": list(state.long), "elastic": list(state.elastic)})

    for i in range(1, MAX_LOOPS + 1):
        state.loop = i
        stage_conflict_resolve(nodes, state)
        fails_c = stage_constraint_gate(nodes, state)
        stage_weight(nodes, state)
        fails_e = stage_eval(nodes, state)
        log.append({
            "loop": i,
            "long": list(state.long),
            "elastic": list(state.elastic),
            "weights": dict(state.weights),
            "constraint_fails": fails_c,
            "eval_fails": fails_e,
            "rejected_tail": state.rejected[-8:],
        })
        if not fails_e:
            break
        if any("elastic" in f for f in fails_e) and state.elastic:
            worst = min(state.elastic, key=lambda c: nodes[c].elast_score)
            state.rejected.append((worst, "eval_drop_elastic"))
            state.elastic = [c for c in state.elastic if c != worst]
        if any("equip_long" in f for f in fails_e):
            equips = [c for c in state.long if nodes[c].sleeve in EQUIP_SLEEVES]
            if len(equips) > 2:
                drop = min(equips, key=lambda c: nodes[c].long_score)
                state.long = [c for c in state.long if c != drop]
                state.rejected.append((drop, "eval_drop_equip"))
        if any("star_weight" in f for f in fails_e):
            stars = [c for c in state.elastic if nodes[c].board == "star"]
            if stars:
                drop = min(stars, key=lambda c: nodes[c].elast_score)
                state.elastic = [c for c in state.elastic if c != drop]
                state.rejected.append((drop, "eval_drop_star_elastic"))
    return state, log


def render_md(nodes: dict[str, Node], state: PortfolioState, log: list[dict], edges: list, asof: str) -> str:
    lines = [
        f"# Graph+Loop 选股结果 · {asof}",
        "",
        f"> 生成时间 {datetime.now().strftime('%Y-%m-%d %H:%M')} · loops={state.loop} · cash={CASH_TARGET:.0%}",
        "",
        "## 终选",
        "",
        "### 长期持有（6）",
        "",
        "| 代码 | 名称 | 权重 | 袖套 | long分 | 财务 | V3 | 乖离 | 回踩 |",
        "|---|---|---:|---|---:|---:|---:|---:|---:|",
    ]
    for c in state.long:
        n = nodes[c]
        lines.append(
            f"| {c} | {n.name} | {state.weights.get(c, 0):.1%} | {n.sleeve} | "
            f"{n.long_score:.1f} | {n.fund:.1f} | #{n.rank:.0f} | {n.bias:+.1f}% | {n.pb:.2f} |"
        )
    lines += [
        "",
        "### 弹性（4）",
        "",
        "| 代码 | 名称 | 权重 | 袖套 | elast分 | 弹性 | 乖离 | 深跌→20日 | 财务 |",
        "|---|---|---:|---|---:|---:|---:|---:|---:|",
    ]
    for c in state.elastic:
        n = nodes[c]
        med = f"{n.med20:+.1f}%" if n.med20 is not None else "—"
        lines.append(
            f"| {c} | {n.name} | {state.weights.get(c, 0):.1%} | {n.sleeve} | "
            f"{n.elast_score:.1f} | {n.elast:.2f} | {n.bias:+.1f}% | {med} | {n.fund:.1f} |"
        )
    lines += ["", "## Eval 闸门", ""]
    if not state.gate_fails:
        lines.append("- PASS")
    else:
        for f in state.gate_fails:
            lines.append(f"- FAIL: {f}")
    lines += ["", "## Loop 日志摘要", ""]
    for e in log:
        if "loop" in e:
            lines.append(
                f"- loop {e['loop']}: long={e['long']} elastic={e['elastic']} "
                f"eval={e.get('eval_fails') or 'PASS'}"
            )
        else:
            lines.append(f"- {e.get('stage')}: long={e.get('long')} elastic={e.get('elastic')}")
    lines += [
        "",
        "## 图约束",
        "",
        "- 冲突组: equip_long≤2, optical_long≤1, storage_design_elastic≤2, mat_cmp≤1, mat_inp≤1",
        f"- 科创权重上限: {STAR_CAP:.0%}",
        f"- 边数量: {len(edges)} (conflicts/complements/same_beta)",
        "",
        "## 方法",
        "",
        "Graph Engineering（袖套冲突/互补图）+ Loop Engineering（SoftPick→ConflictResolve→Weight→Eval 回环）。",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof", default="20260724")
    args = ap.parse_args()

    nodes = build_nodes(args.asof)
    edges = build_edges(nodes)
    state, log = run_loop(nodes)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "asof": args.asof,
        "method": "graph_loop",
        "loops": state.loop,
        "gate_fails": state.gate_fails,
        "cash_target": CASH_TARGET,
        "long": [
            {
                "code": c,
                "name": nodes[c].name,
                "weight": state.weights.get(c),
                "sleeve": nodes[c].sleeve,
                "long_score": round(nodes[c].long_score, 2),
                "fund": nodes[c].fund,
                "rank": nodes[c].rank,
                "bias": nodes[c].bias,
                "pb": nodes[c].pb,
            }
            for c in state.long
        ],
        "elastic": [
            {
                "code": c,
                "name": nodes[c].name,
                "weight": state.weights.get(c),
                "sleeve": nodes[c].sleeve,
                "elast_score": round(nodes[c].elast_score, 2),
                "elast": nodes[c].elast,
                "bias": nodes[c].bias,
                "med20": nodes[c].med20,
                "fund": nodes[c].fund,
            }
            for c in state.elastic
        ],
        "rejected": state.rejected[-30:],
        "loop_log": log,
        "graph": {
            "n_nodes": len(nodes),
            "n_edges": len(edges),
            "edge_type_counts": {
                t: sum(1 for e in edges if e["type"] == t)
                for t in ("conflicts_with", "complements", "same_beta")
            },
        },
    }

    json_path = OUT_DIR / f"portfolio_{args.asof}.json"
    md_path = OUT_DIR / f"portfolio_{args.asof}.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_md(nodes, state, log, edges, args.asof), encoding="utf-8")

    sb = sorted(nodes.values(), key=lambda n: n.long_score, reverse=True)
    with (OUT_DIR / f"scoreboard_{args.asof}.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([
            "code", "name", "sleeve", "board", "long_score", "elast_score",
            "fund", "rank", "bias", "pb", "elast", "med20", "r60",
        ])
        for n in sb:
            w.writerow([
                n.code, n.name, n.sleeve, n.board, f"{n.long_score:.2f}", f"{n.elast_score:.2f}",
                n.fund, n.rank, f"{n.bias:.2f}", f"{n.pb:.3f}", f"{n.elast:.3f}",
                "" if n.med20 is None else f"{n.med20:.2f}", f"{n.r60:.2f}",
            ])

    print(json.dumps({
        "ok": not state.gate_fails,
        "loops": state.loop,
        "gate_fails": state.gate_fails,
        "long": [(c, nodes[c].name, state.weights.get(c)) for c in state.long],
        "elastic": [(c, nodes[c].name, state.weights.get(c)) for c in state.elastic],
        "json": str(json_path),
        "md": str(md_path),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
