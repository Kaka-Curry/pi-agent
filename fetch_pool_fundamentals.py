# -*- coding: utf-8 -*-
"""
股票池财务数据抓取与基础分析（中报/季报窗口体检）。

运行前：
  1. 配置 Tushare Pro token（环境变量 TUSHARE_TOKEN 或项目内 tushare_token.txt）
  2. pip install pandas tushare

运行：
  cd adaptive_factor_search
  python fetch_pool_fundamentals.py

输出：
  output/pool_fundamentals_latest.csv
  output/pool_fundamentals_report.md
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pandas as pd
import tushare as ts

from universe import CANDIDATE_STOCKS, STOCK_NAME_MAP

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
CSV_PATH = OUTPUT_DIR / "pool_fundamentals_latest.csv"
MD_PATH = OUTPUT_DIR / "pool_fundamentals_report.md"

API_SLEEP_SEC = 0.35
SCORE_STRONG = 65
SCORE_WEAK = 40


def init_pro():
    token = os.environ.get("TUSHARE_TOKEN")
    token_path = ROOT / "tushare_token.txt"
    if not token and token_path.exists():
        token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        raise RuntimeError("未找到 Tushare token，请设置 TUSHARE_TOKEN 或创建 tushare_token.txt")
    return ts.pro_api(token)


def _safe_float(val):
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _latest_row(df: pd.DataFrame, date_col: str = "end_date"):
    if df is None or df.empty:
        return None
    if date_col not in df.columns:
        return df.iloc[0]
    d = df.copy()
    d[date_col] = d[date_col].astype(str)
    return d.sort_values(date_col, ascending=False).iloc[0]


def _fetch_api(pro, func_name: str, **kwargs) -> pd.DataFrame:
    func = getattr(pro, func_name)
    try:
        df = func(**kwargs)
        time.sleep(API_SLEEP_SEC)
        return df if df is not None else pd.DataFrame()
    except Exception as e:
        print(f"  warning: {func_name}({kwargs.get('ts_code', '')}) 失败: {e}")
        time.sleep(API_SLEEP_SEC)
        return pd.DataFrame()


def fetch_one_stock(pro, ts_code: str) -> dict:
    row = {"ts_code": ts_code, "name": STOCK_NAME_MAP.get(ts_code, "")}

    fina = _fetch_api(
        pro,
        "fina_indicator",
        ts_code=ts_code,
        fields=(
            "ts_code,end_date,ann_date,eps,basic_eps,roe,grossprofit_margin,"
            "debt_to_assets,current_ratio,quick_ratio,tr_yoy,or_yoy,"
            "netprofit_yoy,dt_netprofit_yoy,ocf_to_or,ocf_to_profit,inv_turn,ar_turn"
        ),
    )
    fina_r = _latest_row(fina)
    if fina_r is not None:
        row["latest_report_period"] = fina_r.get("end_date")
        row["ann_date"] = fina_r.get("ann_date")
        row["basic_eps"] = _safe_float(fina_r.get("basic_eps") or fina_r.get("eps"))
        row["roe"] = _safe_float(fina_r.get("roe"))
        row["grossprofit_margin"] = _safe_float(fina_r.get("grossprofit_margin"))
        row["debt_to_assets"] = _safe_float(fina_r.get("debt_to_assets"))
        row["current_ratio"] = _safe_float(fina_r.get("current_ratio"))
        row["quick_ratio"] = _safe_float(fina_r.get("quick_ratio"))
        row["revenue_yoy"] = _safe_float(fina_r.get("tr_yoy") or fina_r.get("or_yoy"))
        row["netprofit_yoy"] = _safe_float(fina_r.get("netprofit_yoy"))
        row["dt_netprofit_yoy"] = _safe_float(fina_r.get("dt_netprofit_yoy"))
        row["ocf_to_profit"] = _safe_float(fina_r.get("ocf_to_profit") or fina_r.get("ocf_to_or"))
        row["inv_turn"] = _safe_float(fina_r.get("inv_turn"))
        row["accounts_rece_turn"] = _safe_float(fina_r.get("ar_turn"))

    period = row.get("latest_report_period")
    if period:
        inc = _fetch_api(
            pro,
            "income",
            ts_code=ts_code,
            period=str(period),
            fields="ts_code,end_date,ann_date,total_revenue,revenue,n_income_attr_p",
        )
        inc_r = _latest_row(inc)
        if inc_r is not None:
            row["revenue"] = _safe_float(inc_r.get("revenue") or inc_r.get("total_revenue"))
            row["total_revenue"] = _safe_float(inc_r.get("total_revenue"))
            row["netprofit"] = _safe_float(inc_r.get("n_income_attr_p"))
            if not row.get("ann_date"):
                row["ann_date"] = inc_r.get("ann_date")

        cf = _fetch_api(
            pro,
            "cashflow",
            ts_code=ts_code,
            period=str(period),
            fields="ts_code,end_date,n_cashflow_act",
        )
        cf_r = _latest_row(cf)
        if cf_r is not None:
            row["n_cashflow_act"] = _safe_float(cf_r.get("n_cashflow_act"))

        bal = _fetch_api(
            pro,
            "balancesheet",
            ts_code=ts_code,
            period=str(period),
            fields="ts_code,end_date,total_assets,total_liab",
        )
        bal_r = _latest_row(bal)
        if bal_r is not None:
            row["total_assets"] = _safe_float(bal_r.get("total_assets"))
            row["total_liab"] = _safe_float(bal_r.get("total_liab"))

    if not row.get("latest_report_period"):
        inc_all = _fetch_api(
            pro,
            "income",
            ts_code=ts_code,
            fields="ts_code,end_date,ann_date,total_revenue,revenue,n_income_attr_p",
        )
        inc_r = _latest_row(inc_all)
        if inc_r is not None:
            row["latest_report_period"] = inc_r.get("end_date")
            row["ann_date"] = inc_r.get("ann_date")
            row["revenue"] = _safe_float(inc_r.get("revenue") or inc_r.get("total_revenue"))
            row["total_revenue"] = _safe_float(inc_r.get("total_revenue"))
            row["netprofit"] = _safe_float(inc_r.get("n_income_attr_p"))

    np_ = row.get("netprofit")
    ncf = row.get("n_cashflow_act")
    if row.get("ocf_to_profit") is None and np_ not in (None, 0) and ncf is not None:
        row["ocf_to_profit"] = ncf / np_

    exp = _fetch_api(pro, "express", ts_code=ts_code, fields="ts_code,end_date,ann_date,remark")
    exp_r = _latest_row(exp)
    if exp_r is not None:
        row["express_end_date"] = exp_r.get("end_date")
        row["express_remark"] = str(exp_r.get("remark") or "")[:200]

    fc = _fetch_api(
        pro,
        "forecast",
        ts_code=ts_code,
        fields="ts_code,end_date,ann_date,type,p_change_min,p_change_max",
    )
    fc_r = _latest_row(fc)
    if fc_r is not None:
        row["forecast_end_date"] = fc_r.get("end_date")
        row["forecast_type"] = fc_r.get("type")
        row["forecast_p_change_min"] = _safe_float(fc_r.get("p_change_min"))
        row["forecast_p_change_max"] = _safe_float(fc_r.get("p_change_max"))

    return row


# 新版 fundamental_score（基础 40）较旧版（基础 50）更收紧，≥80 / 满分公司数量会明显减少。


def _tier_yoy_bonus(v) -> float:
    """同比分档加分：20–40% +5，40–80% +10，>80% +15；缺失或 ≤20% 不加分。"""
    if v is None:
        return 0.0
    if v > 80:
        return 15.0
    if v > 40:
        return 10.0
    if v > 20:
        return 5.0
    return 0.0


def _roe_bonus(roe) -> float:
    """ROE：5–10% +5，10–20% +10，>20% +15；<0 扣 5。"""
    if roe is None:
        return 0.0
    if roe < 0:
        return -5.0
    if roe > 20:
        return 15.0
    if roe > 10:
        return 10.0
    if roe >= 5:
        return 5.0
    return 0.0


def _gross_margin_bonus(gm) -> float:
    """毛利率：20–40% +5，40–60% +10，>60% +15。"""
    if gm is None:
        return 0.0
    if gm > 60:
        return 15.0
    if gm > 40:
        return 10.0
    if gm >= 20:
        return 5.0
    return 0.0


def _ocf_bonus_penalty(ocf, netprofit_yoy, netprofit) -> float:
    """
    经营现金流/净利润比（ocf_to_profit）：
    ≥1.0 +10；0.5–1.0 +5；0–0.5 不加不减。
    <0 且净利润为正：-10（利润未兑现为现金）；
    若同时 netprofit_yoy≥50% 再 -5（高增长但现金流为负，概念风险更大）。
    无 ocf 字段则本项 0 分。
    """
    if ocf is None:
        return 0.0
    if ocf >= 1.0:
        return 10.0
    if ocf >= 0.5:
        return 5.0
    if ocf >= 0:
        return 0.0
    if netprofit is not None and netprofit > 0:
        penalty = -10.0
        if netprofit_yoy is not None and netprofit_yoy >= 50:
            penalty -= 5.0
        return penalty
    return 0.0


def _debt_bonus(debt) -> float:
    """资产负债率：≤50% +5；50–70% 0；>70% -5。"""
    if debt is None:
        return 0.0
    if debt <= 50:
        return 5.0
    if debt <= 70:
        return 0.0
    return -5.0


def calc_fundamental_score(row: dict) -> float:
    """
    业绩支撑评分 fundamental_score（0–100），规则收紧版。

    基础分 40：代表正常经营、未见明显大雷，但无突出亮点。
    分项：盈利成长（收入/利润同比分档）+ 盈利质量（ROE/毛利率）
         + 现金流质量（ocf_to_profit，对「有利润无现金」惩罚更重）
         + 负债结构（debt_to_assets 轻量加减）。
    缺失字段：该项不加分也不扣分。
    """
    s = 40.0

    # --- 盈利成长：同比分档 + 负增长单独扣分 ---
    rev_yoy = row.get("revenue_yoy")
    s += _tier_yoy_bonus(rev_yoy)
    if rev_yoy is not None and rev_yoy < 0:
        s -= 5.0

    np_yoy = row.get("netprofit_yoy")
    s += _tier_yoy_bonus(np_yoy)
    if np_yoy is not None and np_yoy < 0:
        s -= 10.0

    # --- 盈利质量：ROE + 毛利率 ---
    s += _roe_bonus(row.get("roe"))
    s += _gross_margin_bonus(row.get("grossprofit_margin"))

    # --- 现金流质量（优先已计算的 ocf_to_profit，无则跳过）---
    s += _ocf_bonus_penalty(
        row.get("ocf_to_profit"),
        np_yoy,
        row.get("netprofit"),
    )

    # --- 资产负债结构 ---
    s += _debt_bonus(row.get("debt_to_assets"))

    return round(max(0.0, min(100.0, s)), 1)


# 别名，便于文档/外部引用与「compute_fundamental_score」一致
compute_fundamental_score = calc_fundamental_score


def brief_reason(row, positive=True) -> str:
    parts = []
    ry, ny = row.get("revenue_yoy"), row.get("netprofit_yoy")
    if pd.notna(ry) and pd.notna(ny) and ry > 15 and ny > 15:
        parts.append("营收利润双高增")
    elif (pd.notna(ry) and ry < 0) or (pd.notna(ny) and ny < 0):
        parts.append("成长偏弱")
    if pd.notna(row.get("roe")) and row["roe"] >= 10:
        parts.append("ROE尚可")
    if pd.notna(row.get("ocf_to_profit")) and row["ocf_to_profit"] >= 0.8:
        parts.append("现金流匹配利润")
    if pd.notna(row.get("n_cashflow_act")) and row["n_cashflow_act"] < 0:
        parts.append("经营现金流为负")
    return " + ".join(parts[:3]) if parts else ("财务数据不完整或中性" if positive else "需结合财报复核")


def risk_reason(row) -> str:
    parts = []
    if pd.notna(row.get("netprofit_yoy")) and row["netprofit_yoy"] < 0:
        parts.append("利润同比下滑")
    if pd.notna(row.get("revenue_yoy")) and row["revenue_yoy"] < 0:
        parts.append("营收同比下滑")
    if pd.notna(row.get("ocf_to_profit")) and row["ocf_to_profit"] < 0.3:
        parts.append("现金流/利润匹配弱")
    if pd.notna(row.get("basic_eps")) and row["basic_eps"] <= 0:
        parts.append("每股收益偏弱")
    return "；".join(parts[:3]) if parts else "综合评分偏低"


def fmt_pct(v) -> str:
    return "—" if v is None or (isinstance(v, float) and pd.isna(v)) else f"{v:.1f}%"


def fmt_num(v, digits=2) -> str:
    return "—" if v is None or (isinstance(v, float) and pd.isna(v)) else f"{v:.{digits}f}"


def build_markdown(df: pd.DataFrame) -> str:
    n = len(df)
    strong = int((df["fundamental_score"] >= SCORE_STRONG).sum())
    weak = int((df["fundamental_score"] < SCORE_WEAK).sum())
    mid = n - strong - weak

    lines = [
        "# 股票池财务体检报告",
        "",
        f"> 生成时间：{pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')} | 数据来源：Tushare Pro",
        "",
        "## 总览",
        "",
        f"- 股票池共 **{n}** 家公司。",
        f"- 业绩支撑较强（score ≥ {SCORE_STRONG}）：**{strong}** 家。",
        f"- 中性（{SCORE_WEAK}–{SCORE_STRONG - 1}）：**{mid}** 家。",
        f"- 偏概念/财务偏弱（score < {SCORE_WEAK}）：**{weak}** 家。",
        "- 规则评分仅供参考，缺失字段会导致分数偏低。",
        "",
        "## 业绩支撑较强（前 10 名）",
        "",
    ]
    for _, r in df.nlargest(10, "fundamental_score").iterrows():
        lines.append(
            f"- **{r['ts_code']} {r['name']}** | score **{r['fundamental_score']}** | {brief_reason(r)}"
        )

    lines.extend(["", "## 需要警惕「概念强于业绩」的公司", ""])
    weak_df = df[df["fundamental_score"] < SCORE_WEAK]
    if weak_df.empty:
        weak_df = df.nsmallest(8, "fundamental_score")
    else:
        weak_df = weak_df.nsmallest(10, "fundamental_score")
    for _, r in weak_df.iterrows():
        lines.append(
            f"- **{r['ts_code']} {r['name']}** | score **{r['fundamental_score']}** | {risk_reason(r)}"
        )

    lines.extend(["", "## 全量摘要表", ""])
    cols = [
        "ts_code", "name", "latest_report_period", "revenue_yoy", "netprofit_yoy",
        "roe", "grossprofit_margin", "ocf_to_profit", "debt_to_assets", "fundamental_score",
    ]
    lines.append("| " + " | ".join(cols) + " |")
    lines.append("| " + " | ".join(["---"] * len(cols)) + " |")
    for _, r in df.sort_values("fundamental_score", ascending=False).iterrows():
        lines.append(
            "| "
            + " | ".join([
                str(r["ts_code"]), str(r["name"]), str(r.get("latest_report_period") or "—"),
                fmt_pct(r.get("revenue_yoy")), fmt_pct(r.get("netprofit_yoy")),
                fmt_pct(r.get("roe")), fmt_pct(r.get("grossprofit_margin")),
                fmt_num(r.get("ocf_to_profit")), fmt_pct(r.get("debt_to_assets")),
                fmt_num(r.get("fundamental_score"), 1),
            ])
            + " |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    codes = [c for c, _ in CANDIDATE_STOCKS]
    print(f"股票池 {len(codes)} 只，开始抓取（间隔 {API_SLEEP_SEC}s）…")
    pro = init_pro()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    rows = []
    for i, code in enumerate(codes, 1):
        print(f"[{i}/{len(codes)}] {code} {STOCK_NAME_MAP.get(code, '')}")
        try:
            rows.append(fetch_one_stock(pro, code))
        except Exception as e:
            print(f"  warning: {code} 失败: {e}")
            rows.append({"ts_code": code, "name": STOCK_NAME_MAP.get(code, "")})

    df = pd.DataFrame(rows)
    df["fundamental_score"] = df.apply(lambda s: calc_fundamental_score(s.to_dict()), axis=1)
    df = df.sort_values("fundamental_score", ascending=False)
    df.to_csv(CSV_PATH, index=False, encoding="utf-8-sig")
    MD_PATH.write_text(build_markdown(df), encoding="utf-8")

    print(f"\nCSV: {CSV_PATH}")
    print(f"Markdown: {MD_PATH}")
    print(f"共 {len(df)} 行\nTop 10:")
    for _, r in df.head(10).iterrows():
        print(f"  {r['ts_code']} {r['name']}: {r['fundamental_score']}")


if __name__ == "__main__":
    main()
