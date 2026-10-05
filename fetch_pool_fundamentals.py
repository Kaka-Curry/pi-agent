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

# 代理绕过（必需）：Tushare 走明文 HTTP，系统代理会污染响应体（json 解析失败）。
# 导入即生效（设置 NO_PROXY/no_proxy），保证本脚本直接运行时也能连通。
from tushare_secrets import ensure_tushare_no_proxy  # noqa: E402

ensure_tushare_no_proxy()

from universe import CANDIDATE_STOCKS, STOCK_NAME_MAP

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
CSV_PATH = OUTPUT_DIR / "pool_fundamentals_latest.csv"
MD_PATH = OUTPUT_DIR / "pool_fundamentals_report.md"

API_SLEEP_SEC = 0.35
SCORE_STRONG = 65
SCORE_WEAK = 40

# --- 报告期陈旧度：重试间隔（2026-09-15 新增，铁律 88）---
# 由来：`trend_fund_pipeline._needs_fetch` 原先只判「报告期非空 + 分数非空」，
#   ⇒ 任何票只要进过一次 CSV 就**永久免刷**；182/193 只的报告期长期卡在 Q1（4/21 披露），
#   而中报 8/26 早已出。表现是"文件每天重写、mtime 每天新、验收器 0 issues"，
#   只有「报告期」这一个字段是旧的 —— 看得见的检查项之外静默失守。
# 现增陈旧度判据：**记录的报告期 < 按 as-of 推算的应披露最新期** ⇒ 需重抓。
# 下面的间隔是「已判定陈旧、但刚试过」时的冷却期，避免对尚未披露的票每天重复打 API。
REFRESH_RETRY_DAYS = 7

# --- 经营现金流/净利润（ocf_to_profit / ocf_to_or）的单位是「%」，不是倍数 ---
# 与同表 roe / grossprofit_margin 同为百分数口径（如 18.76 = 净利润的 18.76%）。
# 2026-09-15 口径修正：历史实现误按倍数比较（1.0 / 0.5 / 0.8 / 0.3），
# 百分数下「≥1.0」几乎恒成立（当日池 58% 顶格）→ 现金流分档失效、财务分被压扁。
OCF_PCT_MATCH = 80.0     # ≥0.8 倍净利润：现金流匹配利润（brief_reason）
OCF_PCT_STRONG = 100.0   # ≥1.0 倍：+10
OCF_PCT_OK = 50.0        # ≥0.5 倍：+5
OCF_PCT_WEAK = 30.0      # <0.3 倍：现金流匹配弱（risk_reason）


def init_pro():
    token = os.environ.get("TUSHARE_TOKEN")
    token_path = ROOT / "tushare_token.txt"
    if not token and token_path.exists():
        token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        raise RuntimeError("未找到 Tushare token，请设置 TUSHARE_TOKEN 或创建 tushare_token.txt")
    return ts.pro_api(token)


def _first_float(*vals):
    """按顺序取第一个「有值」的数（区分 0 与缺失：0.0 是合法值，不得被回退覆盖）。

    2026-09-15：原实现用 `a or b` 取字段回退，字段恰为 0（如经营现金流/净利润=0）
    时会被误判为缺失而换成另一个口径的字段。
    """
    for val in vals:
        f = _safe_float(val)
        if f is not None:
            return f
    return None


def _safe_float(val):
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):  # AUDIT-OK: _safe_float 类型转换助手：返回 None，下游显式判空
        return None


def _latest_row(df: pd.DataFrame, date_col: str = "end_date"):
    if df is None or df.empty:
        return None
    if date_col not in df.columns:
        return df.iloc[0]
    d = df.copy()
    d[date_col] = d[date_col].astype(str)
    return d.sort_values(date_col, ascending=False).iloc[0]


# --- 报告期陈旧度判据（纯函数，2026-09-15；铁律 88：判「有没有」≠ 判「新不新」）---
# A 股法定披露截止（决定 as-of 当日「必须已能看到」的最新报告期）：
#   上年年报 1231 / 当年一季报 0331 → 4/30
#   当年半年报 0630              → 8/31
#   当年三季报 0930              → 10/31
_PERIOD_DEADLINES = (
    ("{y}0331", "{y}-04-30"),
    ("{y}0630", "{y}-08-31"),
    ("{y}0930", "{y}-10-31"),
    ("{y}1231", "{y_plus}-04-30"),
)


def _norm_period(val) -> str | None:
    """报告期归一化为 8 位 YYYYMMDD 字符串；不可解析返回 None（不猜）。"""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "nat"}:
        return None
    if s.endswith(".0"):
        s = s[:-2]
    return s if len(s) == 8 and s.isdigit() else None


