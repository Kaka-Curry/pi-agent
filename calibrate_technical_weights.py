# -*- coding: utf-8 -*-
"""
技术面指标有效性回溯 → 调权 → 持仓最终决策。

- 复用 output/technicals/technicals_*.csv 日快照（不重算全历史）
- 用 T+1 / T+5 / T+10 方向命中率 + 符号收益 校准子指标权重
- 不改 PRIMARY score_v3 数学权重；仅服务看板 TV 汇总 / 持仓融合
- 输出：
  output/technicals/indicator_weights.json
  output/technicals/indicator_effectiveness.csv
  output/technicals/weight_calibration_report.md
  output/technicals/holdings_weighted_decisions.csv
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
for _p in (str(ROOT), str(WEB)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from technicals_recap import SUB_INDICATORS, TECH_OUTPUT_DIR  # noqa: E402
from universe import CANDIDATE_TS_CODES, STOCK_NAME_MAP  # noqa: E402

INPUT_CSV = ROOT / "data" / "input_data.csv"
WEIGHTS_PATH = TECH_OUTPUT_DIR / "indicator_weights.json"
EFFECT_CSV = TECH_OUTPUT_DIR / "indicator_effectiveness.csv"
REPORT_MD = TECH_OUTPUT_DIR / "weight_calibration_report.md"
HOLD_CSV = TECH_OUTPUT_DIR / "holdings_weighted_decisions.csv"

# CSV 短名 → TV IndicatorRow 全名（与 tradingview_technicals 一致）
SHORT_TO_FULL: dict[str, str] = {
    "RSI": "相对强弱指数 RSI(14)",
    "KDJ_K": "随机指标 %K(14,3,3)",
    "KDJ_D": "随机指标 %D(14,3,3)",
    "CCI": "顺势指标 CCI(20)",
    "ADX": "平均趋向指标 ADX(14)",
    "MACD": "MACD Level(12,26)",
    "MACD_Trend": "MACD 柱趋势",
    "AO": "动量震荡指标 AO",
    "Momentum": "动量指标 Momentum(10)",
    "StochRSI": "随机 RSI(3,3,14,14)",
    "WilliamsR": "威廉指标 %R(14)",
    "UO": "终极震荡指标 UO(7,14,28)",
    "OBV": "OBV 量价信号(20)",
    "Aroon": "阿隆指标 Aroon(25)",
    "BullBear": "牛熊力度 Bull Bear Power",
}

# 均线：快照 CSV 未逐列存，保留温和默认并随整体缩放
MA_DEFAULT_WEIGHTS: dict[str, float] = {
    "EMA(5)": 0.7,
    "SMA(5)": 0.7,
    "EMA(10)": 0.9,
    "SMA(10)": 0.9,
    "EMA(20)": 1.2,
    "SMA(20)": 1.1,
    "EMA(30)": 1.1,
    "SMA(30)": 1.0,
    "EMA(60)": 1.4,
    "SMA(60)": 1.2,
    "EMA(120)": 0.9,
    "SMA(120)": 0.8,
    "EMA(200)": 0.8,
    "SMA(200)": 0.7,
}

WEIGHT_MIN = 0.35
WEIGHT_MAX = 2.0
WEIGHT_BASE = 1.0
# 系统目标 5–10d：权重只看这两个 horizon（T+1 仅写入报告，不进调权）
BLEND_W = {"5d": 0.55, "10d": 0.45}
MIN_SIGNALS = 80
GAP_PENALTY_START = 0.12  # |acc_5d - acc_10d| 超过后开始惩罚（防短线动量）
GAP_PENALTY_SCALE = 0.6


def _ymd_to_iso(s: str) -> str:
    s = str(s).replace("-", "")
    if len(s) == 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return str(s)[:10]


def _sig_dir(action: Any) -> int:
    a = str(action or "").strip().lower()
    if a in ("buy", "买入"):
        return 1
    if a in ("sell", "卖出"):
        return -1
    return 0


def _load_prices() -> pd.DataFrame:
    df = pd.read_csv(INPUT_CSV, parse_dates=["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)
    df = df[df["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    df = df.sort_values(["ts_code", "trade_date"])
    return df


def _attach_forward(px: pd.DataFrame) -> pd.DataFrame:
    g = px.groupby("ts_code", group_keys=False)
    out = px.copy()
    for h in (1, 5, 10):
        out[f"fwd_{h}d"] = g["close"].shift(-h) / out["close"] - 1.0
    return out


def _hit(direction: int, ret: float) -> bool | None:
    if direction == 0 or ret is None or (isinstance(ret, float) and not np.isfinite(ret)):
        return None
    if direction > 0:
        return bool(ret > 0)
    return bool(ret < 0)


def _load_tech_snapshots() -> pd.DataFrame:
    files = sorted(TECH_OUTPUT_DIR.glob("technicals_????????.csv"))
    # 排除 validation
    files = [f for f in files if "validation" not in f.name]
    frames = []
    for f in files:
        key = f.stem.replace("technicals_", "")
        if len(key) != 8 or not key.isdigit():
            continue
        df = pd.read_csv(f)
        df["trade_date"] = _ymd_to_iso(key)
        frames.append(df)
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    out["ts_code"] = out["ts_code"].astype(str)
    out["trade_date"] = pd.to_datetime(out["trade_date"])
    return out


def evaluate_indicators(tech: pd.DataFrame, px_fwd: pd.DataFrame) -> pd.DataFrame:
    """逐子指标：1d/5d/10d 命中率、符号均值收益、样本数。"""
    merge = tech.merge(
        px_fwd[["ts_code", "trade_date", "fwd_1d", "fwd_5d", "fwd_10d"]],
        on=["ts_code", "trade_date"],
        how="inner",
    )
    rows = []
    for ind in SUB_INDICATORS:
        if ind not in merge.columns:
            continue
        dirs = merge[ind].map(_sig_dir)
        mask = dirs != 0
        sub = merge.loc[mask].copy()
        sub["_dir"] = dirs[mask]
        if sub.empty:
            continue
        rec: dict[str, Any] = {
            "indicator": ind,
            "full_name": SHORT_TO_FULL.get(ind, ind),
            "n_signals": int(len(sub)),
        }
        for h, col in ((1, "fwd_1d"), (5, "fwd_5d"), (10, "fwd_10d")):
            hits = []
            signed = []
            for d, r in zip(sub["_dir"], sub[col]):
                if r is None or (isinstance(r, float) and not np.isfinite(r)):
                    continue
                hflag = _hit(int(d), float(r))
                if hflag is None:
                    continue
                hits.append(1 if hflag else 0)
                signed.append(float(d) * float(r))
            n = len(hits)
            acc = float(np.mean(hits)) if n else np.nan
            mean_signed = float(np.mean(signed)) if signed else np.nan
            rec[f"n_{h}d"] = n
            rec[f"acc_{h}d"] = None if n < 30 else round(acc, 4)
            rec[f"signed_ret_{h}d"] = None if not signed else round(mean_signed, 5)
        rows.append(rec)
    return pd.DataFrame(rows)


def evaluate_overall(
    tech: pd.DataFrame,
    px_fwd: pd.DataFrame,
    weights_short: dict[str, float],
) -> dict[str, Any]:
    """对比等权汇总 vs 加权投票对 5d/10d 的命中率与符号收益。"""
    merge = tech.merge(
        px_fwd[["ts_code", "trade_date", "fwd_5d", "fwd_10d"]],
        on=["ts_code", "trade_date"],
        how="inner",
    )

    def overall_dir_from_rating(zh: Any) -> int:
        s = str(zh or "")
        if "买入" in s:
            return 1
        if "卖出" in s:
            return -1
        return 0

    def weighted_score(row: pd.Series) -> float:
        buy_w = sell_w = 0.0
        for ind in SUB_INDICATORS:
            if ind not in row.index:
                continue
            d = _sig_dir(row.get(ind))
            if d == 0:
                continue
            w = float(weights_short.get(ind, 1.0))
            if d > 0:
                buy_w += w
            else:
                sell_w += w
        total = buy_w + sell_w
        if total <= 0:
            return 0.0
        return (buy_w - sell_w) / total

    def weighted_dir(score: float) -> int:
        if score >= 0.20:
            return 1
        if score <= -0.20:
            return -1
        return 0

    eq_dirs = merge["overall_rating"].map(overall_dir_from_rating)
    scores = merge.apply(weighted_score, axis=1)
    wt_dirs = scores.map(weighted_dir)

    def pack(dirs: pd.Series, horizon: int) -> dict[str, float]:
        col = f"fwd_{horizon}d"
        hits = []
        signed = []
        for d, r in zip(dirs, merge[col]):
            if int(d) == 0:
                continue
            if r is None or (isinstance(r, float) and not np.isfinite(r)):
                continue
            hflag = _hit(int(d), float(r))
            if hflag is not None:
                hits.append(1 if hflag else 0)
                signed.append(float(d) * float(r))
        return {
            "n": len(hits),
            "acc": float(np.mean(hits)) if hits else float("nan"),
            "signed_ret": float(np.mean(signed)) if signed else float("nan"),
        }

    def pack_score(sc: pd.Series, horizon: int) -> dict[str, float]:
        """连续分：按日截面 Rank IC。"""
        col = f"fwd_{horizon}d"
        ics = []
        for _, g in merge.assign(_sc=sc).groupby("trade_date"):
            sub = g.dropna(subset=[col, "_sc"])
            if len(sub) < 20:
                continue
            if sub["_sc"].std() < 1e-9 or sub[col].std() < 1e-12:
                continue
            a = sub["_sc"].rank()
            b = sub[col].rank()
            if a.std() < 1e-9 or b.std() < 1e-12:
                continue
            ic = float(a.corr(b))
            if np.isfinite(ic):
                ics.append(ic)
        return {
            "n_days": len(ics),
            "rank_ic": float(np.mean(ics)) if ics else float("nan"),
        }

    # 等权连续分：buy=+1 sell=-1
    def equal_score(row: pd.Series) -> float:
        buy = sell = 0
        for ind in SUB_INDICATORS:
            if ind not in row.index:
                continue
            d = _sig_dir(row.get(ind))
            if d > 0:
                buy += 1
            elif d < 0:
                sell += 1
        total = buy + sell
        if total <= 0:
            return 0.0
        return (buy - sell) / total

    eq_scores = merge.apply(equal_score, axis=1)

    return {
        "equal_5d": pack(eq_dirs, 5),
        "equal_10d": pack(eq_dirs, 10),
        "weighted_5d": pack(wt_dirs, 5),
        "weighted_10d": pack(wt_dirs, 10),
        "equal_ic_5d": pack_score(eq_scores, 5),
        "equal_ic_10d": pack_score(eq_scores, 10),
        "weighted_ic_5d": pack_score(scores, 5),
        "weighted_ic_10d": pack_score(scores, 10),
    }


def accuracy_to_weight(acc: float | None, n: int) -> float:
    if acc is None or not np.isfinite(acc) or n < MIN_SIGNALS:
        return WEIGHT_BASE
    # 相对 50% 的超额 × 3，拉开强弱差距
    return float(np.clip(WEIGHT_BASE + (float(acc) - 0.5) * 3.0, WEIGHT_MIN, WEIGHT_MAX))


def derive_weights(effect: pd.DataFrame) -> tuple[dict[str, float], dict[str, float]]:
    """返回 (full_name→weight, short→weight)。优先 5–10d 稳健有效的指标。"""
    short_w: dict[str, float] = {}
    full_w: dict[str, float] = {}

    for _, r in effect.iterrows():
        ind = str(r["indicator"])
        acc5 = r.get("acc_5d")
        acc10 = r.get("acc_10d")
        n5 = int(r.get("n_5d") or 0)
        n10 = int(r.get("n_10d") or 0)

        parts = []
        if acc5 is not None and np.isfinite(acc5) and n5 >= 30:
            parts.append((float(acc5), BLEND_W["5d"], n5))
        if acc10 is not None and np.isfinite(acc10) and n10 >= 30:
            parts.append((float(acc10), BLEND_W["10d"], n10))

        if not parts:
            w = WEIGHT_BASE
            blended_acc = None
        else:
            tw = sum(p[1] for p in parts)
            blended_acc = sum(p[0] * p[1] / tw for p in parts)
            # 5d/10d 背离大 → 降权（典型：MACD 短强长弱）
            if (
                acc5 is not None
                and acc10 is not None
                and np.isfinite(acc5)
                and np.isfinite(acc10)
                and n5 >= MIN_SIGNALS
                and n10 >= 50
            ):
                gap = abs(float(acc5) - float(acc10))
                if gap > GAP_PENALTY_START:
                    blended_acc -= GAP_PENALTY_SCALE * (gap - GAP_PENALTY_START)
            n_max = max(p[2] for p in parts)
            w = accuracy_to_weight(blended_acc, n_max)

        # 双 horizon 都弱：压到地板附近
        if (
            acc5 is not None
            and acc10 is not None
            and np.isfinite(acc5)
            and np.isfinite(acc10)
            and float(acc5) < 0.48
            and float(acc10) < 0.48
            and n5 >= MIN_SIGNALS
        ):
            w = min(w, 0.55)

        # 双 horizon 都稳（≥52%）：抬权
        if (
            acc5 is not None
            and acc10 is not None
            and np.isfinite(acc5)
            and np.isfinite(acc10)
            and float(acc5) >= 0.52
            and float(acc10) >= 0.52
            and n5 >= MIN_SIGNALS
        ):
            w = max(w, 1.35)

        short_w[ind] = round(float(w), 3)
        full = SHORT_TO_FULL.get(ind, ind)
        full_w[full] = round(float(w), 3)

    for k, v in MA_DEFAULT_WEIGHTS.items():
        full_w.setdefault(k, float(v))

    return full_w, short_w


def save_weights(full_w: dict[str, float], meta: dict[str, Any]) -> None:
    TECH_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": "tv_weights_v1",
        "horizon_blend": BLEND_W,
        "note": "看板 TV 汇总用；不改 PRIMARY score_v3 数学权重",
        "weights": full_w,
        "meta": meta,
    }
    WEIGHTS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_calibrated_weights() -> dict[str, float]:
    if not WEIGHTS_PATH.exists():
        return {}
    data = json.loads(WEIGHTS_PATH.read_text(encoding="utf-8"))
    return {str(k): float(v) for k, v in (data.get("weights") or {}).items()}


def apply_to_holdings(full_w: dict[str, float]) -> pd.DataFrame:
    """对当前持仓：等权 vs 加权 TV + 融合决策。"""
    from holdings_cockpit import (
        _fuse_decision,
        _parse_allow_add,
        _tv_snapshot,
        build_holdings_cockpit,
    )
    from tradingview_technicals import apply_indicator_weights

    # 先拿危机/soft 与 V3 建议（build 内部会算等权 TV；我们覆盖加权）
    data = build_holdings_cockpit()
    soft_active = bool(data.get("soft_active"))
    crisis_active = bool(data.get("crisis_active"))
    rows_out = []

    for code, detail in data["detail_map"].items():
        h = detail["holding"]
        adv = detail["advice"]
        tv_eq = detail["tv"]
        report = (tv_eq or {}).get("report")
        if report is None:
            # 重算
            tv_eq = _tv_snapshot(code)
            report = tv_eq.get("report")

        if report is not None and full_w:
            wr = apply_indicator_weights(report, full_w)
            tv_key_w = wr.overall.rating_key
            tv_zh_w = wr.overall.rating_zh
            buy_w, neu_w, sell_w = wr.overall.buy, wr.overall.neutral, wr.overall.sell
        else:
            tv_key_w = str(tv_eq.get("tv_key") or "neutral")
            tv_zh_w = str(tv_eq.get("tv_rating") or "—")
            buy_w = tv_eq.get("tv_buy", 0)
            neu_w = tv_eq.get("tv_neutral", 0)
            sell_w = tv_eq.get("tv_sell", 0)

        decision, why = _fuse_decision(
            held_action=str(adv.get("held_action") or ""),
            v3_action=str(adv.get("v3_action") or ""),
            status=str(adv.get("status") or ""),
            allow_add=_parse_allow_add(adv.get("allow_add")),
            tv_key=tv_key_w,
            soft_active=soft_active,
            crisis_active=crisis_active,
        )
        rows_out.append(
            {
                "代码": code,
                "名称": h.get("name") or STOCK_NAME_MAP.get(code, ""),
                "股数": int(h.get("shares") or 0),
                "技术面_等权": tv_eq.get("tv_rating"),
                "技术面_加权": tv_zh_w,
                "加权_买中卖": f"{buy_w}/{neu_w}/{sell_w}",
                "tv_key_加权": tv_key_w,
                "V3建议": adv.get("v3_action"),
                "仓位动作": adv.get("held_action"),
                "最终决策": decision,
                "理由": why,
                "score_v3": h.get("score_v3"),
                "排名": h.get("rank_today_v3"),
            }
        )

    out = pd.DataFrame(rows_out)
    order = {"卖出": 0, "减仓": 1, "观望": 2, "持有": 3, "可加": 4}
    if not out.empty:
        out["_o"] = out["最终决策"].map(lambda x: order.get(str(x), 9))
        out = out.sort_values(["_o", "代码"]).drop(columns=["_o"])
    out.to_csv(HOLD_CSV, index=False, encoding="utf-8-sig")
    return out


def write_report(
    effect: pd.DataFrame,
    short_w: dict[str, float],
    overall: dict[str, Any],
    holdings: pd.DataFrame,
    meta: dict[str, Any],
) -> None:
    effect2 = effect.copy()
    effect2["weight"] = effect2["indicator"].map(lambda x: short_w.get(str(x), 1.0))
    effect2 = effect2.sort_values("weight", ascending=False)

    lines = [
        "# 技术面指标权重校准报告",
        "",
        f"- 快照日数：{meta.get('n_snapshot_days')}",
        f"- 合并样本行：{meta.get('n_merged_rows')}",
        f"- 区间：{meta.get('date_min')} → {meta.get('date_max')}",
        f"- 混合权重：T+5={BLEND_W['5d']} · T+10={BLEND_W['10d']}（T+1 仅观测，不进调权）",
        "- 约束：不改 PRIMARY score_v3 数学权重；仅调看板 TV 汇总投票权重",
        "",
        "## 1. 子指标有效性与新权重",
        "",
        "| 指标 | n_5d | acc_1d | acc_5d | acc_10d | signed_5d | 权重 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for _, r in effect2.iterrows():
        lines.append(
            f"| {r['indicator']} | {int(r.get('n_5d') or 0)} | "
            f"{_pct(r.get('acc_1d'))} | {_pct(r.get('acc_5d'))} | {_pct(r.get('acc_10d'))} | "
            f"{_num(r.get('signed_ret_5d'))} | {short_w.get(str(r['indicator']), 1.0):.2f} |"
        )

    e5, e10 = overall["equal_5d"], overall["equal_10d"]
    w5, w10 = overall["weighted_5d"], overall["weighted_10d"]
    lines += [
        "",
        "## 2. 汇总评级：等权 vs 加权",
        "",
        f"- 等权 5d：n={e5['n']} 命中 **{_pct(e5['acc'])}** · 符号收益 {_num(e5.get('signed_ret'))}",
        f"- 加权 5d：n={w5['n']} 命中 **{_pct(w5['acc'])}** · 符号收益 {_num(w5.get('signed_ret'))}",
        f"- 等权 10d：n={e10['n']} 命中 **{_pct(e10['acc'])}** · 符号收益 {_num(e10.get('signed_ret'))}",
        f"- 加权 10d：n={w10['n']} 命中 **{_pct(w10['acc'])}** · 符号收益 {_num(w10.get('signed_ret'))}",
        "",
        f"- 等权 RankIC 5d/10d：{_ic(overall['equal_ic_5d'])} / {_ic(overall['equal_ic_10d'])}",
        f"- 加权 RankIC 5d/10d：{_ic(overall['weighted_ic_5d'])} / {_ic(overall['weighted_ic_10d'])}",
        "",
        "## 3. 持仓最终决策（加权技术面 ⊕ V3）",
        "",
    ]
    if holdings.empty:
        lines.append("_无持仓_")
    else:
        lines.append("| 决策 | 名称 | 等权TV | 加权TV | V3 | 理由 |")
        lines.append("|---|---|---|---|---|---|")
        for _, r in holdings.iterrows():
            lines.append(
                f"| {r['最终决策']} | {r['名称']} | {r['技术面_等权']} | "
                f"{r['技术面_加权']} | {r['V3建议']} | {r['理由']} |"
            )
        counts = holdings["最终决策"].value_counts().to_dict()
        lines += ["", f"计数：{counts}", ""]

    lines += [
        "",
        f"权重文件：`{WEIGHTS_PATH.relative_to(ROOT)}`",
        f"持仓结果：`{HOLD_CSV.relative_to(ROOT)}`",
        "",
    ]
    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")


def _pct(x: Any) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—"
    return f"{float(x) * 100:.1f}%"


def _num(x: Any) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—"
    return f"{float(x) * 100:.2f}%"


def _ic(pack: dict[str, Any]) -> str:
    ic = pack.get("rank_ic")
    n = pack.get("n_days")
    if ic is None or (isinstance(ic, float) and not np.isfinite(ic)):
        return "—"
    return f"{float(ic):+.3f}（{n}日）"


def main() -> int:
    print("=== 技术面权重校准 ===")
    tech = _load_tech_snapshots()
    if tech.empty:
        print("无 technicals_*.csv 快照")
        return 1
    px = _attach_forward(_load_prices())
    # 对齐日期类型
    px = px.copy()
    px["trade_date"] = pd.to_datetime(px["trade_date"])

    effect = evaluate_indicators(tech, px)
    effect.to_csv(EFFECT_CSV, index=False, encoding="utf-8-sig")
    full_w, short_w = derive_weights(effect)
    overall = evaluate_overall(tech, px, short_w)

    meta = {
        "n_snapshot_days": int(tech["trade_date"].nunique()),
        "n_merged_rows": int(
            len(
                tech.merge(
                    px[["ts_code", "trade_date"]],
                    on=["ts_code", "trade_date"],
                    how="inner",
                )
            )
        ),
        "date_min": str(tech["trade_date"].min().date()),
        "date_max": str(tech["trade_date"].max().date()),
        "overall": {
            k: {
                kk: (
                    None
                    if isinstance(vv, float) and not np.isfinite(vv)
                    else (round(vv, 4) if isinstance(vv, float) else vv)
                )
                for kk, vv in v.items()
            }
            for k, v in overall.items()
        },
    }
    save_weights(full_w, meta)
    print(f"权重已写: {WEIGHTS_PATH}")
    print(
        f"等权5d={_pct(overall['equal_5d']['acc'])} → 加权5d={_pct(overall['weighted_5d']['acc'])} | "
        f"等权10d={_pct(overall['equal_10d']['acc'])} → 加权10d={_pct(overall['weighted_10d']['acc'])}"
    )

    holdings = apply_to_holdings(full_w)
    write_report(effect, short_w, overall, holdings, meta)
    print(f"报告: {REPORT_MD}")
    print(f"持仓决策: {HOLD_CSV}")
    if not holdings.empty:
        print(holdings[["最终决策", "名称", "技术面_等权", "技术面_加权", "理由"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
