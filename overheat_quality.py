"""
overheat_quality.py — 超涨质量评分（Overheat Quality Score, OQS）

背景:
    旧逻辑: ret_5d > 30% → "严重超涨"(不碰)；ret_5d > 15% → "警戒"。
    纯涨幅阈值导致主升浪初期就被拦截, "拿不住主升浪"。
    且把"涨得高"直接当"该卖", 与基本面地板/逻辑持有框架矛盾。

升级:
    ret_5d 仅作为"进入评估"的前置条件(>15%才评估), 真正决定级别的是
    五维结构评分 OQS(0-100):
      量能健康 + 乖离健康 + 趋势结构 + 量能趋势 + 板块共振
    同样的 +30%, 温和放量沿5日线走(主升) 与 天量乖离15%孤立上涨(赶顶),
    给出完全不同的结论。

用法:
    python overheat_quality.py                      # 全池扫描输出超涨质量分级
    python overheat_quality.py 300666.SZ 300620.SZ  # 指定股票
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).parent
INPUT_PATH = ROOT / "data" / "input_data_with_factors.csv"

from universe import STOCK_NAME_MAP, theme_tags_for  # noqa: E402
from l2_sector_rotation import _classify_sector  # noqa: E402

# ---------------- 超涨评估前置门槛 ----------------
ENTRY_RET_5D = 0.15      # ret_5d > 15% 才进入超涨质量评估
HARD_RET_5D = 0.30       # ret_5d > 30% 仍保留硬警示(但不等于要卖, 看OQS)

# ---------------- 分级阈值 ----------------
OQS_HEALTHY = 75         # ≥75 主升健康: 可持有/小仓介入
OQS_STRONG = 60          # 60-75 结构偏强: 持有不追, 回踩加
OQS_DIVERGE = 40         # 40-60 结构分歧: 减仓警戒/不买
                         # <40  赶顶危险: 清仓/坚决不碰


# ================= 五维评分 =================

def score_volume_health(vr: float) -> float:
    """量能健康度(0-100): 温和放量=满分, 缩量=虚涨, 天量=出货嫌疑。"""
    if vr >= 3.0:
        return 20.0        # 天量, 出货嫌疑
    if vr >= 2.0:
        return 60.0        # 放量过急
    if vr >= 1.0:
        return 100.0       # 温和放量, 主升最健康
    if vr >= 0.8:
        return 70.0        # 微缩量, 尚可
    return 40.0            # 缩量上涨, 虚涨无人接力


def score_bias_health(bias5: float) -> float:
    """乖离健康度(0-100): 贴5日线走=满分, 乖离越大回踩压力越大。"""
    b = abs(bias5)
    if b < 0.05:
        return 100.0
    if b < 0.10:
        return 70.0
    if b < 0.15:
        return 40.0
    return 15.0            # 严重偏离


def score_trend_structure(close: float, ma5: float, ma20: float, ma60: float) -> float:
    """趋势结构(0-100): 六项多头排列占比。"""
    if not all(np.isfinite(x) for x in (ma5, ma20, ma60)):
        return 50.0
    checks = [
        close > ma5, close > ma20, close > ma60,
        ma5 > ma20, ma5 > ma60, ma20 > ma60,
    ]
    return np.mean(checks) * 100.0


def score_volume_trend(obv_slope5: float, rhythm: float = 0.0) -> float:
    """量能趋势(0-100): OBV 5日斜率 + 量能节奏。"""
    if obv_slope5 >= 0.02:
        return 100.0
    if obv_slope5 >= 0.0:
        return 75.0
    if obv_slope5 >= -0.02:
        return 45.0
    return 20.0


def score_sector_resonance(sector_ret5: float) -> float:
    """板块共振(0-100): 板块5日均涨越高, 越可能是主线行情而非孤涨。"""
    if sector_ret5 >= 0.08:
        return 100.0
    if sector_ret5 >= 0.03:
        return 80.0
    if sector_ret5 >= 0.0:
        return 60.0
    if sector_ret5 >= -0.03:
        return 40.0       # 孤立上涨
    return 20.0           # 板块在跌它独涨, 游资情绪


# 五维权重
W_VOL_HEALTH = 0.20
W_BIAS = 0.20
W_TREND = 0.20
W_VOL_TREND = 0.20
W_SECTOR = 0.20


# ================= 主函数 =================

def _compute_sector_ret5(snap: pd.DataFrame) -> dict:
    """按 L2 板块分类计算板块5日均涨幅(板块共振维度)。"""
    rows = []
    for tc, g in snap.groupby("ts_code"):
        sector = _classify_sector(tc, theme_tags_for(tc))
        rows.append({"ts_code": tc, "sector": sector})
    tag = pd.DataFrame(rows)
    m = snap.merge(tag, on="ts_code")
    agg = m.groupby("sector")["ret_5d"].mean()
    # 单成员板块视为无共振
    cnt = m.groupby("sector")["ts_code"].nunique()
    return {s: (agg[s] if cnt[s] >= 2 else 0.0) for s in agg.index}


def assess(snap: pd.DataFrame, ts_codes=None) -> pd.DataFrame:
    """对截面逐股计算超涨质量。返回含 OQS 分级的结果表。"""
    # 板块5日均涨: {板块名: 涨幅} —— 按板块查, 不能按 ts_code 查
    sector_ret5 = _compute_sector_ret5(snap)
    # 给每行绑定所属板块
    snap = snap.copy()
    snap["_sector"] = snap["ts_code"].map(
        lambda c: _classify_sector(c, theme_tags_for(c))
    )

    rows = []
    for _, s in snap.iterrows():
        tc = s["ts_code"]
        if ts_codes is not None and tc not in ts_codes:
            continue
        ret5 = s["ret_5d"]
        # 不超涨: 不进入评估
        if not np.isfinite(ret5) or ret5 <= ENTRY_RET_5D:
            continue

        vr = s["vol_ratio_5_20"] if np.isfinite(s["vol_ratio_5_20"]) else 1.0
        sec5 = sector_ret5.get(s["_sector"], 0.0)
        oqs = (
            W_VOL_HEALTH * score_volume_health(vr)
            + W_BIAS * score_bias_health(s["bias_ma5"])
            + W_TREND * score_trend_structure(s["close"], s["ma5"], s["ma20"], s["ma60"])
            + W_VOL_TREND * score_volume_trend(s["obv_slope_5d"])
            + W_SECTOR * score_sector_resonance(sec5)
        )

        if oqs >= OQS_HEALTHY:
            grade, mark = "主升健康", "🟢"
        elif oqs >= OQS_STRONG:
            grade, mark = "结构偏强", "🟡"
        elif oqs >= OQS_DIVERGE:
            grade, mark = "结构分歧", "🟠"
        else:
            grade, mark = "赶顶危险", "🔴"

        rows.append({
            "ts_code": tc,
            "name": STOCK_NAME_MAP.get(tc, tc),
            "ret_5d": ret5,
            "ret_10d": s["ret_10d"],
            "ret_60d": s["ret_60d"],
            "bias_ma5": s["bias_ma5"],
            "vol_ratio_5_20": vr,
            "obv_slope_5d": s["obv_slope_5d"],
            "close_loc": s["close_loc"],
            "sector_ret5": sec5,
            "s_vol": score_volume_health(vr),
            "s_bias": score_bias_health(s["bias_ma5"]),
            "s_trend": score_trend_structure(s["close"], s["ma5"], s["ma20"], s["ma60"]),
            "s_obv": score_volume_trend(s["obv_slope_5d"]),
            "s_sector": score_sector_resonance(sec5),
            "oqs": round(oqs, 1),
            "grade": grade,
            "mark": mark,
        })

    out = pd.DataFrame(rows)
    if len(out):
        out = out.sort_values(["grade", "oqs"], ascending=[True, False])
    return out


def format_report(result: pd.DataFrame, date: str, ts_codes=None) -> str:
    lines = [f"超涨质量评估 · {date}（ret_5d>15% 才评估；OQS=量能20+乖离20+结构20+量能趋势20+板块共振20）",
             "=" * 92,
             f"{'名称':<8s}{'5日':>7s}{'10日':>7s}{'乖离':>7s}{'量比':>6s}{'OBV':>7s}{'板块5日':>8s}"
             f"{'量能':>5s}{'乖离':>5s}{'结构':>5s}{'量趋':>5s}{'共振':>5s}{'OQS':>6s}  级别",
             "-" * 92]
    for _, r in result.iterrows():
        lines.append(
            f"{r['name']:<8s}{r['ret_5d']:>+6.1%}{r['ret_10d']:>+6.1%}{r['bias_ma5']:>+6.1%}"
            f"{r['vol_ratio_5_20']:>6.2f}{r['obv_slope_5d']:>+7.3f}{r['sector_ret5']:>+7.1%}"
            f"{r['s_vol']:>5.0f}{r['s_bias']:>5.0f}{r['s_trend']:>5.0f}{r['s_obv']:>5.0f}{r['s_sector']:>5.0f}"
            f"{r['oqs']:>6.1f}  {r['mark']}{r['grade']}"
        )
    # 结论
    lines.append("-" * 92)
    n = len(result)
    if n == 0:
        lines.append("当前无超涨标的(ret_5d 全部 ≤ 15%)。")
    else:
        h = (result["grade"] == "主升健康").sum()
        st = (result["grade"] == "结构偏强").sum()
        dg = (result["grade"] == "结构分歧").sum()
        dn = (result["grade"] == "赶顶危险").sum()
        lines.append(f"共 {n} 只超涨: 🟢主升健康 {h} | 🟡结构偏强 {st} | 🟠结构分歧 {dg} | 🔴赶顶危险 {dn}")
        lines.append("")
        lines.append("用法: 同样+20%~+30%, 别一刀切:")
        lines.append("  🟢主升健康 → 可持有/主升板块内小仓分批介入(对应主线引擎放松超涨过滤)")
        lines.append("  🟡结构偏强 → 持有不追, 回踩5/10日线(缩量)再加, 这是主升浪的上车位")
        lines.append("  🟠结构分歧 → 不买; 持仓者减仓警戒, 等量价修复")
        lines.append("  🔴赶顶危险 → 坚决不碰; 持仓者清仓(天量+乖离过大+孤涨)")

        # 决策建议
        lines.append("")
        can_buy = result[result["grade"].isin(["主升健康", "结构偏强"])]
        if len(can_buy):
            names = "、".join(can_buy["name"].tolist()[:8])
            lines.append(f"✓ 可介入观察(不追高): {names}")
        no_buy = result[result["grade"].isin(["结构分歧", "赶顶危险"])]
        if len(no_buy):
            names = "、".join(no_buy["name"].tolist()[:8])
            lines.append(f"✗ 回避/警惕: {names}")
    return "\n".join(lines)


def main():
    df = pd.read_csv(INPUT_PATH)
    date = df["trade_date"].max()
    snap = df[df["trade_date"] == date].copy()

    if len(sys.argv) > 1:
        codes = [c if "." in c else f"{c[:6]}.{'SH' if c.startswith(('6','9')) else 'SZ'}"
                 for c in sys.argv[1:]]
        codes = [c for c in codes if c in set(snap["ts_code"])]
    else:
        codes = None

    result = assess(snap, ts_codes=set(codes) if codes else None)
    print(format_report(result, date, codes))


if __name__ == "__main__":
    main()