def expected_report_period(as_of=None) -> str | None:
    """按法定披露节奏，推算 as_of 当日**应当已披露**的最新报告期（YYYYMMDD）。

    这是判据的基准：记录的报告期 < 本值 ⇒ 数据陈旧，需重抓。
    例：as_of=2026-09-15 ⇒ 20260630（中报截止 8/31 已过）；as_of=2026-04-15 ⇒ 20250930。
    """
    try:
        ts = pd.Timestamp(as_of if as_of is not None else pd.Timestamp.now())
    except (TypeError, ValueError):
        ts = pd.NaT
    if pd.isna(ts):
        # 兜底不得「看起来正常」：as_of 不可解析时退回系统日期，但必须出声，
        # 否则陈旧判定会静默跑在一个错的基准上（铁律 88 的同族风险）。
        ts = pd.Timestamp.now()
        print(
            f"[SILENT-FAIL] as_of={as_of!r} 不可解析 → 应披露期基准回退系统日期 "
            f"{ts.date()}，陈旧判定可能偏离数据日"
        )
    ts = ts.normalize()
    best: str | None = None
    for y in (ts.year - 1, ts.year):
        for period_tpl, deadline_tpl in _PERIOD_DEADLINES:
            period = _norm_period(period_tpl.format(y=y))
            deadline = pd.Timestamp(deadline_tpl.format(y=y, y_plus=y + 1))
            if ts >= deadline and (best is None or period > best):
                best = period
    return best


def is_report_period_stale(recorded_period, as_of=None) -> bool:
    """记录报告期是否落后于「按 as_of 应已披露的最新期」。

    缺失记录期视为陈旧（True）；基准推不出来时返回 False 并**不静默**（调用方打印）。
    """
    exp = expected_report_period(as_of)
    if exp is None:
        print(
            "[SILENT-FAIL] 无法推算应披露报告期（基准缺失）→ 陈旧度判据本轮不生效，"
            "所有票将按旧口径（只判非空）处理，财务池可能继续冻结在旧报告期"
        )
        return False
    cur = _norm_period(recorded_period)
    if cur is None:
        return True
    return cur < exp


def parse_date_loose(val):
    """把 YYYYMMDD / ISO / Timestamp 宽松解析为 Timestamp；不可解析返回 None。"""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "nat"}:
        return None
    if s.endswith(".0"):
        s = s[:-2]
    if len(s) == 8 and s.isdigit():
        return pd.to_datetime(s, format="%Y%m%d", errors="coerce")
    return pd.to_datetime(s, errors="coerce")


def refresh_decision(
    recorded_period,
    recorded_fetch_date=None,
    as_of=None,
    retry_days: int = REFRESH_RETRY_DAYS,
) -> str:
    """**刷新判据的唯一实现**（2026-09-15，铁律 88）。

    返回四态之一，供调用方计数与决策：
      - `missing`  ：记录的报告期本身缺失/不可解析 ⇒ 必须抓
      - `stale`    ：报告期落后于应披露期，且距上次尝试 ≥ retry_days ⇒ 需重抓
      - `cooldown` ：已判定陈旧但刚试过（多为尚未披露）⇒ 冷却期内不重复打 API
      - `fresh`    ：报告期已不落后于应披露期 ⇒ 永不因新鲜度重抓

    ⚠️ 判「有没有」≠ 判「新不新」：原实现只查记录非空，导致任何票进过一次 CSV 即
      **永久免刷**（182/193 只报告期长期卡在 Q1，而中报早已披露）。
    """
    if _norm_period(recorded_period) is None:
        return "missing"
    if is_report_period_stale(recorded_period, as_of):
        last = parse_date_loose(recorded_fetch_date)
        if last is None:
            return "stale"
        now = pd.Timestamp(as_of if as_of is not None else pd.Timestamp.now()).normalize()
        return "stale" if (now - last.normalize()).days >= retry_days else "cooldown"
    return "fresh"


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
        row["basic_eps"] = _first_float(fina_r.get("basic_eps"), fina_r.get("eps"))
        row["roe"] = _safe_float(fina_r.get("roe"))
        row["grossprofit_margin"] = _safe_float(fina_r.get("grossprofit_margin"))
        row["debt_to_assets"] = _safe_float(fina_r.get("debt_to_assets"))
        row["current_ratio"] = _safe_float(fina_r.get("current_ratio"))
        row["quick_ratio"] = _safe_float(fina_r.get("quick_ratio"))
        row["revenue_yoy"] = _first_float(fina_r.get("tr_yoy"), fina_r.get("or_yoy"))
        row["netprofit_yoy"] = _safe_float(fina_r.get("netprofit_yoy"))
        row["dt_netprofit_yoy"] = _safe_float(fina_r.get("dt_netprofit_yoy"))
        row["ocf_to_profit"] = _first_float(fina_r.get("ocf_to_profit"), fina_r.get("ocf_to_or"))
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
            row["revenue"] = _first_float(inc_r.get("revenue"), inc_r.get("total_revenue"))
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
            row["revenue"] = _first_float(inc_r.get("revenue"), inc_r.get("total_revenue"))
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
    经营现金流/净利润（ocf_to_profit，单位 %，非倍数）：
    ≥100% +10；50–100% +5；0–50% 不加不减。
    <0 且净利润为正：-10（利润未兑现为现金）；
    若同时 netprofit_yoy≥50% 再 -5（高增长但现金流为负，概念风险更大）。
    无 ocf 字段则本项 0 分。
    """
    if ocf is None:
        return 0.0
    if ocf >= OCF_PCT_STRONG:
        return 10.0
    if ocf >= OCF_PCT_OK:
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
    if pd.notna(row.get("ocf_to_profit")) and row["ocf_to_profit"] >= OCF_PCT_MATCH:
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
    if pd.notna(row.get("ocf_to_profit")) and row["ocf_to_profit"] < OCF_PCT_WEAK:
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
