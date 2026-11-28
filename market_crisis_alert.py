# -*- coding: utf-8 -*-
"""
股票池广度危机预警：覆盖「沪深300>年线 → 满仓」的盲区。

硬规则（任一条可触发，多条叠加升级）：
- MASS_DUMP：当日跌幅 ≤ -8% 家数 ≥ 20
- BREADTH_COLLAPSE：上涨家数占比 < 15%
- LIMITDOWN_WAVE：近跌停（≤ -9.5%）家数 ≥ 15
- POOL_5D_CRASH：池均 5 日收益 < -8%   ← 2026-09-05 已停用，见 POOL_5D_CRASH_ENABLED

级别：
- DEFCON1（极端）：(MASS_DUMP∧BREADTH) 或 近跌停≥40 或 池均日收益<-7%
- DEFCON2（高危）：触发 ≥2 条规则
- DEFCON3（警戒）：触发 1 条规则
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from universe import STOCK_NAME_MAP

ROOT = Path(__file__).resolve().parent
PRICE_PATH = ROOT / "data" / "input_data.csv"
CRISIS_JSON = ROOT / "output" / "market_crisis_alert.json"
CRISIS_MD = ROOT / "output" / "market_crisis_ops_playbook.md"

MASS_DUMP_MIN = 20
BREADTH_UP_MAX = 0.15
LIMITDOWN_MIN = 15
POOL_5D_CRASH = -0.08
# POOL_5D_CRASH 已停用（2026-09-05，defcon_audit.py 全样本审计）：
#   触发后池内 T+4 收益 +2.81%，未触发日仅 +0.49% —— 差 +2.32%，
#   是四条规则里唯一显著反向的（其余三条至少在方向上不矛盾）。
#   它把「过去 5 天跌超 8%」当成风险，但数据说这是**超跌反弹前奏**，
#   与本项目已验证的「超跌反转 alpha」（MEMORY §4.3）直接自相矛盾——
#   系统一边把超跌当买入信号、一边把它当停手理由，两套逻辑打架。
#   停用后年化释放约 +2.9%（500 天重放 + 1132 天全样本一致）。
#   回滚：改回 True 即可，其余规则不受影响。
POOL_5D_CRASH_ENABLED = False
EXTREME_MEAN_DAY = -0.07
EXTREME_LIMITDOWN = 40

EXPOSURE_CAP = {
    "DEFCON1": 0.30,
    "DEFCON2": 0.45,
    "DEFCON3": 0.55,
    "OK": 1.00,
}


@dataclass
class CrisisSnapshot:
    trade_date: str
    level: str  # OK | DEFCON3 | DEFCON2 | DEFCON1
    active: bool
    flags: list[str] = field(default_factory=list)
    pool_n: int = 0
    mean_ret_1d: float | None = None
    median_ret_1d: float | None = None
    up_ratio: float | None = None
    n_le_neg5: int = 0
    n_le_neg8: int = 0
    n_near_limit_down: int = 0
    pool_ret_5d: float | None = None
    pool_ret_10d: float | None = None
    streak_days: int = 0
    exposure_cap: float = 1.0
    position_advice: str = "按年线择时"
    ops_stance: str = "正常"
    reasons: list[str] = field(default_factory=list)
    worst_names: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _pct_change_day(px: pd.DataFrame, as_of: pd.Timestamp) -> pd.DataFrame:
    df = px.sort_values(["ts_code", "trade_date"]).copy()
    df["ret_1d"] = df.groupby("ts_code")["close"].pct_change()
    df["ret_5d"] = df.groupby("ts_code")["close"].pct_change(5)
    df["ret_10d"] = df.groupby("ts_code")["close"].pct_change(10)
    return df[df["trade_date"] == as_of].copy()


def _level_from_flags(
    flags: list[str],
    *,
    mean_ret: float | None,
    n_ld: int,
) -> str:
    if not flags:
        return "OK"
    extreme = (
        ("MASS_DUMP" in flags and "BREADTH_COLLAPSE" in flags)
        or n_ld >= EXTREME_LIMITDOWN
        or (mean_ret is not None and mean_ret <= EXTREME_MEAN_DAY)
    )
    if extreme:
        return "DEFCON1"
    if len(flags) >= 2:
        return "DEFCON2"
    return "DEFCON3"


def _streak_count(px: pd.DataFrame, as_of: pd.Timestamp) -> int:
    dates = sorted(d for d in px["trade_date"].unique() if d <= as_of)
    streak = 0
    for d in reversed(dates):
        snap = detect_market_crisis(px, as_of=d, compute_streak=False)
        if snap.active:
            streak += 1
        else:
            break
    return streak


def detect_market_crisis(
    prices: pd.DataFrame | None = None,
    *,
    as_of: pd.Timestamp | str | None = None,
    compute_streak: bool = True,
) -> CrisisSnapshot:
    if prices is None:
        if not PRICE_PATH.exists():
            return CrisisSnapshot(
                trade_date="—",
                level="OK",
                active=False,
                reasons=["无行情文件"],
            )
        prices = pd.read_csv(PRICE_PATH, parse_dates=["trade_date"])

    px = prices.copy()
    px["trade_date"] = pd.to_datetime(px["trade_date"])
    as_of_ts = px["trade_date"].max() if as_of is None else pd.to_datetime(as_of)

    day = _pct_change_day(px, as_of_ts)
    if day.empty or day["ret_1d"].isna().all():
        return CrisisSnapshot(
            trade_date=as_of_ts.strftime("%Y-%m-%d"),
            level="OK",
            active=False,
            reasons=["当日无有效涨跌幅"],
        )

    r1 = day["ret_1d"].dropna()
    pool_n = int(len(r1))
    mean_ret = float(r1.mean()) if len(r1) else None
    med_ret = float(r1.median()) if len(r1) else None
    up_ratio = float((r1 > 0).mean()) if len(r1) else None
    n_neg5 = int((r1 <= -0.05).sum())
    n_neg8 = int((r1 <= -0.08).sum())
    n_ld = int((r1 <= -0.095).sum())
    r5 = day["ret_5d"].dropna()
    r10 = day["ret_10d"].dropna()
    pool_5d = float(r5.mean()) if len(r5) else None
    pool_10d = float(r10.mean()) if len(r10) else None

    flags: list[str] = []
    reasons: list[str] = []
    if n_neg8 >= MASS_DUMP_MIN:
        flags.append("MASS_DUMP")
        reasons.append(f"跌幅≤-8% 达 {n_neg8} 只（阈值{MASS_DUMP_MIN}）")
    if up_ratio is not None and up_ratio < BREADTH_UP_MAX:
        flags.append("BREADTH_COLLAPSE")
        reasons.append(f"上涨家数仅 {up_ratio:.1%}（阈值{BREADTH_UP_MAX:.0%}）")
    if n_ld >= LIMITDOWN_MIN:
        flags.append("LIMITDOWN_WAVE")
        reasons.append(f"近跌停 {n_ld} 只（阈值{LIMITDOWN_MIN}）")
    if (POOL_5D_CRASH_ENABLED and pool_5d is not None
            and pool_5d < POOL_5D_CRASH):
        flags.append("POOL_5D_CRASH")
        reasons.append(f"池均5日 {pool_5d:.1%}（阈值{POOL_5D_CRASH:.0%}）")

    level = _level_from_flags(flags, mean_ret=mean_ret, n_ld=n_ld)
    active = level != "OK"
    cap = EXPOSURE_CAP[level]

    if level == "DEFCON1":
        advice = f"危机降仓：目标总仓 ≤{cap:.0%}；禁止新开/加仓；优先砍弱分与跌停潮品种"
        stance = "危机防守 · 先活下来"
    elif level == "DEFCON2":
        advice = f"高危控仓：目标总仓 ≤{cap:.0%}；禁止新开；只减不加"
        stance = "高危控仓 · 停止进攻"
    elif level == "DEFCON3":
        advice = f"警戒降杠杆：目标总仓 ≤{cap:.0%}；暂停加仓，观察广度企稳"
        stance = "警戒 · 少动多看"
    else:
        advice = "按年线择时与 V3 指引"
        stance = "正常"

    worst = (
        day.nsmallest(8, "ret_1d")[["ts_code", "ret_1d"]]
        .dropna()
        .assign(
            label=lambda x: x.apply(
                lambda r: f"{STOCK_NAME_MAP.get(r['ts_code'], r['ts_code'])}"
                f"({r['ret_1d']*100:.1f}%)",
                axis=1,
            )
        )["label"]
        .tolist()
    )

    streak = _streak_count(px, as_of_ts) if active and compute_streak else 0

    return CrisisSnapshot(
        trade_date=as_of_ts.strftime("%Y-%m-%d"),
        level=level,
        active=active,
        flags=flags,
        pool_n=pool_n,
        mean_ret_1d=mean_ret,
        median_ret_1d=med_ret,
        up_ratio=up_ratio,
        n_le_neg5=n_neg5,
        n_le_neg8=n_neg8,
        n_near_limit_down=n_ld,
        pool_ret_5d=pool_5d,
        pool_ret_10d=pool_10d,
        streak_days=streak,
        exposure_cap=cap,
        position_advice=advice,
        ops_stance=stance,
        reasons=reasons,
        worst_names=worst,
    )


def apply_crisis_to_timing(timing: dict, crisis: CrisisSnapshot) -> dict:
    out = dict(timing)
    if not crisis.active:
        out["crisis_level"] = "OK"
        out["crisis_section"] = ""
        return out

    annual = out.get("timing_verdict", "—")
    out["position_advice"] = crisis.position_advice
    out["timing_note"] = (
        f"> **{crisis.level} 广度危机**（覆盖年线「{annual}」满仓指令）。"
        f" 连续危机日：{crisis.streak_days}。"
        f" 规则：{', '.join(crisis.flags) or '—'}。"
        "\n>\n"
        "> **操作铁律**：不抄底、不摊平、不新开科技主线；先把总仓压到上限内，"
        "等上涨家数回升、跌停潮消退后再谈反攻。"
    )
    out["crisis_level"] = crisis.level
    out["crisis_active"] = True
    out["crisis_exposure_cap"] = crisis.exposure_cap
    return out


def format_crisis_recap_section(crisis: CrisisSnapshot) -> str:
    if not crisis.active:
        return (
            "## 市场危机预警（广度）\n\n"
            f"> 数据日 {crisis.trade_date}：未触发 DEFCON。"
            " 年线择时可正常参考。\n"
        )

    mean_s = f"{crisis.mean_ret_1d*100:+.2f}%" if crisis.mean_ret_1d is not None else "—"
    med_s = f"{crisis.median_ret_1d*100:+.2f}%" if crisis.median_ret_1d is not None else "—"
    up_s = f"{crisis.up_ratio*100:.1f}%" if crisis.up_ratio is not None else "—"
    r5_s = f"{crisis.pool_ret_5d*100:+.2f}%" if crisis.pool_ret_5d is not None else "—"
    r10_s = f"{crisis.pool_ret_10d*100:+.2f}%" if crisis.pool_ret_10d is not None else "—"

    lines = [
        "## 市场危机预警（广度 · 覆盖年线满仓）",
        "",
        f"> **{crisis.level} · {crisis.ops_stance}** ｜ 数据日 **{crisis.trade_date}** ｜ "
        f"连续危机 **{crisis.streak_days}** 日",
        "",
        "| 指标 | 数值 |",
        "|------|------|",
        f"| 级别 | **{crisis.level}** |",
        f"| 仓位上限 | **≤{crisis.exposure_cap:.0%}** |",
        f"| 池均/中位日收益 | {mean_s} / {med_s} |",
        f"| 上涨家数占比 | {up_s}（{crisis.pool_n} 只） |",
        f"| ≤-5% / ≤-8% / 近跌停 | {crisis.n_le_neg5} / {crisis.n_le_neg8} / {crisis.n_near_limit_down} |",
        f"| 池均5日 / 10日 | {r5_s} / {r10_s} |",
        f"| 触发规则 | {', '.join(crisis.flags)} |",
        "",
        "### 为何报警",
        "",
    ]
    for r in crisis.reasons:
        lines.append(f"- {r}")
    lines += [
        "",
        "### 操作策略（心态崩了就按清单做）",
        "",
        "1. **今晚/明早只做一件事：降总仓到上限内**，不是预测底。",
        "2. **禁止**：新开仓、加仓、摊平、用「反弹必来」对抗跌停潮。",
        "3. **优先减**：存储/高位设备弱分、已破成本且连续大阴的票。",
        "4. **可留底仓**：真正核心且未连续跌停的票，但单票也要瘦身。",
        "5. **重开条件（需同时满足）**：上涨家数回升至 ≥30%；近跌停 <10；"
        "池均日收益 > -3%；危机级别降至 OK 或仅 DEFCON3 且广度改善。",
        "",
        f"**仓位指令**：{crisis.position_advice}",
        "",
    ]
    if crisis.worst_names:
        lines.append("当日最弱（池内）：" + "、".join(crisis.worst_names))
        lines.append("")
    return "\n".join(lines)


def format_crisis_ops_playbook(
    crisis: CrisisSnapshot,
    *,
    holdings_rows: list[dict] | None = None,
) -> str:
    lines = [
        f"# 危机操作手册 · {crisis.trade_date}",
        "",
        f"**级别：{crisis.level}** ｜ {crisis.ops_stance} ｜ 目标总仓 **≤{crisis.exposure_cap:.0%}**",
        "",
    ]
    if not crisis.active:
        lines += ["今日未触发广度危机，按常规定位与 V3 指引即可。", ""]
        return "\n".join(lines)

    lines += [
        "## 心态（先读再下单）",
        "",
        "- 这不是「你判断错了」，是**拥挤主线流动性踩踏**；系统年线择时本来就管不住这种日子。",
        "- 目标从「赚回来」改成「**活着等到广度修复**」。少即是多。",
        "- 每天只执行清单，不盘中情绪加仓。",
        "",
        "## 今日动作优先级",
        "",
        "| 优先级 | 动作 | 说明 |",
        "|--------|------|------|",
        f"| P0 | 总仓压到 ≤{crisis.exposure_cap:.0%} | 先卖流动性好的弱票 |",
        "| P0 | 停止一切新开/加仓 | 含医药反抽也不追 |",
        "| P1 | 砍连续大阴 + 弱分 | 存储/高波动设备优先 |",
        "| P2 | 核心票最多留底仓 | 不摊平 |",
        "| P3 | 记录止损价 | 跌破则次日再砍，不纠结 |",
        "",
    ]
    if holdings_rows:
        lines += ["## 持仓处置建议（危机模式）", ""]
        lines.append("| 代码 | 名称 | 今日涨跌 | 浮盈 | 建议 |")
        lines.append("|------|------|----------|------|------|")
        for r in holdings_rows:
            lines.append(
                f"| {r.get('ts_code','')} | {r.get('name','')} | "
                f"{r.get('pct_s','—')} | {r.get('pnl_s','—')} | {r.get('action','—')} |"
            )
        lines.append("")
    lines += [
        "## 什么时候才能重新进攻",
        "",
        "- 危机级别回到 OK，或仅剩 DEFCON3 且上涨家数 ≥30%",
        "- 近跌停潮消退（近跌停 <10）",
        "- 再谈加回东山/天孚等核心，且分批，单日不加满",
        "",
    ]
    return "\n".join(lines)


def suggest_holding_crisis_action(
    *,
    pct_1d: float | None,
    pnl_pct: float | None,
    score_v3: float | None,
    name: str = "",
) -> str:
    weak_score = score_v3 is not None and score_v3 < 0.40
    crash = pct_1d is not None and pct_1d <= -0.08
    near_ld = pct_1d is not None and pct_1d <= -0.095
    underwater = pnl_pct is not None and pnl_pct < 0

    if near_ld or (crash and weak_score):
        return "优先减仓/清仓（弱+暴跌）"
    if crash and underwater:
        return "减仓止损，不摊平"
    if crash:
        return "减仓瘦身，留最多底仓"
    if weak_score:
        return "弱分观察，反弹减"
    if "存储" in (name or "") or "佰维" in (name or ""):
        return "存储主抛压，优先减"
    return "可留底仓，不加"


def save_crisis_outputs(
    crisis: CrisisSnapshot,
    *,
    holdings_rows: list[dict] | None = None,
) -> tuple[Path, Path]:
    CRISIS_JSON.parent.mkdir(parents=True, exist_ok=True)
    CRISIS_JSON.write_text(
        json.dumps(crisis.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    playbook = format_crisis_ops_playbook(crisis, holdings_rows=holdings_rows)
    CRISIS_MD.write_text(playbook, encoding="utf-8")
    return CRISIS_JSON, CRISIS_MD


def load_latest_crisis() -> CrisisSnapshot | None:
    if not CRISIS_JSON.exists():
        return None
    raw = json.loads(CRISIS_JSON.read_text(encoding="utf-8"))
    keys = CrisisSnapshot.__dataclass_fields__
    return CrisisSnapshot(**{k: raw[k] for k in keys if k in raw})


if __name__ == "__main__":
    snap = detect_market_crisis()
    print(json.dumps(snap.to_dict(), ensure_ascii=False, indent=2))
    path_j, path_m = save_crisis_outputs(snap)
    print("wrote", path_j, path_m)
