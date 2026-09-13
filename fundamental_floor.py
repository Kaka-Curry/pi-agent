# -*- coding: utf-8 -*-
"""
基本面地板 + PE/PB估值层（2026-08-11 创建）

功能：
1. 加载 pool_fundamentals_latest.csv，计算 HOLD_CORE 标记
2. 从 tushare daily_basic 获取 PE/PB/PS/市值，计算池内分位数排名
3. 生成复盘 Markdown 段

HOLD_CORE 规则：
  营收增速≥15% AND 净利润增速>0 AND fundamental_score≥60
  → 标记为 HOLD_CORE，即使技术面评分弱也不建议卖出
  → 仅提示"此标的为长期核心持仓，建议持有而非清仓"

估值评估规则：
  池内 PE 分位数>80%（高估）/ PE 分位数<20%（低估）
  负PE不计入排名（亏损公司另案处理）
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import tushare as ts

ROOT = Path(__file__).resolve().parent
FUNDAMENTALS_CSV = ROOT / "output" / "pool_fundamentals_latest.csv"
VALUATION_CACHE = ROOT / "output" / "valuation_daily.csv"

# ---- 基本面地板 ----

def ensure_fundamentals_fresh() -> bool:
    """检查基本面数据是否新鲜，若过期则重新抓取。"""
    if not FUNDAMENTALS_CSV.exists():
        print("[基本面地板] 基本面数据文件不存在，开始抓取...")
        return _run_fetch_fundamentals()

    try:
        df = pd.read_csv(FUNDAMENTALS_CSV)
        # 检查 latest_report_period 是否在合理范围内
        period = df["latest_report_period"].dropna()
        if period.empty:
            print("[基本面地板] latest_report_period 为空，重新抓取...")
            return _run_fetch_fundamentals()

        latest = str(period.max())[:6]  # YYYYMM
        now = pd.Timestamp.now().strftime("%Y%m")
        # 如果最新报告期比当前月份早超过4个月，重新抓取
        if int(latest[:4]) < int(now[:4]) or (
            int(latest[:4]) == int(now[:4]) and int(now[4:]) - int(latest[4:]) > 4
        ):
            print(f"[基本面地板] 报告期 {latest} 可能过期（当前{now}），重新抓取...")
            return _run_fetch_fundamentals()

        print(f"[基本面地板] 数据新鲜（报告期 {latest}），{len(df)} 条记录")
        return True
    except Exception as exc:
        print(f"[基本面地板] 检查失败: {exc}，重新抓取...")
        return _run_fetch_fundamentals()


def _run_fetch_fundamentals() -> bool:
    """运行 fetch_pool_fundamentals.py 抓取基本面数据。"""
    try:
        script = ROOT / "fetch_pool_fundamentals.py"
        subprocess.run([sys.executable, str(script)], cwd=ROOT, check=True)
        return True
    except Exception as exc:
        print(f"[基本面地板] 抓取失败: {exc}")
        return False


def load_fundamentals() -> pd.DataFrame:
    """加载基本面数据并返回 DataFrame（含 HOLD_CORE 标记）。"""
    if not FUNDAMENTALS_CSV.exists():
        print("[基本面地板] 无数据文件，返回空")
        return pd.DataFrame()

    df = pd.read_csv(FUNDAMENTALS_CSV)

    # ---- HOLD_CORE 判定 ----
    def _is_hold_core(row) -> bool:
        rev = row.get("revenue_yoy")
        np_yoy = row.get("netprofit_yoy")
        score = row.get("fundamental_score")
        if rev is None or np_yoy is None or score is None:
            return False
        if pd.isna(rev) or pd.isna(np_yoy) or pd.isna(score):
            return False
        return (
            float(rev) >= 15.0
            and float(np_yoy) > 0
            and float(score) >= 60.0
        )

    df["HOLD_CORE"] = df.apply(_is_hold_core, axis=1)

    # ---- 基本面质量分档 ----
    def _quality_tier(score) -> str:
        if pd.isna(score):
            return "N/A"
        s = float(score)
        if s >= 80:
            return "优秀"
        if s >= 65:
            return "良好"
        if s >= 50:
            return "一般"
        if s >= 40:
            return "偏弱"
        return "差"

    df["quality_tier"] = df["fundamental_score"].apply(_quality_tier)

    return df


# ---- PE/PB估值层 ----

def fetch_valuation(ts_codes: list[str]) -> pd.DataFrame:
    """从 tushare daily_basic 获取 PE/PB/PS/市值数据。"""
    try:
        from tushare_secrets import get_tushare_token
        token = get_tushare_token()
        pro = ts.pro_api(token)
    except Exception as exc:
        print(f"[估值层] tushare 连接失败: {exc}")
        return pd.DataFrame()

    all_rows = []

    for i, code in enumerate(ts_codes):
        try:
            df = pro.daily_basic(
                ts_code=code,
                fields=(
                    "ts_code,trade_date,pe,pe_ttm,pb,ps,ps_ttm,"
                    "total_mv,circ_mv,turnover_rate"
                ),
            )
            if df is not None and not df.empty:
                all_rows.append(df.head(1))
            if (i + 1) % 50 == 0:
                print(f"[估值层] 进度 {i + 1}/{len(ts_codes)}")
        except Exception as exc:
            if i == 0:
                print(f"[估值层] 首只失败 ({code}): {exc}")
            continue

    if (i + 1) % 50 != 0:
        print(f"[估值层] 完成 {len(all_rows)}/{len(ts_codes)} 条")

    if not all_rows:
        return pd.DataFrame()

    result = pd.concat(all_rows, ignore_index=True)
    result["trade_date"] = result["trade_date"].astype(str)

    # 保存缓存
    VALUATION_CACHE.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(VALUATION_CACHE, index=False, encoding="utf-8-sig")
    print(f"[估值层] 估值缓存已保存: {VALUATION_CACHE} ({len(result)} 条)")

    return result


def calc_valuation_percentiles(df: pd.DataFrame) -> pd.DataFrame:
    """计算池内 PE/PB/PS 分位数排名。"""
    if df.empty:
        return df

    result = df.copy()

    # PE 排名（仅正PE有效）
    pe_valid = result[result["pe"].notna() & (result["pe"] > 0)]
    if len(pe_valid) > 3:
        result["pe_pct"] = result["pe"].apply(
            lambda x: None if pd.isna(x) or x <= 0 else _percentile(x, pe_valid["pe"])
        )
    else:
        result["pe_pct"] = None

    # PE_TTM 排名
    pe_ttm_valid = result[result["pe_ttm"].notna() & (result["pe_ttm"] > 0)]
    if len(pe_ttm_valid) > 3:
        result["pe_ttm_pct"] = result["pe_ttm"].apply(
            lambda x: None if pd.isna(x) or x <= 0 else _percentile(x, pe_ttm_valid["pe_ttm"])
        )
    else:
        result["pe_ttm_pct"] = None

    # PB 排名
    pb_valid = result[result["pb"].notna() & (result["pb"] > 0)]
    if len(pb_valid) > 3:
        result["pb_pct"] = result["pb"].apply(
            lambda x: None if pd.isna(x) or x <= 0 else _percentile(x, pb_valid["pb"])
        )
    else:
        result["pb_pct"] = None

    # 估值综合评级
    def _valuation_grade(row) -> str:
        pe_pct = row.get("pe_ttm_pct") or row.get("pe_pct")
        pb_pct = row.get("pb_pct")
        if pe_pct is not None and pb_pct is not None:
            avg = (pe_pct + pb_pct) / 2
            if avg < 20:
                return "低估"
            if avg < 40:
                return "偏低"
            if avg < 60:
                return "合理"
            if avg < 80:
                return "偏高"
            return "高估"
        if pe_pct is not None:
            return "高估" if pe_pct >= 80 else ("低估" if pe_pct < 20 else "中等")
        return "—"

    result["valuation_grade"] = result.apply(_valuation_grade, axis=1)
    return result


def _percentile(value: float, series: pd.Series) -> float:
    """计算 value 在 series 中的百分位数（0-100）。"""
    return (series < value).sum() / len(series) * 100


# ---- 复盘段生成 ----

def format_fundamental_floor_section(fund_df: pd.DataFrame) -> str:
    """生成基本面地板复盘 Markdown 段。"""
    if fund_df.empty:
        return "## 基本面地板\n\n> 基本面数据暂不可用。\n"

    n = len(fund_df)
    hold_core_n = int(fund_df["HOLD_CORE"].sum())
    strong = int((fund_df["fundamental_score"] >= 65).sum())
    weak = int((fund_df["fundamental_score"] < 40).sum())

    lines = [
        "## 基本面地板（HOLD_CORE）",
        "",
        f"- 全池 **{n}** 家公司",
        f"- **HOLD_CORE**（营收≥15% + 净利正 + fund_score≥60）：**{hold_core_n}** 只",
        f"- 优质（score≥65）：**{strong}** 只 | 偏弱（score<40）：**{weak}** 只",
        "",
        "> **HOLD_CORE** 标记的标的：即使技术面评分走弱，也不建议轻易清仓。",
        "> 这代表这些公司在基本面上仍有支撑，横盘整理不等于基本面恶化。",
        "",
    ]

    # HOLD_CORE 列表
    hc = fund_df[fund_df["HOLD_CORE"]].sort_values("fundamental_score", ascending=False)
    if not hc.empty:
        lines.append("### HOLD_CORE 核心持仓（技术弱≠应该卖）")
        lines.append("")
        lines.append("| 代码 | 名称 | 基本面分 | 营收增速 | 净利增速 | ROE | 质量 |")
        lines.append("|------|------|:--------:|:--------:|:--------:|:----:|:----:|")
        for _, r in hc.iterrows():
            lines.append(
                f"| {r['ts_code']} | {r['name']} | "
                f"{r['fundamental_score']:.0f} | "
                f"{_fmt_pct(r.get('revenue_yoy'))} | "
                f"{_fmt_pct(r.get('netprofit_yoy'))} | "
                f"{_fmt_pct(r.get('roe'))} | "
                f"{r['quality_tier']} |"
            )
        lines.append("")

    # 弱基本面警告
    weak_df = fund_df[fund_df["fundamental_score"] < 40].sort_values("fundamental_score")
    if not weak_df.empty:
        lines.append("### 基本面偏弱（score<40，投机性质）")
        lines.append("")
        lines.append("| 代码 | 名称 | 基本面分 | 营收增速 | 净利增速 | 风险提示 |")
        lines.append("|------|------|:--------:|:--------:|:--------:|----------|")
        for _, r in weak_df.iterrows():
            risk = []
            if pd.notna(r.get("netprofit_yoy")) and r["netprofit_yoy"] < 0:
                risk.append("净利下滑")
            if pd.notna(r.get("revenue_yoy")) and r["revenue_yoy"] < 0:
                risk.append("营收下滑")
            if pd.notna(r.get("ocf_to_profit")) and r["ocf_to_profit"] < 0.3:
                risk.append("现金流弱")
            risk_str = "；".join(risk) if risk else "综合评分低"
            lines.append(
                f"| {r['ts_code']} | {r['name']} | "
                f"{r['fundamental_score']:.0f} | "
                f"{_fmt_pct(r.get('revenue_yoy'))} | "
                f"{_fmt_pct(r.get('netprofit_yoy'))} | "
                f"{risk_str} |"
            )
        lines.append("")

    return "\n".join(lines)


def format_valuation_section(val_df: pd.DataFrame, fund_df: pd.DataFrame | None = None) -> str:
    """生成 PE/PB估值层复盘 Markdown 段。"""
    if val_df.empty:
        return "## PE/PB估值层\n\n> 估值数据暂不可用。\n"

    n = len(val_df)
    low_n = int((val_df["valuation_grade"] == "低估").sum())
    high_n = int((val_df["valuation_grade"] == "高估").sum())

    lines = [
        "## PE/PB估值层",
        "",
        f"- 全池 **{n}** 家公司",
        f"- 低估（PE+PB综合<20%分位）：**{low_n}** 只",
        f"- 高估（PE+PB综合>80%分位）：**{high_n}** 只",
        "",
        "> 分位数基于全池排名：越小越低估，越大越高估。",
        "> 负PE不参与排名（亏损公司另案处理）。",
        "",
    ]

    # 低估列表
    low_df = val_df[val_df["valuation_grade"] == "低估"].sort_values("pe_ttm")
    if not low_df.empty:
        lines.append("### 估值偏低（潜在价值洼地）")
        lines.append("")
        lines.append("| 代码 | PE(TTM) | PB | 市值(亿) | PE分位 | PB分位 | 评级 |")
        lines.append("|------|:--------:|:---:|:--------:|:------:|:------:|:----:|")
        for _, r in low_df.head(10).iterrows():
            lines.append(
                f"| {r['ts_code']} | "
                f"{_fmt_val(r.get('pe_ttm') or r.get('pe'))} | "
                f"{_fmt_val(r.get('pb'))} | "
                f"{_fmt_mv(r.get('total_mv'))} | "
                f"{_fmt_pct(r.get('pe_ttm_pct') or r.get('pe_pct'), suffix='%ile')} | "
                f"{_fmt_pct(r.get('pb_pct'), suffix='%ile')} | "
                f"{r['valuation_grade']} |"
            )
        lines.append("")

    # 高估列表
    high_df = val_df[val_df["valuation_grade"] == "高估"].sort_values("pe_ttm", ascending=False)
    if not high_df.empty:
        lines.append("### 估值偏高（注意回调风险）")
        lines.append("")
        lines.append("| 代码 | PE(TTM) | PB | 市值(亿) | PE分位 | PB分位 | 评级 |")
        lines.append("|------|:--------:|:---:|:--------:|:------:|:------:|:----:|")
        for _, r in high_df.head(10).iterrows():
            lines.append(
                f"| {r['ts_code']} | "
                f"{_fmt_val(r.get('pe_ttm') or r.get('pe'))} | "
                f"{_fmt_val(r.get('pb'))} | "
                f"{_fmt_mv(r.get('total_mv'))} | "
                f"{_fmt_pct(r.get('pe_ttm_pct') or r.get('pe_pct'), suffix='%ile')} | "
                f"{_fmt_pct(r.get('pb_pct'), suffix='%ile')} | "
                f"{r['valuation_grade']} |"
            )
        lines.append("")

    # 如果提供了基本面数据，交叉对比持仓
    if fund_df is not None and not fund_df.empty:
        holdings = load_holding_codes()
        if not holdings:
            lines.append("### 持仓基本面+估值综合")
            lines.append("")
            lines.append("> ⚠️ 未能从 `data/holdings.json` 读到持仓，本节无数据。"
                         "不以旧快照代替——用旧持仓填表会造成「幽灵持仓」，"
                         "比留空危险得多（2026-09-03 教训）。")
            lines.append("")
        else:
            lines.append(f"### 持仓{len(holdings)}只 基本面+估值综合")
            lines.append("")
            lines.append("| 代码 | 名称 | 基本面 | 质量 | PE分位 | PB分位 | 估值 | HOLD |")
            lines.append("|------|------|:------:|:----:|:------:|:------:|:----:|:----:|")
            for code in holdings:
                fr = fund_df[fund_df["ts_code"] == code]
                vr = val_df[val_df["ts_code"] == code]
                name = fr["name"].values[0] if len(fr) > 0 else "—"
                fscore = f"{fr['fundamental_score'].values[0]:.0f}" if len(fr) > 0 else "—"
                ftier = fr["quality_tier"].values[0] if len(fr) > 0 else "—"
                pep = _fmt_pct(vr["pe_ttm_pct"].values[0] if len(vr) > 0 else None, suffix='%ile')
                pbp = _fmt_pct(vr["pb_pct"].values[0] if len(vr) > 0 else None, suffix='%ile')
                vg = vr["valuation_grade"].values[0] if len(vr) > 0 else "—"
                hc = "是" if len(fr) > 0 and fr["HOLD_CORE"].values[0] else "—"
                lines.append(
                    f"| {code} | {name} | {fscore} | {ftier} | {pep} | {pbp} | {vg} | {hc} |"
                )
            lines.append("")

    return "\n".join(lines)


def load_holding_codes() -> list[str]:
    """当前持仓代码，权威源 data/holdings.json。

    2026-09-03 修复：本节原为硬编码 12 个代码，且全是 2026-08 前的老持仓。
    核查当日，那 12 只里 11 只已清仓，用户实际持有的 10 只在本表零覆盖 →
    这张「基本面+估值综合」表（日报中唯一的基本面与估值联合视图）完全失效，
    却仍在每日输出，形似有效实则误导。改为动态读取，持仓一变表格即变。
    """
    p = ROOT / "data" / "holdings.json"
    try:
        d = json.load(open(p, encoding="utf-8"))
        codes = [h["ts_code"] for h in d if h.get("ts_code")]
    except Exception as exc:
        print(
            f"[fundamental_floor] ⚠️ 持仓读取失败（{type(exc).__name__}: {exc}）→ {p}\n"
            f"            基本面表将为空 —— 是「未覆盖」，不是「无风险」"
        )
        return []
    if not codes:
        print(f"[fundamental_floor] ⚠️ {p} 中无有效持仓代码 → 基本面表为空")
    return codes


def get_hold_core_codes(fund_df: pd.DataFrame) -> set:
    """返回 HOLD_CORE 标记的 ts_code 集合。"""
    if fund_df.empty:
        return set()
    return set(fund_df[fund_df["HOLD_CORE"]]["ts_code"].tolist())


# ---- 格式化辅助 ----

def _fmt_pct(v, suffix="%") -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"{float(v):.1f}{suffix}"


def _fmt_val(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"{float(v):.2f}"


def _fmt_mv(v) -> str:
    """市值格式化（万元→亿）。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    yi = float(v) / 10000  # 万元→亿
    if yi >= 100:
        return f"{yi:.0f}"
    return f"{yi:.1f}"


# ---- ISO CTA状态函数（外部调用） ----

def iso_cta_state(fund_df: pd.DataFrame, code: str) -> str:
    """
    根据基本面数据返回该标的的 ISO CTA 状态：
    CORE_KEEP（HOLD_CORE + 优质） / NORMAL / WEAK / UNKNOWN
    """
    if fund_df.empty or code not in fund_df["ts_code"].values:
        return "UNKNOWN"
    r = fund_df[fund_df["ts_code"] == code].iloc[0]
    if r["HOLD_CORE"]:
        return "CORE_KEEP" if float(r["fundamental_score"]) >= 65 else "CORE_HOLD"
    if float(r["fundamental_score"]) < 40:
        return "WEAK"
    return "NORMAL"
