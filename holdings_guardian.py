#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Holdings Guardian v1：盯理事会/目标持仓的危机叠加层（不改 score_v3）。

两层信号（收盘后计算，建议**次日尾盘**执行，见 data/execution_prefs.json）：
  1) 市场层：复用 market_crisis_alert DEFCON → 组合权益敞口上限
  2) 个股层：技术破位（跌破 MA20/MA60、bias、单日暴跌）→ 单票降仓/清弹性

用法:
  python holdings_guardian.py
  python holdings_guardian.py --asof 20260724
  python holdings_guardian.py --backtest --start 20260601 --end 20260724

读写:
  - 读 data/guardian_targets.json（无则用内置理事会权重）
  - 读 data/input_data_with_factors.csv
  - 写 output/guardian/guardian_{asof}.{json,md}
  - 回测写 output/guardian/guardian_backtest_{start}_{end}.{json,md}
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from market_crisis_alert import EXPOSURE_CAP, detect_market_crisis
from defcon_cache import get_defcon

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "output" / "guardian"
TARGETS_PATH = ROOT / "data" / "guardian_targets.json"
PRICE_PATH = ROOT / "data" / "input_data_with_factors.csv"

DEFAULT_TARGETS: dict[str, Any] = {
    "asof": "20260724",
    "cash_target": 0.12,
    "names": {
        "002371.SZ": {"name": "北方华创", "weight": 0.17, "role": "long"},
        "688008.SH": {"name": "澜起科技", "weight": 0.12, "role": "long"},
        "300502.SZ": {"name": "新易盛", "weight": 0.12, "role": "long"},
        "300054.SZ": {"name": "鼎龙股份", "weight": 0.10, "role": "long"},
        "688012.SH": {"name": "中微公司", "weight": 0.095, "role": "long"},
        "688041.SH": {"name": "海光信息", "weight": 0.065, "role": "long"},
        "688766.SH": {"name": "普冉股份", "weight": 0.055, "role": "elastic"},
        "603986.SH": {"name": "兆易创新", "weight": 0.055, "role": "elastic"},
        "301377.SZ": {"name": "鼎泰高科", "weight": 0.05, "role": "elastic"},
        "600206.SH": {"name": "有研新材", "weight": 0.05, "role": "elastic"},
    },
}

BIAS_RED = -0.12
BIAS_YELLOW = -0.08
DAY_CRASH = -0.07
DAY_HARD = -0.05
LONG_CUT = 0.50
ELAST_CUT = 0.0
DERISK_OK_DAYS = 2


@dataclass
class NameAlert:
    ts_code: str
    name: str
    role: str
    target_w: float
    close: float | None
    ma20: float | None
    ma60: float | None
    bias_ma20: float | None
    ret_1d: float | None
    ret_5d: float | None
    level: str
    reasons: list[str] = field(default_factory=list)
    suggested_w: float = 0.0
    action: str = "持有"


@dataclass
class GuardianSnapshot:
    asof: str
    crisis_level: str
    exposure_cap: float
    traffic: str
    decision: str
    invested_target: float
    invested_suggested: float
    cash_suggested: float
    names: list[NameAlert]
    market_reasons: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # 双账户：book 标识本快照属于哪个账户；stable 存稳健账户子快照（dict，保证 JSON 可序列化）
    book: str = "aggressive"
    capital: float | None = None
    stable: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def stable_snapshot(self) -> "GuardianSnapshot | None":
        """把 stable 子快照还原成对象；无则返回 None。"""
        if not self.stable:
            return None
        d = dict(self.stable)
        d["names"] = [NameAlert(**n) for n in d.get("names", [])]
        d.pop("stable", None)
        return GuardianSnapshot(**d)


def _norm_date(s: str) -> str:
    return str(s).replace("-", "")[:8]


def load_targets(path: Path | None = None) -> dict[str, Any]:
    p = path or TARGETS_PATH
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return json.loads(json.dumps(DEFAULT_TARGETS))


