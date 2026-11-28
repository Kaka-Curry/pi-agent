# -*- coding: utf-8 -*-
"""
推荐记忆：基于 Top10 推荐日志与周度因子反馈，统计近期胜率并输出可执行调整项。

胜率持续偏弱时自动写入 score_v2 分项权重；并调整卫星仓阈值与持仓纪律。
运行：python feedback/reco_memory.py（daily_core 每日自动调用）
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring_config import V2_WEIGHT_BY_STANCE, V2_WEIGHT_DEFAULTS

from feedback.factor_feedback_engine import (
    RECO_LOG_CSV,
    WEEKLY_WINDOW_DAYS,
    attach_forward_returns,
    build_weekly_factor_feedback,
    load_reco_logs,
    load_weekly_feedback,
    _load_prices,
    _mean_ret_3d_all,
    _window_sample,
    DIRECTION_CN,
    CONFIDENCE_CN,
)

OUTPUT_DIR = ROOT / "output"
MEMORY_JSON = OUTPUT_DIR / "reco_memory.json"
MEMORY_MD = OUTPUT_DIR / "reco_memory_report.md"
SCORE_WEIGHTS_JSON = OUTPUT_DIR / "score_v2_weights.json"
# 权重历史存档：score_v2 权重是**时变外部状态**，回测历史日期时读的是「今天」
# 的文件 → 500 天重放的每个历史日都在用未来的权重（前视）。实测 2026-05/06
# 回测 Top10 与当时真实推荐 Jaccard=0.0（一只都不重合），08 月后才收敛。
# 历史权重已无从找回，但从今天起逐次存档，让未来的回测可复现。
WEIGHTS_HISTORY_CSV = ROOT / "data" / "score_v2_weights_history.csv"

DEFAULT_SATELLITE_SCORE_Q = 0.30
DEFAULT_SATELLITE_TREND_Q = 0.30

# ⚠️ 下列两个是**旧口径阈值，2026-09-05 起不再用于 stance 判定**，仅为兼容保留：
#   hit_3d 是「3日收益>3% 或 5日内最高涨>5%」的**达标率**，不是胜率。
#   拿它跟 0.45/0.58 的胜率阈值比 = 口径错配 → 达标率天然低（全样本 14.7%），
#   **几乎必然判 defensive**，且反弹期会给出反向错误信号。
WIN_RATE_DEFENSIVE = 0.45
WIN_RATE_AGGRESSIVE = 0.58
MEAN_RET_3D_DEFENSIVE = -0.005

# ✅ 新口径阈值（2026-09-05）：基于**池内超额**（§3.5 铁律：只有池内超额可作决策依据）。
# 一律**绝对经济阈值**，不用全样本分位数（分位数 = 前视，铁律 2）。
# 口径：T+1 开盘买 → 持有 3 个交易日收盘卖，基准 = 池内其余（严格排除自身）。
EXCESS_3D_DEFENSIVE = -0.005    # 3 日跑输池内 0.5pp → 防守
EXCESS_3D_AGGRESSIVE = 0.005    # 3 日跑赢池内 0.5pp → 积极
EXCESS_WIN_DEFENSIVE = 0.40     # 超额胜率 < 40%
EXCESS_WIN_AGGRESSIVE = 0.55    # 超额胜率 ≥ 55%

STANCE_CN = {
    # 措辞 2026-09-05 修正：判据是**池内超额**，不是"胜率"
    "defensive": "防守（近期推荐跑输池内）",
    "neutral": "中性",
    "aggressive": "积极（近期推荐跑赢池内）",
}


def _hit_rate(series: pd.Series) -> float | None:
    s = pd.to_numeric(series, errors="coerce").dropna()
    if s.empty:
        return None
    return float(s.mean())


def summarize_reco_window(log: pd.DataFrame, window_days: int = WEEKLY_WINDOW_DAYS) -> dict:
    sample = _window_sample(log, window_days)
    if sample.empty:
        return {
            "window_days": window_days,
            "reco_dates": 0,
            "n_recommendations": 0,
            "n_with_ret_3d": 0,
            "hit_rate_1d": None,
            "hit_rate_3d": None,
            "hit_rate_5d": None,
            "mean_ret_1d": None,
            "mean_ret_3d": None,
            "mean_ret_5d": None,
            "window_start": None,
            "window_end": None,
        }

    sample = sample.copy()
    for c in ("ret_1d", "ret_3d", "ret_5d", "hit_1d", "hit_3d", "hit_5d"):
        if c in sample.columns:
            sample[c] = pd.to_numeric(sample[c], errors="coerce")

    dates = sorted(pd.to_datetime(sample["reco_date"]).dropna().unique())
    mean_ret_3d = _mean_ret_3d_all(sample)
    mean_ret_5d = None
    if "ret_5d" in sample.columns and sample["ret_5d"].notna().any():
        mean_ret_5d = float(sample["ret_5d"].mean())

    # ---- 新口径：池内超额（决策只认这个）----
    mean_excess_3d = None
    excess_win_rate_3d = None
    if "excess_3d" in sample.columns:
        ex = pd.to_numeric(sample["excess_3d"], errors="coerce").dropna()
        if not ex.empty:
            mean_excess_3d = float(ex.mean())
    if "win_excess_3d" in sample.columns:
        wx = pd.to_numeric(sample["win_excess_3d"], errors="coerce").dropna()
        if not wx.empty:
            excess_win_rate_3d = float(wx.mean())
    # 真胜率（>0），与旧 hit_rate_3d（达标率 >3%）区分开
    win_rate_3d = None
    if "win_3d" in sample.columns:
        w3 = pd.to_numeric(sample["win_3d"], errors="coerce").dropna()
        if not w3.empty:
            win_rate_3d = float(w3.mean())

    return {
        "window_days": window_days,
        "reco_dates": len(dates),
        "n_recommendations": len(sample),
        "n_with_ret_3d": int(sample["ret_3d"].notna().sum()) if "ret_3d" in sample.columns else 0,
        "hit_rate_1d": _hit_rate(sample["hit_1d"]) if "hit_1d" in sample.columns else None,
        # ⚠️ 这是**达标率**（>3%），不是胜率。仅作展示，禁止用于 stance 判定。
        "hit_rate_3d": _hit_rate(sample["hit_3d"]) if "hit_3d" in sample.columns else None,
        "hit_rate_5d": _hit_rate(sample["hit_5d"]) if "hit_5d" in sample.columns else None,
        "mean_ret_1d": float(sample["ret_1d"].mean()) if "ret_1d" in sample.columns and sample["ret_1d"].notna().any() else None,
        "mean_ret_3d": mean_ret_3d,
        "mean_ret_5d": mean_ret_5d,
        "mean_excess_3d": mean_excess_3d,
        "excess_win_rate_3d": excess_win_rate_3d,
        "win_rate_3d": win_rate_3d,
        "n_with_excess_3d": int(pd.to_numeric(sample["excess_3d"], errors="coerce").notna().sum())
        if "excess_3d" in sample.columns else 0,
        "window_start": pd.Timestamp(dates[0]).strftime("%Y-%m-%d") if dates else None,
        "window_end": pd.Timestamp(dates[-1]).strftime("%Y-%m-%d") if dates else None,
    }


def _stance_from_stats(stats: dict) -> str:
    """基于**池内超额**判档（2026-09-05 重写）。

    旧逻辑用 hit_rate_3d（达标率 >3%）去比 0.45/0.58 的**胜率**阈值 →
    口径错配，达标率天然低 → 几乎必然 defensive，且反弹期给反向信号。

    新逻辑只看两件事，都是**有基准**的：
      ① mean_excess_3d      —— 3 日平均跑赢/跑输池内多少
      ② excess_win_rate_3d  —— 跑赢池内的票占比
    新字段缺失时**返回 neutral 不瞎判**（空值兜底不能看起来正常，铁律 1）。
    """
    ex = stats.get("mean_excess_3d")
    wx = stats.get("excess_win_rate_3d")
    if ex is None and wx is None:
        # 铁律 1：兜底**必须留痕**。否则「缺数据」会被读成「表现中性」，
        # 与「真的中性」完全无法区分。
        print("  ⚠️ 池内超额字段缺失（mean_excess_3d / excess_win_rate_3d 均为 None）"
              "→ stance 退回 neutral（**非真实判断**，勿据此调仓）")
        return "neutral"
    if ex is not None and ex < EXCESS_3D_DEFENSIVE:
        return "defensive"
    if wx is not None and wx < EXCESS_WIN_DEFENSIVE:
        return "defensive"
    if ex is not None and ex >= EXCESS_3D_AGGRESSIVE:
        if wx is None or wx >= EXCESS_WIN_AGGRESSIVE:
            return "aggressive"
    return "neutral"


def _stance_reason(stance: str, stats: dict) -> str:
    """生成可读的 stance 触发原因（新口径：池内超额）。"""
    ex = stats.get("mean_excess_3d")
    wx = stats.get("excess_win_rate_3d")
    ex_str = f"{ex * 100:+.2f}%" if ex is not None else "N/A"
    wx_str = f"{wx * 100:.1f}%" if wx is not None else "N/A"
    n = stats.get("n_with_excess_3d")
    n_str = f"，样本 {n} 条" if n else ""
    if stance == "defensive":
        if ex is not None and ex < EXCESS_3D_DEFENSIVE:
            return (f"3日池内超额 {ex_str} < {EXCESS_3D_DEFENSIVE * 100:+.1f}% → "
                    f"defensive（超额胜率 {wx_str}{n_str}）")
        return (f"3日超额胜率 {wx_str} < {EXCESS_WIN_DEFENSIVE * 100:.0f}% → "
                f"defensive（超额 {ex_str}{n_str}）")
    if stance == "aggressive":
        return (f"3日池内超额 {ex_str} >= {EXCESS_3D_AGGRESSIVE * 100:+.1f}% 且 "
                f"超额胜率 {wx_str} >= {EXCESS_WIN_AGGRESSIVE * 100:.0f}% → aggressive{n_str}")
    return f"3日池内超额 {ex_str}，超额胜率 {wx_str} → neutral{n_str}"




def _weights_for_stance(stance: str) -> dict[str, float]:
    w = dict(V2_WEIGHT_BY_STANCE.get(stance, V2_WEIGHT_DEFAULTS))
    s = sum(w.values())
    if s > 0:
        w = {k: round(v / s, 4) for k, v in w.items()}
    return w


def save_score_v2_weights(stance: str, stats: dict) -> dict:
    weights = _weights_for_stance(stance)
    payload = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "stance": stance,
        "weights": weights,
        "reason": _stance_reason(stance, stats),
    }
    if SCORE_WEIGHTS_JSON.exists():
        try:
            prev = json.loads(SCORE_WEIGHTS_JSON.read_text(encoding="utf-8"))
            if isinstance(prev.get("cta"), dict):
                payload["cta"] = prev["cta"]
        except (OSError, json.JSONDecodeError):
            pass
    if "cta" not in payload:
        from scoring_config import CTA_BLEND_ENABLED, CTA_BLEND_WEIGHT, CTA_SHARPE_MIN_FOR_RANK

        payload["cta"] = {
            "enabled": CTA_BLEND_ENABLED,
            "blend_weight": CTA_BLEND_WEIGHT,
            "sharpe_min": CTA_SHARPE_MIN_FOR_RANK,
        }
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    SCORE_WEIGHTS_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"已写入: {SCORE_WEIGHTS_JSON} | weights={weights}")
    _append_weights_history(payload, stance, weights)
    return payload


def _append_weights_history(payload: dict, stance: str, weights: dict) -> None:
    """把本次权重追加进历史存档（失败只告警，绝不阻塞主流程）。"""
    try:
        row = {
            "updated_at": payload.get("updated_at", ""),
            "stance": stance,
            **{k: weights.get(k) for k in ("trend", "pullback", "vol", "ram")},
            "reason": str(payload.get("reason", ""))[:200],
        }
        WEIGHTS_HISTORY_CSV.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame([row]).to_csv(
            WEIGHTS_HISTORY_CSV, mode="a", index=False,
            header=not WEIGHTS_HISTORY_CSV.exists())
        print(f"权重已存档: {WEIGHTS_HISTORY_CSV}")
    except Exception as e:
        # 铁律 9：except 必须留痕。存档失败不阻塞选股，但必须看得见。
        print(f"⚠️ 权重历史存档失败（不阻塞主流程）：{type(e).__name__}: {e}")


def build_adjustments(stats: dict, weekly: pd.DataFrame) -> dict:
    stance = _stance_from_stats(stats)
    satellite_q = DEFAULT_SATELLITE_SCORE_Q
    satellite_trend_q = DEFAULT_SATELLITE_TREND_Q
    discipline_extras: list[str] = []
    factor_trust: list[str] = []
    factor_distrust: list[str] = []

    if stance == "defensive":
        satellite_q = min(0.50, DEFAULT_SATELLITE_SCORE_Q + 0.15)
        satellite_trend_q = min(0.45, DEFAULT_SATELLITE_TREND_Q + 0.10)
        new_position_gate = "strict"
        discipline_extras.extend(
            [
                "记忆系统：近窗口 Top10 推荐 3 日**跑输池内**，明日以减仓/持有为主，不开新卫星仓试错。",
                "记忆系统：仅当个股处于高/中分组且回踩区，才考虑极小仓试探；否则观望。",
            ]
        )
    elif stance == "aggressive":
        satellite_q = max(0.25, DEFAULT_SATELLITE_SCORE_Q - 0.05)
        new_position_gate = "normal"
        discipline_extras.append(
            "记忆系统：近窗口推荐表现尚可，卫星仓可按常规模块挑选，仍须遵守单票仓位上限。"
        )
    else:
        satellite_q = DEFAULT_SATELLITE_SCORE_Q + 0.05
        new_position_gate = "normal"
        discipline_extras.append(
            "记忆系统：近窗口推荐表现中性，卫星仓维持偏严初筛，新开仓以试探仓为主。"
        )

    if not weekly.empty and "direction_tag_recent" in weekly.columns:
        for _, row in weekly.iterrows():
            fac = str(row.get("factor_name", ""))
            tag = str(row.get("direction_tag_recent", ""))
            conf = str(row.get("confidence_tag", "low"))
            if not fac:
                continue
            if tag == "positive" and conf in ("high", "mid"):
                factor_trust.append(fac)
            elif tag == "negative" and conf in ("high", "mid"):
                factor_distrust.append(fac)

    if factor_distrust:
        discipline_extras.append(
            f"记忆系统：周度反馈显示近期失效因子 → {', '.join(factor_distrust)}；"
            "选股时降低对上述因子高分的信任。"
        )
    if factor_trust:
        discipline_extras.append(f"记忆系统：周度反馈有效因子 → {', '.join(factor_trust)}。")

    if stats.get("n_with_excess_3d", 0) < 15:
        discipline_extras.append(
            f"记忆系统：可统计 3 日**池内超额**的样本仅 {stats.get('n_with_excess_3d', 0)} 条，"
            "stance 置信度有限（<15 条时建议只作参考，不据此大改仓位）。"
        )

    score_weights = _weights_for_stance(stance)
    discipline_extras.append(
        "记忆系统：已按姿态调整 v2因子链权重（影响 score_v2_factor / v3 基底） → "
        f"trend={score_weights['trend']} pullback={score_weights['pullback']} "
        f"vol={score_weights['vol']} ram={score_weights['ram']}（见 output/score_v2_weights.json；"
        f"生产默认 pullback 为附加分，不进主得分）"
    )
    return {
        "stance": stance,
        "stance_label": STANCE_CN.get(stance, stance),
        "stance_reason": _stance_reason(stance, stats),
        "satellite_score_quantile_min": round(satellite_q, 3),
        "satellite_trend_quantile_min": round(satellite_trend_q, 3),
        "satellite_enabled": True,
        "new_position_gate": new_position_gate,
        "discipline_extras": discipline_extras,
        "factor_trust": factor_trust,
        "factor_distrust": factor_distrust,
        "score_v2_weights": score_weights,
        "thresholds": {
            # ⚠️ 旧阈值仅作存档（口径错配，已不参与判定）
            "hit_3d": 0.03,
            "hit_5d": 0.05,
            "win_rate_defensive": WIN_RATE_DEFENSIVE,
            "win_rate_aggressive": WIN_RATE_AGGRESSIVE,
            # ✅ 现行判定阈值（池内超额口径）
            "excess_3d_defensive": EXCESS_3D_DEFENSIVE,
            "excess_3d_aggressive": EXCESS_3D_AGGRESSIVE,
            "excess_win_defensive": EXCESS_WIN_DEFENSIVE,
            "excess_win_aggressive": EXCESS_WIN_AGGRESSIVE,
        },
    }


def build_memory_payload(
    log: pd.DataFrame | None = None,
    weekly: pd.DataFrame | None = None,
) -> dict:
    log = log if log is not None else load_reco_logs()
    # 旧条件只看 ret_3d 是否全空 —— 但持久化 log 里早就有了**旧口径**的 ret_3d，
    # 于是 attach 永远不触发，新增的 excess_3d / win_excess_3d 永远是空列
    # → stance 静默落到「缺数据 → neutral」的兜底上（铁律 1：兜底不能看起来正常）。
    # 新条件：**新字段缺失或全空**就必须重算。
    if not log.empty:
        has_excess = (
            "excess_3d" in log.columns
            and pd.to_numeric(log["excess_3d"], errors="coerce").notna().any()
        )
        missing = [c for c in ("ret_3d", "excess_3d", "win_excess_3d")
                   if c not in log.columns]
        if missing or not has_excess:
            log = attach_forward_returns(log, _load_prices())

    weekly = weekly if weekly is not None else load_weekly_feedback()
    if weekly.empty and not log.empty:
        weekly = build_weekly_factor_feedback(log, WEEKLY_WINDOW_DAYS)

    stats = summarize_reco_window(log, WEEKLY_WINDOW_DAYS)
    adjustments = build_adjustments(stats, weekly)
    save_score_v2_weights(adjustments.get("stance", "neutral"), stats)

    history: list[dict] = []
    if not log.empty and "reco_date" in log.columns:
        df = log.copy()
        df["reco_date"] = pd.to_datetime(df["reco_date"])
        for rd, g in df.groupby("reco_date"):
            history.append(
                {
                    "reco_date": rd.strftime("%Y-%m-%d"),
                    "n": len(g),
                    "hit_rate_3d": _hit_rate(g["hit_3d"]) if "hit_3d" in g.columns else None,
                    "mean_ret_3d": float(pd.to_numeric(g["ret_3d"], errors="coerce").mean())
                    if "ret_3d" in g.columns and g["ret_3d"].notna().any()
                    else None,
                }
            )
        history = history[-12:]

    return {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "reco_log_rows": len(log),
        "weekly_window": stats,
        "adjustments": adjustments,
        "reco_date_history": history,
        "weekly_factors": weekly.to_dict(orient="records") if not weekly.empty else [],
    }


def save_memory(payload: dict) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    MEMORY_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"已写入: {MEMORY_JSON}")


def load_memory() -> dict:
    if not MEMORY_JSON.exists():
        return {}
    try:
        return json.loads(MEMORY_JSON.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def format_recap_section(payload: dict | None = None) -> str:
    mem = payload if payload is not None else load_memory()
    if not mem:
        return "（推荐记忆尚未生成，请先运行 feedback/reco_memory.py）"

    stats = mem.get("weekly_window") or {}
    adj = mem.get("adjustments") or {}
    lines = [
        f"> 更新：{mem.get('updated_at', '—')} | 日志 **{mem.get('reco_log_rows', 0)}** 条",
        "",
        f"**近 {stats.get('window_days', WEEKLY_WINDOW_DAYS)} 个推荐日** "
        f"（{stats.get('window_start', '—')} ~ {stats.get('window_end', '—')}）",
        f"- 推荐条数：{stats.get('n_recommendations', 0)}（已回填 3 日收益 {stats.get('n_with_ret_3d', 0)} 条）",
    ]
    hr3 = stats.get("hit_rate_3d")
    m3 = stats.get("mean_ret_3d")
    ex3 = stats.get("mean_excess_3d")
    wx3 = stats.get("excess_win_rate_3d")
    wr3 = stats.get("win_rate_3d")
    # 决策口径（有基准）优先展示
    if ex3 is not None:
        lines.append(f"- **3 日池内超额**：{ex3 * 100:+.2f}%（决策依据，含 {stats.get('n_with_excess_3d', 0)} 条样本）")
    if wx3 is not None:
        lines.append(f"- **3 日超额胜率**（跑赢池内占比）：{wx3 * 100:.1f}%")
    if wr3 is not None:
        lines.append(f"- 3 日真胜率（收益>0 占比）：{wr3 * 100:.1f}%")
    if hr3 is not None:
        # 旧口径：这是达标率不是胜率，标签必须写对，否则会被当成胜率误读
        lines.append(f"- 3 日达标率（收益>3% 占比，**非胜率**，仅展示）：{hr3 * 100:.1f}%")
    if m3 is not None:
        lines.append(f"- 均 3 日绝对收益（**无基准**，仅展示）：{m3 * 100:.2f}%")
    lines.extend(
        [
            "",
            f"**系统姿态**：{adj.get('stance_label', adj.get('stance', '—'))}",
            f"- 卫星仓 score 分位下限：{adj.get('satellite_score_quantile_min', DEFAULT_SATELLITE_SCORE_Q)}",
            f"- 新开仓门槛：{adj.get('new_position_gate', 'normal')}",
            f"- **v2因子链权重（→ score_v2_factor → v3）**：trend={adj.get('score_v2_weights', {}).get('trend')} pullback={adj.get('score_v2_weights', {}).get('pullback')} vol={adj.get('score_v2_weights', {}).get('vol')} ram={adj.get('score_v2_weights', {}).get('ram')}",
            "",
            "详情：`output/reco_memory.json`、`output/reco_memory_report.md`",
        ]
    )
    for extra in adj.get("discipline_extras") or []:
        lines.append(f"- {extra}")
    return "\n".join(lines)


def format_report_md(payload: dict) -> str:
    stats = payload.get("weekly_window") or {}
    adj = payload.get("adjustments") or {}
    lines = [
        "# 推荐记忆周报",
        "",
        f"> 生成时间：{payload.get('updated_at', '—')}",
        "",
        "## 近窗口 Top10 表现",
        "",
        f"- 推荐日数：{stats.get('reco_dates', 0)}",
        f"- 推荐条数：{stats.get('n_recommendations', 0)}",
    ]
    # 决策口径（有基准）在前，旧口径（无基准/达标率）在后且标签写清楚
    for key, label in [
        ("mean_excess_3d", "3日池内超额（决策依据）"),
        ("excess_win_rate_3d", "3日超额胜率"),
        ("win_rate_3d", "3日真胜率（收益>0）"),
        ("hit_rate_3d", "3日达标率（收益>3%，非胜率，仅展示）"),
        ("mean_ret_3d", "均3日绝对收益（无基准，仅展示）"),
    ]:
        v = stats.get(key)
        if v is not None:
            # 只有非负且是带符号量才补 +，否则会打出 "+-4.56%" 这种鬼东西
            sign = "+" if (v >= 0 and key in ("mean_excess_3d", "mean_ret_3d")) else ""
            lines.append(f"- {label}：{sign}{v * 100:.2f}%")

    lines.extend(["", "## 自动调整", "", f"- 姿态：**{adj.get('stance_label', '—')}**"])
    lines.append(f"- 卫星 score 分位：{adj.get('satellite_score_quantile_min')}")
    sw = adj.get("score_v2_weights") or {}
    lines.append(f"- v2因子链权重（→ v3）：trend={sw.get('trend')} pullback={sw.get('pullback')} vol={sw.get('vol')} ram={sw.get('ram')}")
    lines.append(f"- 新开仓门槛：{adj.get('new_position_gate')}")
    lines.append("")
    lines.append("## 纪律补充")
    for x in adj.get("discipline_extras") or []:
        lines.append(f"- {x}")

    hist = payload.get("reco_date_history") or []
    if hist:
        lines.extend(["", "## 按推荐日", ""])
        for row in hist:
            hr = row.get("hit_rate_3d")
            mr = row.get("mean_ret_3d")
            hr_s = f"{hr * 100:.1f}%" if hr is not None else "—"
            mr_s = f"{mr * 100:.2f}%" if mr is not None else "—"
            lines.append(
                f"- {row.get('reco_date')}: {row.get('n')} 条 | 3日胜率 {hr_s} | 均收益 {mr_s}"
            )

    return "\n".join(lines)


def update_reco_memory() -> dict:
    payload = build_memory_payload()
    save_memory(payload)
    MEMORY_MD.write_text(format_report_md(payload), encoding="utf-8")
    print(f"已写入: {MEMORY_MD}")
    adj = payload.get("adjustments") or {}
    print(f"姿态: {adj.get('stance_label')} | 卫星分位≥{adj.get('satellite_score_quantile_min')}")
    return payload


def main() -> None:
    print("reco_memory.py")
    if not RECO_LOG_CSV.exists():
        print(f"warning: 无 {RECO_LOG_CSV}，请先运行 factor_feedback_engine.py")
    update_reco_memory()


if __name__ == "__main__":
    main()