def ensure_targets_file() -> Path:
    TARGETS_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not TARGETS_PATH.exists():
        TARGETS_PATH.write_text(
            json.dumps(DEFAULT_TARGETS, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return TARGETS_PATH


def _load_px(codes: list[str]) -> pd.DataFrame:
    cols = [
        "trade_date", "ts_code", "close", "ret_1d", "ret_5d",
        "ma20", "ma60", "bias_ma20",
    ]
    raw = pd.read_csv(PRICE_PATH, low_memory=False)
    use = [c for c in cols if c in raw.columns]
    df = raw[use].copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df[df["ts_code"].isin(codes)].sort_values(["ts_code", "trade_date"])


def _name_level(row: pd.Series) -> tuple[str, list[str]]:
    reasons: list[str] = []
    close = row.get("close")
    ma20 = row.get("ma20")
    ma60 = row.get("ma60")
    bias = row.get("bias_ma20")
    r1 = row.get("ret_1d")
    r5 = row.get("ret_5d")

    below20 = pd.notna(close) and pd.notna(ma20) and float(close) < float(ma20)
    below60 = pd.notna(close) and pd.notna(ma60) and float(close) < float(ma60)
    bias_v = float(bias) if pd.notna(bias) else None
    r1_v = float(r1) if pd.notna(r1) else None
    r5_v = float(r5) if pd.notna(r5) else None

    red_hits = 0
    if below20 and r1_v is not None and r1_v <= DAY_HARD:
        red_hits += 1
        reasons.append(f"破MA20且日跌{r1_v*100:.1f}%")
    if bias_v is not None and bias_v <= BIAS_RED:
        red_hits += 1
        reasons.append(f"bias20={bias_v*100:.1f}%")
    if r1_v is not None and r1_v <= DAY_CRASH:
        red_hits += 1
        reasons.append(f"单日暴跌{r1_v*100:.1f}%")
    if below60 and below20 and (r5_v is not None and r5_v <= -0.08):
        red_hits += 1
        reasons.append("破MA60+5日弱")

    if red_hits >= 2 or (r1_v is not None and r1_v <= -0.095):
        return "RED", reasons or ["多重破位"]

    yellow = False
    if below20:
        yellow = True
        reasons.append("收盘<MA20")
    if bias_v is not None and bias_v <= BIAS_YELLOW:
        yellow = True
        reasons.append(f"bias偏弱{bias_v*100:.1f}%")
    if r1_v is not None and r1_v <= DAY_HARD:
        yellow = True
        reasons.append(f"日跌{r1_v*100:.1f}%")
    if yellow:
        return "YELLOW", reasons
    return "GREEN", []


def _shares_for(ts_code: str) -> int | None:
    """取该票持仓股数；取不到返回 None。

    2026-09-03 修正（第 6 波静默失效治理）：原 `except Exception: return None` 静默。
    None 会让 `lot_safe_weight_cut` 走「缺手数，禁止写减半」分支——**这句话分不清
    是用户真没填股数，还是这里读失败了**，排查方向会被带偏（与 lot_guard._load_holdings
    同一个坑）。现在读取失败显式告警。
    """
    code6 = str(ts_code).split(".")[0]
    try:
        from lot_guard import holdings_shares_map

        info = holdings_shares_map().get(code6)
        if info is None:
            return None
        return int(info["shares"])
    except Exception as exc:
        print(f"[holdings_guardian] ⚠️ 取 {code6} 持仓股数失败"
              f"（{type(exc).__name__}: {exc}）→ 该票手数不可知，"
              f"灯号将写「缺手数，禁止写减半」（**是读取失败，不是没填股数**）")
        return None


def _suggest_name_weight(
    role: str,
    target_w: float,
    level: str,
    *,
    ts_code: str = "",
    shares: int | None = None,
    lot_aware: bool = True,
) -> tuple[float, str]:
    if level == "RED":
        if role == "elastic":
            return ELAST_CUT * target_w, "弹性破位→全清至现金"
        if lot_aware:
            from lot_guard import lot_safe_weight_cut

            return lot_safe_weight_cut(ts_code, shares, target_w, LONG_CUT, "长期破位")
        return LONG_CUT * target_w, "长期破位→降权（回测权重，禁止写减半）"
    if level == "YELLOW":
        if role == "elastic":
            if lot_aware:
                from lot_guard import lot_safe_weight_cut

                return lot_safe_weight_cut(ts_code, shares, target_w, 0.5, "弹性转黄")
            return 0.5 * target_w, "弹性转黄→降权（回测权重，禁止写减半）"
        return target_w, "长期转黄→观察不减核"
    return target_w, "持有"


def _evaluate_book(
    names_cfg: dict[str, Any],
    cash_target: float,
    *,
    asof: str | None,
    prices: pd.DataFrame | None,
    book: str = "aggressive",
    capital: float | None = None,
) -> GuardianSnapshot:
    """对**单个账户**跑一遍 Guardian 灯号。

    2026-09-03 前 holdings_guardian 只读 targets["names"]（进取账户），
    稳健账户（guardian_targets.json 的 stable 段，资本 ¥80,000）**完全没有灯号** ——
    约 18.6% 的资产落在风控盲区（有研新材 47.25% 超限正是在这个账户里，
    却从未进入 Guardian 输出）。本函数把评估逻辑抽成账本级，供两个账户复用。
    """
    codes = list(names_cfg.keys())
    px = prices if prices is not None else _load_px(codes)
    if asof:
        nd = _norm_date(asof)
        asof_ts = pd.Timestamp(f"{nd[:4]}-{nd[4:6]}-{nd[6:8]}")
        px = px[px["trade_date"] <= asof_ts]
    if px.empty:
        raise SystemExit("无行情")
    asof_ts = pd.Timestamp(px["trade_date"].max())
    asof_s = asof_ts.strftime("%Y%m%d")

    crisis = get_defcon(as_of=asof_ts, compute_streak=False)
    cap = float(EXPOSURE_CAP.get(crisis.level, 1.0))

    day = px[px["trade_date"] == asof_ts].set_index("ts_code")
    alerts: list[NameAlert] = []
    raw_suggested = 0.0
    for code, meta in names_cfg.items():
        tw = float(meta["weight"])
        role = str(meta.get("role", "long"))
        name = str(meta.get("name", code))
        if code not in day.index:
            alerts.append(
                NameAlert(
                    code, name, role, tw, None, None, None, None, None, None,
                    "YELLOW", ["当日无行情"], tw, "缺行情·暂维持",
                )
            )
            raw_suggested += tw
            continue
        row = day.loc[code]
        level, reasons = _name_level(row)
        sw, action = _suggest_name_weight(
            role, tw, level, ts_code=code, shares=_shares_for(code), lot_aware=True
        )
        alerts.append(
            NameAlert(
                ts_code=code,
                name=name,
                role=role,
                target_w=tw,
                close=float(row["close"]) if pd.notna(row.get("close")) else None,
                ma20=float(row["ma20"]) if "ma20" in row and pd.notna(row["ma20"]) else None,
                ma60=float(row["ma60"]) if "ma60" in row and pd.notna(row["ma60"]) else None,
                bias_ma20=(
                    float(row["bias_ma20"])
                    if "bias_ma20" in row and pd.notna(row["bias_ma20"])
                    else None
                ),
                ret_1d=float(row["ret_1d"]) if "ret_1d" in row and pd.notna(row["ret_1d"]) else None,
                ret_5d=float(row["ret_5d"]) if "ret_5d" in row and pd.notna(row["ret_5d"]) else None,
                level=level,
                reasons=reasons,
                suggested_w=sw,
                action=action,
            )
        )
        raw_suggested += sw

    if raw_suggested > cap + 1e-12:
        scale = cap / raw_suggested
        for a in alerts:
            a.suggested_w *= scale
            if scale < 0.999:
                a.action = f"{a.action}；市场{crisis.level}压仓×{scale:.2f}"
        invested_suggested = cap
    else:
        invested_suggested = raw_suggested

    n_red = sum(1 for a in alerts if a.level == "RED")
    n_yel = sum(1 for a in alerts if a.level == "YELLOW")
    if crisis.level in ("DEFCON1", "DEFCON2") or n_red >= 2:
        traffic = "RED"
    elif crisis.level == "DEFCON3" or n_red >= 1 or n_yel >= 3:
        traffic = "YELLOW"
    else:
        traffic = "GREEN"

    if traffic == "RED":
        decision = (
            f"防御：权益建议 ≤{invested_suggested*100:.0f}%"
            f"（上限{cap*100:.0f}%），优先减 RED/弹性"
        )
    elif traffic == "YELLOW":
        decision = "谨慎：维持核、修剪弹性黄灯；不加仓"
    else:
        decision = "正常：按目标权重持有/再平衡"

    market_reasons = list(crisis.flags or [])
    if crisis.level != "OK":
        market_reasons.insert(0, f"crisis={crisis.level}")

    invested_target = sum(float(m["weight"]) for m in names_cfg.values())
    cap_note = f"（账户资本 {capital:,.0f}）" if capital else ""
    notes = [
        "信号按收盘计，建议次日尾盘（14:30–14:50）执行；灾难止损可盘中；不改 score_v3。",
        f"[{book}]{cap_note} 目标投入 {invested_target*100:.0f}% + 现金目标 "
        f"{cash_target*100:.0f}%。",
    ]
    return GuardianSnapshot(
        asof=asof_s,
        crisis_level=crisis.level,
        exposure_cap=cap,
        traffic=traffic,
        decision=decision,
        invested_target=invested_target,
        invested_suggested=invested_suggested,
        cash_suggested=1.0 - invested_suggested,
        names=alerts,
        market_reasons=market_reasons,
        notes=notes,
        book=book,
        capital=capital,
    )


def evaluate_guardian(
    asof: str | None = None,
    *,
    prices: pd.DataFrame | None = None,
    targets: dict[str, Any] | None = None,
) -> GuardianSnapshot:
    """进取 + 稳健**双账户**评估。

    向后兼容：`snap.names` 仍然 = 进取账户（所有既有调用方语义不变）。
    稳健账户快照挂在 `snap.stable`（dict）或 `snap.stable_snapshot`（对象）。
    稳健账户缺失或失败时**显式写进 notes 告警**，不静默跳过。
    """
    targets = targets or load_targets()
    agg_capital = targets.get("capital")
    snap = _evaluate_book(
        targets["names"],
        float(targets.get("cash_target", 0.12)),
        asof=asof,
        prices=prices,
        book="aggressive",
        capital=float(agg_capital) if agg_capital else None,
    )

    stable_cfg = targets.get("stable")
    stable_names = stable_cfg.get("names") if isinstance(stable_cfg, dict) else None
    if stable_names:
        try:
            s_cap = stable_cfg.get("capital")
            ssnap = _evaluate_book(
                stable_names,
                float(stable_cfg.get("cash_target", 0.2)),
                asof=asof,
                prices=None,
                book="stable",
                capital=float(s_cap) if s_cap else None,
            )
            snap.stable = ssnap.to_dict()
        except Exception as exc:  # 稳健账户失败不应拖垮进取账户
            snap.notes.append(
                f"⚠️ 稳健账户灯号生成失败（{exc}）——该账户当前**无风控灯号（盲区）**"
            )
    else:
        snap.notes.append(
            "⚠️ guardian_targets.json 无 stable 段 → 稳健账户**无风控灯号（盲区）**"
        )
    return snap


def format_action_digest(snap: GuardianSnapshot) -> str:
    """置顶「今日必做」：清仓 / 减仓 / 观察。"""
    clear = [a for a in snap.names if a.suggested_w <= 1e-9 and a.target_w > 0]
    cut = [
        a
        for a in snap.names
        if a.suggested_w + 1e-9 < a.target_w and a.suggested_w > 1e-9
    ]
    hold = [a for a in snap.names if abs(a.suggested_w - a.target_w) <= 1e-9]

    lines = [
        f"## 今日持仓行动（必看）· {snap.asof}",
        "",
        f"**Guardian {snap.traffic}** · DEFCON `{snap.crisis_level}` · "
        f"**{snap.decision}**",
        "",
        f"- 建议组合投入 **{snap.invested_suggested*100:.1f}%** / "
        f"现金 **{snap.cash_suggested*100:.1f}%**"
        f"（目标投入 {snap.invested_target*100:.1f}%）",
        "",
    ]
    if clear:
        lines.append("### 清仓 / 不宜持仓")
        for a in clear:
            why = "; ".join(a.reasons) if a.reasons else a.action
            lines.append(
                f"- **{a.ts_code} {a.name}**（{a.role}，原目标 {a.target_w*100:.1f}%）→ "
                f"**建议 0%**：{why}"
            )
        lines.append("")
    else:
        lines.append("### 清仓 / 不宜持仓\n\n- （无）\n")

    if cut:
        lines.append("### 减仓（保留部分）")
        for a in cut:
            lines.append(
                f"- **{a.ts_code} {a.name}**：{a.target_w*100:.1f}% → "
                f"**{a.suggested_w*100:.1f}%**（{a.action}）"
            )
        lines.append("")
    if hold:
        names = "、".join(f"{a.name}" for a in sorted(hold, key=lambda x: -x.target_w))
        lines.append(f"### 维持目标权重\n\n- {names}\n")

    lines.append(
        "> 只看本复盘即可；Guardian 明细见下一节。"
        "信号收盘计、建议次日尾盘（14:30–14:50）执行；灾难止损可盘中。\n"
    )
    return "\n".join(lines)


def _book_table_lines(snap: GuardianSnapshot) -> list[str]:
    """单个账户的明细表（进取/稳健共用）。"""
    lines = [
        "| 代码 | 名称 | 角色 | 目标 | 建议 | 灯 | 日收益 | bias20 | 动作 |",
        "|------|------|------|-----:|-----:|:--:|-------:|-------:|------|",
    ]
    for a in sorted(snap.names, key=lambda x: -x.target_w):
        r1 = "—" if a.ret_1d is None else f"{a.ret_1d*100:+.1f}%"
        bias = "—" if a.bias_ma20 is None else f"{a.bias_ma20*100:.1f}%"
        why = "; ".join(a.reasons) if a.reasons else "—"
        lines.append(
            f"| {a.ts_code} | {a.name} | {a.role} | {a.target_w*100:.1f}% | "
            f"{a.suggested_w*100:.1f}% | {a.level} | {r1} | {bias} | "
            f"{a.action} / {why} |"
        )
    lines.append("")
    return lines


def format_guardian_markdown(snap: GuardianSnapshot) -> str:
    digest = format_action_digest(snap)
    cap_note = f"（资本 {snap.capital:,.0f}）" if snap.capital else ""
    lines = [
        digest,
        f"## Holdings Guardian 明细 · {snap.asof}",
        "",
        f"**灯号：{snap.traffic}** · DEFCON `{snap.crisis_level}` · "
        f"敞口上限 `{snap.exposure_cap:.0%}` · 进取账户{cap_note}",
        "",
    ]
    if snap.market_reasons:
        lines.append(f"- 市场：{', '.join(snap.market_reasons)}")
    for n in snap.notes:
        lines.append(f"- {n}")
    lines.append("")
    lines += _book_table_lines(snap)

    ssnap = snap.stable_snapshot
    if ssnap is not None:
        s_cap_note = f"（资本 {ssnap.capital:,.0f}）" if ssnap.capital else ""
        lines += [
            f"### 稳健账户 · 灯号 {ssnap.traffic}{s_cap_note}",
            "",
            f"- 决策：{ssnap.decision}",
            f"- 目标投入 {ssnap.invested_target*100:.0f}% · 建议投入 "
            f"{ssnap.invested_suggested*100:.0f}% · 建议现金 {ssnap.cash_suggested*100:.0f}%",
            "",
        ]
        lines += _book_table_lines(ssnap)
        for n in ssnap.notes:
            lines.append(f"- {n}")
        lines.append("")
    return "\n".join(lines)


def save_guardian(snap: GuardianSnapshot) -> tuple[Path, Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    jp = OUT_DIR / f"guardian_{snap.asof}.json"
    mp = OUT_DIR / f"guardian_{snap.asof}.md"
    jp.write_text(json.dumps(snap.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    mp.write_text(format_guardian_markdown(snap), encoding="utf-8")
    (OUT_DIR / "guardian_latest.md").write_text(
        mp.read_text(encoding="utf-8"), encoding="utf-8"
    )
    return jp, mp


def format_recap_section(asof: str | None = None) -> str:
    try:
        snap = evaluate_guardian(asof)
        save_guardian(snap)
        return format_guardian_markdown(snap)
    except Exception as exc:
        return f"## Holdings Guardian\n\n> 生成失败: {exc}\n"


def _weights_from_snap_logic(
    names_cfg: dict,
    day_rows: pd.DataFrame,
    crisis_level: str,
) -> dict[str, float]:
    cap = float(EXPOSURE_CAP.get(crisis_level, 1.0))
    raw: dict[str, float] = {}
    for code, meta in names_cfg.items():
        tw = float(meta["weight"])
        role = str(meta.get("role", "long"))
        if code not in day_rows.index:
            raw[code] = tw
            continue
        level, _ = _name_level(day_rows.loc[code])
        sw, _ = _suggest_name_weight(role, tw, level, ts_code=code, lot_aware=False)
        raw[code] = sw
    s = sum(raw.values())
    if s > cap + 1e-12:
        scale = cap / s
        raw = {c: w * scale for c, w in raw.items()}
    return raw


def run_backtest(
    start: str,
    end: str,
    *,
    targets: dict[str, Any] | None = None,
) -> dict[str, Any]:
    targets = targets or load_targets()
    names_cfg = targets["names"]
    codes = list(names_cfg.keys())
    base_w = {c: float(m["weight"]) for c, m in names_cfg.items()}
    px = _load_px(codes)
    nd_s, nd_e = _norm_date(start), _norm_date(end)
    start_ts = pd.Timestamp(f"{nd_s[:4]}-{nd_s[4:6]}-{nd_s[6:8]}")
    end_ts = pd.Timestamp(f"{nd_e[:4]}-{nd_e[4:6]}-{nd_e[6:8]}")

    wide_close = px.pivot_table(index="trade_date", columns="ts_code", values="close").sort_index()
    rets = wide_close.pct_change()
    dates = [d for d in wide_close.index if start_ts <= d <= end_ts]
    if len(dates) < 5:
        raise SystemExit("回测区间交易日不足")

    all_px = pd.read_csv(ROOT / "data" / "input_data.csv", parse_dates=["trade_date"])
    crisis_by_day = {
        d: detect_market_crisis(all_px, as_of=d, compute_streak=False).level for d in dates
    }

    live_w = dict(base_w)
    ok_streak = 0
    defensive = False
    rows = []
    nav_bh = 1.0
    nav_g = 1.0
    peak_bh = 1.0
    peak_g = 1.0
    maxdd_bh = 0.0
    maxdd_g = 0.0

    for i, d in enumerate(dates):
        if i == 0:
            day_ret_bh = 0.0
            day_ret_g = 0.0
        else:
            r = rets.loc[d]
            day_ret_bh = float(
                sum(
                    base_w[c] * float(r[c])
                    for c in base_w
                    if c in r.index and pd.notna(r[c])
                )
            )
            day_ret_g = float(
                sum(
                    live_w.get(c, 0.0) * float(r[c])
                    for c in base_w
                    if c in r.index and pd.notna(r[c])
                )
            )
        nav_bh *= 1.0 + day_ret_bh
        nav_g *= 1.0 + day_ret_g
        peak_bh = max(peak_bh, nav_bh)
        peak_g = max(peak_g, nav_g)
        maxdd_bh = min(maxdd_bh, nav_bh / peak_bh - 1.0)
        maxdd_g = min(maxdd_g, nav_g / peak_g - 1.0)

        level = crisis_by_day[d]
        day_panel = px[px["trade_date"] == d].set_index("ts_code")
        suggested = _weights_from_snap_logic(names_cfg, day_panel, level)

        if level in ("DEFCON1", "DEFCON2", "DEFCON3"):
            defensive = True
            ok_streak = 0
            live_w = suggested
        else:
            ok_streak += 1
            live_w = suggested
            if defensive and ok_streak >= DERISK_OK_DAYS:
                defensive = False

        rows.append({
            "date": d.strftime("%Y-%m-%d"),
            "crisis": level,
            "defensive": defensive,
            "invested": sum(live_w.values()),
            "ret_bh": day_ret_bh,
            "ret_g": day_ret_g,
            "nav_bh": nav_bh,
            "nav_g": nav_g,
            "dd_bh": nav_bh / peak_bh - 1.0,
            "dd_g": nav_g / peak_g - 1.0,
        })

    return {
        "start": nd_s,
        "end": nd_e,
        "total_return_buyhold": nav_bh - 1.0,
        "total_return_guardian": nav_g - 1.0,
        "max_drawdown_buyhold": maxdd_bh,
        "max_drawdown_guardian": maxdd_g,
        "alpha_vs_buyhold": (nav_g - 1.0) - (nav_bh - 1.0),
        "mdd_improvement_pp": (maxdd_g - maxdd_bh) * 100,  # 越大越好（如 -15 - (-27)=+12）
        "days": len(dates),
        "defensive_days": int(sum(1 for r in rows if r["defensive"])),
        "series": rows,
        "note": (
            "次日执行；DEFCON1/2/3 进入防御；连续 2 日 OK 解除强制防御标签"
            "（个股破位仍可降仓）"
        ),
    }


def format_backtest_md(res: dict[str, Any]) -> str:
    lines = [
        f"# Guardian 回测 · {res['start']} → {res['end']}",
        "",
        f"> {res['note']}",
        "",
        "## 总览",
        "",
        "| 策略 | 区间收益 | 最大回撤 |",
        "|------|--------:|--------:|",
        f"| 买持理事会 | {res['total_return_buyhold']*100:+.2f}% | "
        f"{res['max_drawdown_buyhold']*100:.2f}% |",
        f"| Guardian 叠加 | {res['total_return_guardian']*100:+.2f}% | "
        f"{res['max_drawdown_guardian']*100:.2f}% |",
        f"| 差额 | {res['alpha_vs_buyhold']*100:+.2f}% | "
        f"回撤收窄 {res['mdd_improvement_pp']:+.2f}pp |",
        "",
        f"- 交易日：{res['days']} · 防御日：{res['defensive_days']}",
        "",
        "## 判读",
        "",
    ]
    improved_mdd = res["max_drawdown_guardian"] > res["max_drawdown_buyhold"]
    if improved_mdd and res["alpha_vs_buyhold"] >= -0.03:
        lines.append(
            "**结论：Guardian 在本轮调整中发挥了风控作用**"
            "（回撤明显收敛，收益未大幅受损）。"
        )
    elif improved_mdd:
        lines.append(
            "**结论：回撤有改善，但收益有代价**——适合作为「保命层」，不是超额层。"
        )
    else:
        lines.append(
            "**结论：本参数下风控未优于买持**——需调阈值或滞后，避免鞭尸。"
        )
    lines += [
        "",
        "## 净值序列（危机日 / 关键日）",
        "",
        "| 日期 | DEFCON | 防御 | 投入 | NAV买持 | NAV守护 |",
        "|------|--------|:----:|-----:|-------:|-------:|",
    ]
    for r in res["series"]:
        show = r["crisis"] != "OK" or r["date"][8:10] in (
            "30", "01", "02", "03", "13", "16", "17", "20", "24",
        )
        if show:
            lines.append(
                f"| {r['date']} | {r['crisis']} | "
                f"{'Y' if r['defensive'] else ''} | "
                f"{r['invested']*100:.0f}% | {r['nav_bh']:.3f} | {r['nav_g']:.3f} |"
            )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof", default=None)
    ap.add_argument("--backtest", action="store_true")
    ap.add_argument("--start", default="20260601")
    ap.add_argument("--end", default="20260724")
    args = ap.parse_args()
    ensure_targets_file()

    if args.backtest:
        res = run_backtest(args.start, args.end)
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        tag = f"{_norm_date(args.start)}_{_norm_date(args.end)}"
        jp = OUT_DIR / f"guardian_backtest_{tag}.json"
        mp = OUT_DIR / f"guardian_backtest_{tag}.md"
        jp.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        mp.write_text(format_backtest_md(res), encoding="utf-8")
        print(f"wrote {mp}")
        print(
            f"BH {res['total_return_buyhold']*100:+.2f}% "
            f"MDD {res['max_drawdown_buyhold']*100:.2f}% | "
            f"G {res['total_return_guardian']*100:+.2f}% "
            f"MDD {res['max_drawdown_guardian']*100:.2f}%"
        )
        return

    snap = evaluate_guardian(args.asof)
    _, mp = save_guardian(snap)
    print(f"wrote {mp}")
    print(f"[进取] {snap.traffic} / {snap.crisis_level} / {snap.decision}")

    ssnap = snap.stable_snapshot
    if ssnap is None:
        # 盲区必须被看见——这是本次修复的核心：以前这里静默跳过
        print("⚠️  [稳健] 无风控灯号 —— 该账户处于风控盲区，见 guardian markdown 的告警行")
        return
    print(
        f"[稳健] {ssnap.traffic} / {ssnap.crisis_level} / {ssnap.decision} "
        f"(建议投入 {ssnap.invested_suggested*100:.0f}%)"
    )
    for a in sorted(ssnap.names, key=lambda x: -x.target_w):
        if a.level in ("RED", "YELLOW"):
            print(f"   ⚠️ {a.ts_code} {a.name} {a.level} → {a.action}")


if __name__ == "__main__":
    main()
