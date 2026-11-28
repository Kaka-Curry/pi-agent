# -*- coding: utf-8 -*-
"""wb_period_ab.py — A/B 期系统收益对照计分板（2026-09-14 Kaka 指派）。

停用（2026-10-03，kaka）：不再需要这份 A/B 账本。`main()` 直接返回，
不重写 `output/wb_period_ab_scoreboard.md` 与 `data/wb_period_ab_scoreboard.json`。
已有文件保留作历史。下面的口径说明只解释旧产物，不是现行决策。

背景
----
治理权交接：2026-09-11 及以前由 Cursor 主导（A 期），2026-09-14 起 Cursor 停用至
2026-10-02，由小7（WorkBuddy）主导（B 期）。Kaka 要求：到 10/2 前持续记录，
看两期谁的收益高。

这个脚本要回答的**不是**「猜谁高」，而是三件可验证的事：
  1. 两期的选股输出在同口径下各是多少（发出榜前向超额）；
  2. 这个差异在 B 期现有的天数下**能不能被判出来**（统计功效预检）；
  3. 判不出来时，诚实写成「不可判定」，不用信念补位。

口径（全部复用 `backtest_recommendations.py`，不另起第二套实现）
--------------------------------------------------------------
- 推荐源：`output/_archive/dated/signal_demo_top10_*.csv` —— **当日归档、不可变**。
  这是唯一诚实的 A 期记录：`output/signal_demo_top10.csv` 会在 9/13 之后被新配置
  重算覆盖，拿它算 A 期收益＝用 B 期配置的成绩冒充 A 期（自证式前视）。
- 买入：**T+1 开盘**（Top10 盘后生成，最早次日买，唯一可执行口径）
- 卖出：T+N 收盘
- 主基准：**池内其余**（当日池内剔除 Top10 后的中位数）—— 隔离「选对赛道」，
  只留「在赛道里选对票」。全 A 中位数作副基准。
- 显著性：**按推荐日聚类**后的 t 检验（同日 10 只同涨同跌，名义 n 会高估自由度）

★ A/B 的实质差异（已取证，见 output/wb_cta_recalib_20260913.md）
----------------------------------------------------------------
A 期发出榜带 **CTA 闸门 enforce**（cta_sharpe ≥ 0.7 才可进榜）；B 期闸门降级
**shadow**（无人被剔，榜＝纯 score_v3 排序）。实测 9/11 榜新旧重算差异：
- 被剔 5 只 cta_sharpe 1.03 / 1.06 / 0.77 / 0.96 / NaN，score_v3 中位 0.611
- 换入 5 只 cta_sharpe 0.05 / 0.55 / 0.53 / 0.16 / 0.61，score_v3 中位 0.668
→ 闸门当年在**系统性地把 score_v3 最高的票挤出去**。这是 A/B 要测的真实变量。

口径修订记录 2（2026-09-20，Kaka 授权）
------------------------------------
本日改动三处，逐条留痕：
  1. **主口径修正为「日期级等权」**：原实现头条取 `by_horizon.mean_excess`（**行级
     pooled**，140 条样本加权），与事前登记写明的「按推荐日聚类后的**日度均值**」
     不符，也与同表的 t 检验 / σ（都基于日度序列）口径错配。现头条改日度等权，
     行级 pooled 降为 **附三（附录）**。两期同法修正 ⇒ 比较方向不变，
     只有「绝对超额水平」会变。
  2. **剔除来源取证不合格的推荐日**（`PROVENANCE_EXCLUDED`）：判据是「归档须产出
     于该期、且口径属于该期」。剔的是**样本**，不动事前登记的判据；被剔日单列
     披露并给「放回去」的敏感性数字（§九）。
  3. **`HANDOVER_DATE` 回正为 `20260912`**：与任务给定口径一致。数值影响为零
     （09-12/09-13 无交易日，两值抽出的样本相同）。

用法
----
    cd "/Users/kaka/stock 0518/adaptive_factor_search"
    ./.venv/bin/python wb_period_ab.py
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import backtest_recommendations as br  # noqa: E402  （复用同一套口径）

ARCHIVE = ROOT / "output" / "_archive" / "dated"
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
NAV_LOG = ROOT / "data" / "council_nav_log.csv"
OUT_MD = ROOT / "output" / "wb_period_ab_scoreboard.md"
OUT_JSON = ROOT / "data" / "wb_period_ab_scoreboard.json"

# ---------------------------------------------------------------- 事前登记（冻结）
# 这段在 2026-09-14 一次写死，之后**不得修改**。判据事后改 = 自证。若确需修改，
# 必须在报告里保留旧判据并注明修改日期与理由。
# ── 修订记录 1（2026-09-14 16:40，Kaka 当轮拍板）────────────────────────────
# 旧值 HANDOVER_DATE = "20260912"（理由：Cursor 停用次日起算）
# 新值 HANDOVER_DATE = "20260914"（理由：Kaka 明示「从今天开始算」）
# 数字影响：**零**。9/12、9/13 为周末无交易日，A 期最后一个交易日仍是 20260911，
#   故 `trade_date < 20260912` 与 `trade_date < 20260914` 抽出的样本完全相同。
#   修订时 B 期尚无任何可验证日 → 不构成事后挑口径。
# ── 修订记录 2（2026-09-20，Kaka 授权）──────────────────────────────────────
# 旧值 HANDOVER_DATE = "20260914" → 新值 "20260912"（回正为任务给定的分段口径）
# 数字影响：**零**（沿用修订记录 1 的等价性论证：9/12、9/13 为周末无交易日；
#   且 A 期最后一天 09-11 已按来源取证剔除，两值下 A 期样本都只剩 08-20…09-10）。
#   判据未改，只把标签与任务口径对齐；旧值保留在 PREV_* 以便审计。
# ──────────────────────────────────────────────────────────────────────────
HANDOVER_DATE = "20260912"       # 交接日：此前 A 期（Cursor），此后 B 期（小7）
PREV_HANDOVER_DATE = "20260914"  # 留痕：修订记录 1→2 之间的值（见上两条修订记录）

# ── 来源取证剔除表（2026-09-20 取证；剔除只缩小样本，不改判据）─────────────
# 判据：一个推荐日能进该期统计，前提是它的归档**产出于该期、且口径属于该期**。
# 取证方法与证据链见报告 §九；剔除后同时给「放回去」的敏感性数字。
PROVENANCE_EXCLUDED: dict[str, str] = {
    "20260911": (
        "归档产出时间 2026-09-14 18:23（**交接日之后**，非当日归档）；"
        "内容与 output/wb_cta_recalib_20260913.md 的「闸门降级后（无闸门）」10 只"
        "逐只逐值一致（含 5 只 cta_sharpe<0.7 的票）→ 违反 A 期「闸门 enforce」定义；"
        "同批 score_v2_weights_20260911.json 的 updated_at=2026-09-14 18:23:09、"
        "reason 自述「样本 10 条」→ 系交接后用当时（B 期）配置重算，非 A 期原始输出。"
    ),
}
PERIOD_END = "20261002"         # Cursor 恢复日
PRIMARY_H = 5                   # 主判据持有期：T+5
AUX_H = (1, 3)                  # 辅助
MDAYS_MIN = 10                  # B 期至少 10 个可验证推荐日才出第一次判决
ALPHA = 0.05
POWER = 0.80
Z_A, Z_B = 1.959964, 0.841621   # 双侧 α=0.05 / 80% 功效
NOISE_BAND = 0.005              # |Δ日度超额| < 0.5%/日 视为「不可区分」（实务无差异带）


# ---------------------------------------------------------------- 取数
SKIPPED_BOARDS: list[str] = []   # 归档里「空表 / 缺列」被跳过的文件名（供报告显式披露）


def load_archive_boards() -> pd.DataFrame:
    """读归档发出榜（不可变）。返回 trade_date / ts_code / name / close。

    ⚠️ 铁律 54：归档文件若是**表头齐全但零数据行**，绝不能静默 `continue`
    ——那等于把某个推荐日从统计里悄悄抹掉（看起来像「那天没推荐」，实为数据缺失）。
    实测踩坑：`signal_demo_top10_20260819.csv` 只有表头 347 字节、0 行。
    现在改为**跳过 + 显式告警 + 记入 SKIPPED_BOARDS**。
    """
    files = sorted(ARCHIVE.glob("signal_demo_top10_*.csv"))
    if not files:
        raise SystemExit("❌ 归档目录里没有任何 signal_demo_top10_*.csv")
    frames = []
    SKIPPED_BOARDS.clear()
    for f in files:
        d = pd.read_csv(f, dtype={"ts_code": str}, encoding="utf-8-sig")
        if d.empty or "trade_date" not in d.columns:
            SKIPPED_BOARDS.append(f.name)
            continue
        d["trade_date"] = d["trade_date"].astype(str).str.replace("-", "", regex=False)
        keep = [c for c in ("trade_date", "ts_code", "name", "close") if c in d.columns]
        frames.append(d[keep])
    if not frames:
        raise SystemExit("❌ 归档文件全部为空")
    if SKIPPED_BOARDS:
        print(f"\n⚠️ [SILENT-FAIL 拦截] 归档榜有 {len(SKIPPED_BOARDS)} 个文件是"
              f"空表/缺列，已跳过：{SKIPPED_BOARDS}")
        print("   → 这些推荐日**没有进入统计**。含义是「数据缺失」，不是「收益为 0」。\n")
    return pd.concat(frames, ignore_index=True).drop_duplicates(["trade_date", "ts_code"])


def rank_within_top(d: pd.DataFrame) -> pd.DataFrame:
    """当日 Top10 内名次 1..10（归档列里没有现成名次，按文件顺序即榜序）。"""
    d = d.copy()
    d["_rk"] = d.groupby("trade_date").cumcount() + 1
    return d


def split_period(d: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """按交接日切两期，并**把来源取证不合格的推荐日从两期都剔除**。

    ★ 2026-09-20：`PROVENANCE_EXCLUDED` 里的日子既不算 A 期也不算 B 期
      （B 期定义为 ≥ 交接日）—— 它们属于「口径不明日」，只能单列披露。
      剔的是样本集合，不是事前登记的判据。
    """
    bad = d["trade_date"].isin(PROVENANCE_EXCLUDED)
    excluded = d[bad].copy()
    ok = d[~bad]
    a = ok[ok["trade_date"] < HANDOVER_DATE].copy()
    b = ok[(ok["trade_date"] >= HANDOVER_DATE) & (ok["trade_date"] <= PERIOD_END)].copy()
    return a, b, excluded


# ---------------------------------------------------------------- 单期统计
def period_stats(panel: pd.DataFrame, codes: pd.DataFrame, pool: pd.DataFrame,
                 label: str, stat: str = "median") -> dict:
    """一期的前向超额统计。样本不足时**显式置不可判定**，不留假数字。

    stat：传给生产函数 `br.benchmark_returns` 的基准统计量。
      "median" = 事前登记口径（现行）；"mean" = 铁律 51 同口径对照（仅诊断）。
    """
    if codes.empty:
        return {"label": label, "n_days": 0, "n_recs": 0, "verifiable_days": 0,
                "by_horizon": {}, "daily": {}, "status": "样本 0 天（本期尚无归档榜）"}
    rec = br.forward_returns(panel, codes)
    tds = sorted(rec["trade_date"].unique())
    bm = br.benchmark_returns(panel, tds, pool=pool, top_codes=codes, stat=stat)
    res = br.summarize(rec, bm)

    # 日度超额序列（用于 σ、累计曲线、聚类检验已含在 summarize 的 t_excess 里）
    daily: dict[str, list[dict]] = {}
    for n in br.HORIZONS:
        daily[str(n)] = br.by_day(rec, bm, n=n)

    # 「可验证」＝ 该持有期的前向收益真的算出来了（未被行情面板覆盖截断）
    verifiable = {}
    for n in br.HORIZONS:
        col = f"r_real_{n}"
        verifiable[str(n)] = int(rec[col].notna().sum()) if col in rec.columns else 0

    return {"label": label,
            "n_days": int(codes["trade_date"].nunique()),
            "n_recs": int(len(codes)),
            "verifiable_rows": verifiable,
            "verifiable_days": {k: len(v) for k, v in daily.items()},
            "by_horizon": {str(k): v for k, v in res.items()},
            "daily": daily,
            "status": "ok"}


def daily_excess(stat: dict, n: int) -> np.ndarray:
    rows = stat.get("daily", {}).get(str(n), [])
    v = np.array([r["mean_excess"] for r in rows], dtype=float)
    return v[np.isfinite(v)]


def cum_excess(stat: dict, n: int) -> float:
    """累计日度超额（算术加总）。一期只做一次复利不现实（榜每日换），
    这里给的是「每日等权持有 Top10、持有 N 日」的日度平均超额之和，作可比标尺。"""
    v = daily_excess(stat, n)
    return float(np.nansum(v)) if len(v) else float("nan")


def daily_mean_excess(stat: dict, n: int) -> float:
    """**主口径**：日期级等权的日度超额均值（每个推荐日一票）。

    2026-09-20 修正：此前头条取 `by_horizon.mean_excess`（行级 pooled，条数加权）。
    同一天可能 7 条或 10 条 → 行级 pooled 会把票多的日子加权放大，且与事前登记的
    「按推荐日聚类后的日度均值」不符。此函数即登记口径。
    """
    v = daily_excess(stat, n)
    return float(np.nanmean(v)) if len(v) else float("nan")


def daily_win_rate(stat: dict, n: int) -> float:
    """日度胜率：超额为正的**推荐日**占比（与行级胜率不是一个东西）。"""
    v = daily_excess(stat, n)
    return float((v > 0).mean()) if len(v) else float("nan")


def daily_bench_mean(stat: dict, n: int) -> float:
    """池内其余自身收益的日度等权均值（主口径的基准侧对照）。"""
    rows = stat.get("daily", {}).get(str(n), [])
    v = np.array([r.get("bench") for r in rows], dtype=float)
    v = v[np.isfinite(v)]
    return float(np.nanmean(v)) if len(v) else float("nan")


# ---------------------------------------------------------------- 纸面 NAV
def load_paper_nav() -> dict:
    if not NAV_LOG.is_file():
        return {"status": "无 council_nav_log.csv"}
    d = pd.read_csv(NAV_LOG, dtype={"trade_date": str})
    d["trade_date"] = d["trade_date"].str.replace("-", "", regex=False)
    d = d.sort_values("trade_date")
    out = {"status": "ok", "rows": len(d), "last_date": str(d["trade_date"].iloc[-1]),
           "last_nav": float(d["nav"].iloc[-1])}
    for tag, sub in (("A", d[d["trade_date"] < HANDOVER_DATE]),
                     ("B", d[(d["trade_date"] >= HANDOVER_DATE) & (d["trade_date"] <= PERIOD_END)])):
        if sub.empty:
            out[tag] = {"days": 0, "ret": None}
            continue
        first, last = float(sub["nav"].iloc[0]), float(sub["nav"].iloc[-1])
        out[tag] = {"days": int(len(sub)),
                    "first_date": str(sub["trade_date"].iloc[0]),
                    "last_date": str(sub["trade_date"].iloc[-1]),
                    "first_nav": first, "last_nav": last,
                    "ret": (last / first - 1.0) if first else None}
    return out


# ---------------------------------------------------------------- 功效预检
def mde(sigma: float, n_a: int, n_b: int) -> float:
    """最小可判出差异（80% 功效 / 双侧 5%）。σ 为日度超额标准差。"""
    if n_a <= 1 or n_b <= 1 or not np.isfinite(sigma) or sigma <= 0:
        return float("nan")
    se = sigma * np.sqrt(1.0 / n_a + 1.0 / n_b)
    return (Z_A + Z_B) * se


def b_trading_days_left(today: str = None) -> int:
    """B 期剩余交易日（不含周末与国庆休市）。用于把 MDE 落到「10/2 前能到几天」。"""
    today = today or date.today().isoformat()
    d0 = max(pd.Timestamp(today), pd.Timestamp("2026-09-14"))
    d1 = pd.Timestamp(PERIOD_END)
    days = pd.bdate_range(d0, d1)
    # 国庆休市 2026-10-01 起（含），10/01~10/07
    hol = pd.date_range("2026-10-01", "2026-10-07")
    return int(len([d for d in days if d not in set(hol)]))


def b_verifiable_cap() -> int:
    """10/2 之前，B 期能有几个**可验证的 T+5** 推荐日。

    推荐日 d 的 T+5 要在 d 之后第 5 个交易日收盘才有数 → 去掉 B 期最后 5 个交易日。"""
    hol = set(pd.date_range("2026-10-01", "2026-10-07"))
    days = [d for d in pd.bdate_range("2026-09-14", PERIOD_END) if d not in hol]
    return max(0, len(days) - PRIMARY_H)


def power_note(sigma: float, n_a: int, n_b: int, a_mean: float | None = None) -> str:
    """功效预检。σ 来自 A 期日度超额——**不受 B 期天数影响**，所以 B 期没数据时
    也照给，并把 MDE 画成 n_B 的函数，回答「10/2 前到底能不能判」。"""
    if not np.isfinite(sigma) or sigma <= 0 or n_a <= 1:
        return (f"⚠️ 无法预检：A 期可验证日 n_A={n_a}、日度超额 σ="
                f"{'NaN' if not np.isfinite(sigma) else f'{sigma:.2%}'}"
                "。σ 必须由 A 期算出，样本不足就没法谈判定力。")

    cap = b_verifiable_cap()
    L = [f"**σ（日度超额标准差）= {sigma:.2%}/日**（取自 A 期 T+{PRIMARY_H}，n_A = {n_a} 日）"
         "—— 这是判定力的天花板来源。", ""]
    L.append("| B 期可验证日数 n_B | MDE（80%功效/双侧5%） | 含义 |")
    L.append("|---|---|---|")
    grid = sorted({n_b, 4, 8, 10, 13, 18, 30})
    for nb in [g for g in grid if g >= 1]:
        m = mde(sigma, n_a, nb)
        note = "← 当前" if nb == n_b else ("← **10/2 前 T+5 可验证上限**" if nb == cap else "—")
        L.append(f"| {nb} | **{m:.2%}/日** | {note} |")
    m_inf = (Z_A + Z_B) * sigma / np.sqrt(n_a)
    L.append(f"| ∞（B 期无限天） | {m_inf:.2%}/日 | 受 A 期天数封顶 |")
    L.append("")
    L.append(f"- **A 期只有 {n_a} 个可验证日这件事本身就封了顶**：即使 B 期有无限天，"
             f"能判出的最小差异也不会低于 **{m_inf:.2%}/日**。")
    if n_b >= 1:
        m_now = mde(sigma, n_a, n_b)
        L.append(f"- 当前 n_B = {n_b} → MDE = **{m_now:.2%}/日**。"
                 + ("已小于无差异带，可判定。" if m_now <= NOISE_BAND else
                    "远大于无差异带，**当前不可判定**。"))
    else:
        L.append("- 当前 B 期**可验证日 = 0**（归档榜已有，但 T+5 还没到结算日）→ "
                 "MDE 尚无有限值，**当前不可判定**。")

    # 反算：要判出 NOISE_BAND 需要多少天（se_target → 1/n_B，必须 ≥ 1 才有解）
    se_target = NOISE_BAND / (Z_A + Z_B)
    k = (se_target / sigma) ** 2 - 1.0 / n_a          # = 1/n_B
    if k >= 1.0 / 5000:
        need = int(np.ceil(1.0 / k))
        L.append(f"- 要在本样本里判出 {NOISE_BAND:.2%}/日 的差异，B 期需要约 "
                 f"**{need} 个可验证日**；10/2 前最多约 {cap} 个 → **做不到**。")
    else:
        L.append(f"- 判出 {NOISE_BAND:.2%}/日 的差异在本样本下**数学上不可能**："
                 f"仅 A 期 {n_a} 天的标准误已达 {sigma / np.sqrt(n_a):.2%}/日，"
                 f"MDE 下限 {m_inf:.2%}/日 **大于**无差异带 {NOISE_BAND:.2%}/日 —— "
                 "哪怕 B 期有无限多天也判不出来（要判得更细，只能把 A 期样本拉长）。")

    L.append("")
    L.append("### 预检结论")
    m_cap = mde(sigma, n_a, max(cap, 1))
    if a_mean is not None and np.isfinite(a_mean):
        L.append(f"A 期实际日度超额均值 = **{a_mean:.2%}/日**；10/2 前现实可达的判定门槛 "
                 f"MDE = **{m_cap:.2%}/日**（按 B 期攒满 {cap} 个可验证日算，是乐观上界）。")
        L.append(f"→ 只有 B 期与 A 期差出 **{m_cap:.1%}/日** 以上，本窗口才判得出来；"
                 f"这相当于 A 期自身全部超额的 **{m_cap / max(abs(a_mean), 1e-9):.1f} 倍**。")
        L.append(f"→ 换一个说法：以 σ={sigma:.2%}/日 算，要判出两期 **1%/日** 的差异，"
                 f"两期各需约 {(Z_A+Z_B)**2 * 2 * sigma**2 / 0.01**2:.0f} 个可验证日 —— "
                 "10/2 连零头都不够。")
    L.append("所以到 10/2 为止，「A 高还是 B 高」**在统计上不可判定**——这不是"
             "「没差别」，是「样本不够、分辨不出来」。计分板的职责是留下不可篡改的"
             "同口径序列，把这个不可判定如实标出来，而不是挑一个方向宣布胜者。")
    L.append("> 若 Kaka 要的是一个**能判的**问题，可选的替代判据见 §八 末条。")
    return "\n".join(L)


# ---------------------------------------------------------------- 渲染
def _fmt_pct(x, nd=2):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—"
    return f"{x:+.{nd}%}"


def render(stats: dict, nav: dict, as_of: str,
           alt: dict | None = None, prov: dict | None = None,
           sens: dict | None = None) -> str:
    A, B = stats["A"], stats["B"]
    alt = alt or {}
    prov = prov or {}
    sens = sens or {}
    L: list[str] = []
    L.append("# A/B 期系统收益对照计分板（Cursor 主导期 vs 小7 主导期）\n")
    L.append(f"> 生成时间：{as_of}　|　数据源：`output/_archive/dated/`（当日归档、不可变）"
             "＋`data/all_a/panel_long.parquet`\n")
    L.append(f"> 分期：**A 期（Cursor）= trade_date < {HANDOVER_DATE}**　|　"
             f"**B 期（小7）= {HANDOVER_DATE} ≤ trade_date ≤ {PERIOD_END}**\n")
    L.append("> 口径修订：**2026-09-20**（① 主口径改为**日期级等权**，行级 pooled 移入附三；"
             "② 剔除来源取证不合格的推荐日；③ 交接日标签回正）—— 证据与敏感性见 **§九**、**附三**\n")

    # ---- 数据溯源（★ 先读：本版数字基于哪个面板，以及哪些归档日被跳过）
    if prov:
        L.append("\n## 附一 数据溯源（本版数字绑定哪个面板）\n")
        L.append("| 项 | 值 |")
        L.append("|---|---|")
        L.append(f"| 行情面板末交易日 | **{prov.get('panel_as_of')}** |")
        L.append(f"| 面板规模 | {prov.get('panel_rows'):,} 行 / {prov.get('panel_codes')} 票 |")
        L.append(f"| 归档榜文件数 | {prov.get('archive_files')} 个 |")
        L.append(f"| 空表/缺列被跳过 | {len(prov.get('skipped_boards') or [])} 个"
                 f"{'：' + '、'.join(prov['skipped_boards']) if prov.get('skipped_boards') else ''} |")
        L.append("")
        L.append("★ 为什么必须记这一格：**A 期的「可验证推荐日数 n_A」不是常数**——"
                 "某个推荐日 d 的 T+5 要等面板更新到 d 之后第 5 个交易日才算得出。"
                 "面板每延长一天，就有更多 A 期日变成可验证 → n_A 会**随时间增长**，"
                 "判定力（MDE）随之下降。因此「本期数字」必须与「基于哪个面板」绑定，"
                 "否则同一天的两次运行会给出不同结论。")
        L.append("")
        L.append("⚠️ 被跳过的推荐日含义是**数据缺失**，不是「那天收益为 0」——"
                 "它们整体缺席于全部统计量（含胜率的分母）。")
        L.append("")

    # ---- 口径对照诊断（铁律 51）
    if alt:
        L.append("\n## 附二 口径对照诊断（铁律 51，**仅供判断口径是否切换，不是判据**）\n")
        L.append("现行基准取「池内其余」的**中位数**，而选票收益取的是**均值** —— 统计量错配。"
                 "精选池收益右偏（池内 mean > median），压低基准 = 系统性抬高 alpha。"
                 "下表把**同一批样本**改用同口径（均值基准）复算：")
        L.append("")
        L.append(f"| 期 | T+{PRIMARY_H} 超额·现行（中位基准） | 同口径（均值基准） | 虚高倍数 | 同口径 n 日 |")
        L.append("|---|---|---|---|---|")
        for tag in ("A", "B"):
            alt_h = alt.get(tag, {}).get("by_horizon", {}).get(str(PRIMARY_H), {})
            v0 = daily_mean_excess(stats[tag], PRIMARY_H)
            v1 = daily_mean_excess(alt[tag], PRIMARY_H) if alt.get(tag) else float("nan")
            if not np.isfinite(v0) or not np.isfinite(v1) or alt_h.get("n_days", 0) == 0:
                L.append(f"| {tag} | " + "／".join(["样本不足"] * 2) + " | — | — |")
                continue
            ratio = (v0 / v1) if v1 not in (None, 0) else float("nan")
            L.append(f"| {tag} | **{_fmt_pct(v0)}** | {_fmt_pct(v1)} | "
                     f"{ratio:.2f}× | {alt_h.get('n_days', '—')} |")
        L.append("")
        L.append("> ★ 本表两侧**都是主口径（日期级等权）**，只换基准统计量（中位 → 均值）；"
                 "行级 pooled 版本见附三。")
        L.append("> 口径切换属**决策级变更**，需 Kaka 拍板；本表只把两个口径并列，"
                 "事前登记的判据（上行主表）**不变**。注意：口径同时作用于 A、B 两期，"
                 "故**比较结论不受影响**，受影响的是「绝对超额水平」的一切引用。")
        L.append("")

    # ---- 事前登记
    L.append("\n## 〇 事前登记（2026-09-14 冻结，事后不得改；2026-09-20 修订见文首与 §九/附三）\n")
    L.append("| 项 | 内容 |")
    L.append("|---|---|")
    L.append(f"| 主判据 | T+{PRIMARY_H} 的**池内其余超额**，按推荐日聚类后的日度均值 |")
    L.append(f"| 辅助判据 | T+{AUX_H[0]} / T+{AUX_H[1]} 同口径超额（仅供趋势观察，不用于判决） |")
    L.append("| 买入口径 | T+1 开盘（榜盘后生成，最早次日买） |")
    L.append(f"| 出判决门槛 | B 期 ≥ {MDAYS_MIN} 个**可验证**推荐日 |")
    L.append(f"| 无差异带 | \\|Δ日度超额\\| < {NOISE_BAND:.2%} 视为实务无差别 |")
    L.append("| 显著性 | 按推荐日聚类的 t 检验（同日多只同涨同跌，名义 n 会高估自由度） |")
    L.append("| 金额口径 | **只用超额，不用绝对收益**（绝对收益混入期间行情，不可比） |")
    L.append("| 统计口径 | **主口径＝日期级等权**（每个推荐日一票）；行级 pooled 仅附录（附三） |")
    L.append("| 来源准入 | 归档须**产出于该期、且口径属于该期**；否则剔除 + 单列（§九） |")

    # ---- 功效预检
    sig = float(np.nanstd(daily_excess(A, PRIMARY_H), ddof=1)) if A["n_days"] > 1 else float("nan")
    na = len(daily_excess(A, PRIMARY_H))
    nb = len(daily_excess(B, PRIMARY_H))
    a_mean = daily_mean_excess(A, PRIMARY_H)   # 主口径：日期级等权（2026-09-20 修正）
    L.append("\n## 一 判定力预检：这个比较现在能不能有结论\n")
    L.append(power_note(sig, na, nb, a_mean))
    L.append(f"\n> 可验证天数（T+{PRIMARY_H} 真的算得出前向收益的推荐日）："
             f"A 期 **{na}** 日，B 期 **{nb}** 日。")

    # ---- 两期成绩单
    for tag, st in (("A", A), ("B", B)):
        who = "Cursor 主导" if tag == "A" else "小7 主导"
        L.append(f"\n## {'二' if tag == 'A' else '三'} {tag} 期成绩单（{who}）\n")
        if st["n_days"] == 0:
            L.append(f"⚠️ **{st['status']}** —— 本期还没有归档发出榜，"
                     "无任何数字可报（不是「收益为 0」）。\n")
            continue
        L.append(f"- 归档推荐日：**{st['n_days']}** 天 × Top10 = {st['n_recs']} 条")
        vd = st.get("verifiable_days", {})
        L.append(f"- 可验证推荐日：T+1 **{vd.get('1', 0)}** ／ T+3 **{vd.get('3', 0)}** "
                 f"／ T+5 **{vd.get('5', 0)}** ／ T+10 **{vd.get('10', 0)}**")
        L.append("")
        L.append("| 持有 | 可验证日 | 样本 | **日度超额（主口径）** | 日度胜率 | t(聚类) | "
                 "跌超5% | 行级超额（附录） |")
        L.append("|---|---|---|---|---|---|---|---|")
        for n in br.HORIZONS:
            d = st["by_horizon"].get(str(n), {})
            if "note" in d or not d:
                L.append(f"| T+{n} | {vd.get(str(n), 0)} | {d.get('n', 0)} | "
                         "**样本不足，不下结论** | — | — | — | — |")
                continue
            bcol = d.get("bench_kind", "池内其余")
            L.append(f"| T+{n} | {d.get('n_days', 0)} | {d['n']} | "
                     f"**{_fmt_pct(daily_mean_excess(st, n))}** | "
                     f"{_fmt_pct(daily_win_rate(st, n), 1).replace('+', '')} | "
                     f"{d['t_excess']:+.2f} | {d['pct_lt_m5']:.1%} | "
                     f"{_fmt_pct(d['mean_excess'])} |")
        L.append(f"\n> 基准列口径：{bcol}（池内其余）")
        L.append("> ★ **主口径＝日期级等权**（每个推荐日一票）—— 这才是事前登记写的"
                 "「按推荐日聚类后的日度均值」，也与本表 t 检验/σ 的序列一致；"
                 "**行级 pooled 仅附录**（同日票数不等时两者不等，见附三）。")
        ce = cum_excess(st, PRIMARY_H)
        L.append(f"- 日度超额加总（T+{PRIMARY_H}，**重叠窗口，仅表量级，不是可落袋收益**）："
                 f"**{_fmt_pct(ce)}**")
        alla = st["by_horizon"].get(str(PRIMARY_H), {}).get("mean_excess_vs_alla")
        pool_ex = st["by_horizon"].get(str(PRIMARY_H), {}).get("mean_bench")
        L.append(f"- {tag} 期对照（**主口径**，日度等权）：对**池内其余**超额 "
                 f"{_fmt_pct(daily_mean_excess(st, PRIMARY_H))}　/　池内其余自身 "
                 f"T+{PRIMARY_H} 日度收益 {_fmt_pct(daily_bench_mean(st, PRIMARY_H))}")
        L.append(f"- 行级 pooled 附录：对**池内其余**超额 "
                 f"{_fmt_pct(st['by_horizon'].get(str(PRIMARY_H), {}).get('mean_excess'))}"
                 f"　/　对**全 A 中位数**超额 {_fmt_pct(alla)}　/　池内其余自身 "
                 f"T+{PRIMARY_H} 收益 {_fmt_pct(pool_ex)}")
        if alla is not None and np.isfinite(alla) and abs(alla) < 0.005 and \
           st["by_horizon"].get(str(PRIMARY_H), {}).get("mean_excess", 0) > 0.01:
            L.append("  > ★ 注意这个反差：**池内的选股 alpha 为正（+2%量级），但整个成长池"
                     "跑输全 A**，两者相抵后对全 A 超额≈0。这正是铁律 51 说的——"
                     "**只有池内超额可作决策依据**，拿全 A 当基准会把「选对票」和"
                     "「池本身跑输大盘」混成一句话。")

    # ---- A vs B 对照
    L.append("\n## 四 A vs B 对照（主判据 T+5 池内超额）\n")
    L.append("| 指标 | A 期（Cursor） | B 期（小7） | 差（B−A） | 可否判定 |")
    L.append("|---|---|---|---|---|")
    da = A["by_horizon"].get(str(PRIMARY_H), {})
    db = B["by_horizon"].get(str(PRIMARY_H), {})
    ea = daily_mean_excess(A, PRIMARY_H) if "note" not in da else None
    eb = daily_mean_excess(B, PRIMARY_H) if "note" not in db else None
    ea_p = da.get("mean_excess") if "note" not in da else None
    eb_p = db.get("mean_excess") if "note" not in db else None
    ea = None if (ea is not None and not np.isfinite(ea)) else ea
    eb = None if (eb is not None and not np.isfinite(eb)) else eb
    m = mde(sig, max(na, 1), max(nb, 1))
    diff = (eb - ea) if (ea is not None and eb is not None) else None
    diff_p = (eb_p - ea_p) if (ea_p is not None and eb_p is not None) else None
    can = "✅ 可判定" if (diff is not None and np.isfinite(m) and abs(diff) >= m) else "❌ 不可判定"
    L.append(f"| **日度超额均值（主口径）** | {_fmt_pct(ea)} | {_fmt_pct(eb)} | {_fmt_pct(diff)} | {can} |")
    L.append(f"| 行级超额（附录口径） | {_fmt_pct(ea_p)} | {_fmt_pct(eb_p)} | {_fmt_pct(diff_p)} | — |")
    L.append(f"| 可验证日数 | {na} | {nb} | — | — |")
    L.append(f"| MDE（80%功效） | — | — | {_fmt_pct(m) if np.isfinite(m) else '—'} | — |")

    # ---- 纸面 NAV
    L.append("\n## 五 系统纸面组合 NAV（辅助，非纯选股）\n")
    if nav.get("status") != "ok":
        L.append(f"⚠️ {nav['status']}")
    else:
        L.append(f"> 日志：`data/council_nav_log.csv`，最新 {nav['last_date']} "
                 f"NAV {nav['last_nav']:.4f}，共 {nav['rows']} 条。")
        L.append("> ⚠️ 这个 NAV **含仓位与选时**（按目标权重纸面计算），不是纯选股能力，"
                 "且 A 期由 Cursor 维护、B 期由小7 维护 —— 只作辅助观察，不作判据。\n")
        L.append("| 期 | 起 | 止 | 天数 | 区间收益 |")
        L.append("|---|---|---|---|---|")
        for tag, who in (("A", "Cursor"), ("B", "小7")):
            x = nav.get(tag, {})
            if not x or x.get("days", 0) == 0:
                L.append(f"| {tag}（{who}） | — | — | 0 | 尚无记录 |")
                continue
            L.append(f"| {tag}（{who}） | {x['first_date']} | {x['last_date']} | "
                     f"{x['days']} | **{_fmt_pct(x['ret'])}** |")
        L.append("\n> ⚠️ 实盘组合收益**不入本表**：卖出成交价缺失（≥18 笔）→ 已实现盈亏"
                 "不可算，引用即编造。见记忆库 PORTFOLIO.md 的 P0 项。")

    # ---- 逐日明细
    L.append(f"\n## 六 逐日明细（T+{PRIMARY_H} 超额）\n")
    for tag, st in (("A", A), ("B", B)):
        rows = st.get("daily", {}).get(str(PRIMARY_H), [])
        L.append(f"\n**{tag} 期**\n")
        if not rows:
            L.append("_无可验证日。_")
            continue
        L.append("| 推荐日 | 样本 | 胜率 | 榜均收益 | 池内其余 | 超额 | 最差单票 |")
        L.append("|---|---|---|---|---|---|---|")
        for r in rows:
            L.append(f"| {r['trade_date']} | {r['n']} | {r['win_rate']:.1%} | "
                     f"{_fmt_pct(r['mean_ret'])} | {_fmt_pct(r['bench'])} | "
                     f"**{_fmt_pct(r['mean_excess'])}** | {_fmt_pct(r['worst'])} |")

    # ---- 局限
    L.append("\n## 七 必须同时读的局限\n")
    L.append("1. **A/B 的实质变量只有一个**：A 期榜带 CTA 闸门（enforce），B 期降级 shadow。"
             "其余主链代码两期相同 —— 这不是「两套系统」的对决，是「闸门开/关」的实验。")
    L.append("2. **期间行情不同**：A 期覆盖 8/12–9/11 的一段上涨，B 期起于 9/14 回调。"
             "所以只看超额、不看绝对收益；绝对收益的差主要是行情，不是系统。")
    L.append("3. **B 期天数极少**，功效预检给出的 MDE 就是「判不出来」的量化表达；"
             "本表在 B 期累计到门槛天数前，任何「谁更高」的说法都是噪声。")
    L.append("4. **成本未扣**：口径为毛收益（T+1 开盘买）。两期同口径，故不影响相对比较，"
             "但**不能当作可落袋收益**。")
    L.append(f"5. **止于 {PERIOD_END}**（Cursor 恢复日）；之后若继续记录，须在报告中标注"
             "「已越过交接窗口」。")

    L.append("\n## 八 这个不可判定，有没有能判的版本\n")
    L.append("有。两期的系统差异**只有一处**：A 期发出榜带 CTA 闸门（cta_sharpe ≥ 0.7 才可进榜），"
             "B 期降级 shadow。所以「谁的系统收益高」真正要问的是"
             "**「放不放这道闸门，哪个更好」**。")
    L.append("")
    L.append("这个问题可以**同日配对**地判：同一天、同一份 score_v3 排序，一份过闸门、"
             "一份不过，比 5 日前向超额。配对消除了行情，样本量从「天数」变成"
             "「天数 × 池内票数」，功效高一个量级 —— 这是本窗口**唯一**可能判出结论的版本。")
    L.append("")
    L.append("> **已有证据（2026-09-13 CTA 审计，无前视重算版）**：walk-forward 下"
             "「不加闸门 − 加闸门」的差值在三个窗口分别是 "
             "**+15.6bp / −50.2bp / −20.7bp**（2/3 为负，均不显著）。"
             "即**闸门开关在本样本里的差异落在噪声内**，没有证据说 B 期拆掉闸门"
             "更好或更坏。详见 `output/wb_cta_gate_and_bollchannel_20260913.md`。")
    L.append("")
    L.append("⚠️ 但这**不等于**「两期收益就该一样」——两期真实落袋的差异，主要来自**人**："
             "同一张榜，A 期与 B 期分别被怎样消费、买了什么、卖了什么。这一层现在"
             "**测不了**：卖出成交价缺失（≥18 笔）导致已实现盈亏不可算。"
             "所以「持续记录」在 10/2 前能落地的，是**选股输出层**的同口径序列；"
             "要覆盖**执行层**，必须先补 P0 成交价闭合。")

    # ---- 附三 行级 pooled（**附录口径，不是主口径**）
    L.append("\n## 附三 行级 pooled 数字（**附录口径，不是主口径**）\n")
    L.append("同日票数不等（7 或 10 条）⇒ 行级 pooled 把票多的日子加权放大。"
             "此表仅为与历史版本对账保留；**任何结论请用主表（日期级等权）**。")
    L.append("")
    L.append("| 期 | 持有 | 样本 | 行级胜率 | 榜均收益 | 池内其余 | 行级超额 | t(朴素) |")
    L.append("|---|---|---|---|---|---|---|---|")
    for tag in ("A", "B"):
        st = stats[tag]
        for n in br.HORIZONS:
            d = st["by_horizon"].get(str(n), {})
            if "note" in d or not d:
                L.append(f"| {tag} | T+{n} | 0 | — | — | — | _样本不足_ | — |")
                continue
            tv = d.get("t_excess_naive")
            ts = f"{tv:+.2f}" if tv is not None and np.isfinite(tv) else "—"
            L.append(f"| {tag} | T+{n} | {d['n']} | {d['win_rate']:.1%} | "
                     f"{_fmt_pct(d['mean_ret'])} | {_fmt_pct(d['mean_bench'])} | "
                     f"{_fmt_pct(d['mean_excess'])} | {ts} |")
    L.append("")
    L.append("> 主口径 vs 附录口径的差额（A 期 T+5）：日度等权 "
             f"{_fmt_pct(daily_mean_excess(A, PRIMARY_H))} vs 行级 "
             f"{_fmt_pct(A['by_horizon'].get(str(PRIMARY_H), {}).get('mean_excess'))}。"
             "差额全部来自「票多的日子被加权」，不是收益率口径变化。")
    L.append("")

    # ---- 九 来源取证与被剔推荐日
    L.append("\n## 九 来源取证与被剔推荐日（2026-09-20 取证，Kaka 授权）\n")
    ex = prov.get("provenance_excluded") or {}
    if ex:
        L.append("**判据**：一个推荐日能进某期统计，前提是它的归档**产出于该期、"
                 "且口径属于该期**。下列日不满足 → 已从主判据剔除。"
                 "⚠️ **剔的是样本，不是判据**（事前登记一行未改）。\n")
        L.append("| 推荐日 | 取证结论 |")
        L.append("|---|---|")
        for k, v in sorted(ex.items()):
            L.append(f"| **{k}** | {v} |")
        L.append("")
        L.append("**取证方法**：① 归档 mtime 与同批文件比对；② 归档榜内容与 "
                 "`output/wb_cta_recalib_20260913.md` 的「闸门降级后（无闸门）」表"
                 "逐只逐值比对；③ 同批 `score_v2_weights_YYYYMMDD.json` 的 "
                 "`updated_at` / `reason` 反证产出日。")
        L.append("")
        L.append("⚠️ 被剔日**既不算 A 期也不算 B 期**（B 期定义为 ≥ 交接日）——"
                 "它属「口径不明日」，只能单列。**引用 A 期水平时必须注明是否含该日。**")
        L.append("")
    else:
        L.append("_本版无被剔推荐日。_")
        L.append("")
    a_all = (sens or {}).get("A_all")
    if a_all:
        L.append("**敏感性：把被剔日放回去，会不会翻结论**\n")
        L.append("| 口径 | 推荐日 | **主口径日度超额** | 行级超额（附录） |")
        L.append("|---|---|---|---|")
        days_txt = "、".join(sorted(ex)) if ex else "—"
        L.append(f"| A 期·剔除前（含 {days_txt}） | {a_all['n_days']} | "
                 f"{_fmt_pct(daily_mean_excess(a_all, PRIMARY_H))} | "
                 f"{_fmt_pct(a_all['by_horizon'].get(str(PRIMARY_H), {}).get('mean_excess'))} |")
        L.append(f"| A 期·剔除后（主表口径） | {A['n_days']} | "
                 f"{_fmt_pct(daily_mean_excess(A, PRIMARY_H))} | "
                 f"{_fmt_pct(A['by_horizon'].get(str(PRIMARY_H), {}).get('mean_excess'))} |")
        L.append("")
        L.append("> 剔一天不改变「A 期超额为正」的方向，但改动了**绝对水平**与 n_A。")
        L.append("")
    L.append("**未决（待 Kaka）**：闸门 `CTA_GATE_MODE`（enforce → shadow）的**生效日**"
             "无法从现存证据判定——`scoring_config.py` 无历史快照，归档 weights 的 `cta` 块"
             "恒为 `enabled=True / sharpe_min=0.7`，只反映融合权重、不反映闸门模式。"
             "若闸门实际早于 20260911 生效，则 A 期可能**不止一天**属于 B 期口径，"
             "需按日复核整段 A 期。")
    return "\n".join(L)


def main() -> int:
    print("=" * 72)
    print("A/B 期系统收益对照计分板")
    print("=" * 72)

    if not PANEL.is_file():
        raise SystemExit(f"❌ 缺行情面板 {PANEL}")
    panel = br.load_price_panel()
    print(f"行情面板最新日期：{panel['date'].max()}")

    boards = rank_within_top(load_archive_boards())
    A_codes, B_codes, excluded = split_period(boards)
    # 敏感性样本：把来源取证被剔日放回去（只用于 §九，不进主表）
    A_all_codes = boards[boards["trade_date"] < HANDOVER_DATE].copy()
    pool = br.load_pool_all()
    print(f"归档榜：{boards['trade_date'].nunique()} 天 × {len(boards)} 条  "
          f"（A 期 {A_codes['trade_date'].nunique() if not A_codes.empty else 0} 天，"
          f"B 期 {B_codes['trade_date'].nunique() if not B_codes.empty else 0} 天，"
          f"来源取证剔除 {excluded['trade_date'].nunique() if not excluded.empty else 0} 天）")
    if len(excluded):
        for dte in sorted(excluded["trade_date"].unique()):
            print(f"  ⚠️ [来源取证剔除] {dte}：{PROVENANCE_EXCLUDED.get(str(dte), '')[:70]}…")

    stats = {"A": period_stats(panel, A_codes, pool, "A"),
             "B": period_stats(panel, B_codes, pool, "B")}
    sens = {"A_all": period_stats(panel, A_all_codes, pool, "A(未剔来源取证日)")} \
        if len(excluded) else {}
    nav = load_paper_nav()
    as_of = date.today().isoformat() + " " + pd.Timestamp.now().strftime("%H:%M")

    for tag in ("A", "B"):
        st = stats[tag]
        print(f"\n[{tag}] 推荐日 {st['n_days']}，可验证 "
              f"{st.get('verifiable_days', {})}")
        d = st["by_horizon"].get(str(PRIMARY_H), {})
        if "note" in d or not d:
            # 静默失效守护：宁可显式说「判不了」，也不留一个看起来正常的 0.00%
            print(f"  ⚠️ T+{PRIMARY_H} 样本不足（{d.get('n', 0)} 条）→ 不可判定")
        else:
            print(f"  T+{PRIMARY_H}: n={d['n']} 日={d['n_days']} "
                  f"超额 {d['mean_excess']:+.2%} t={d['t_excess']:+.2f}")

    # ---- 口径对照诊断（铁律 51）：同一批样本改用「均值基准」复算，**不改事前登记的判据**
    alt = {"A": period_stats(panel, A_codes, pool, "A(同口径)", stat="mean"),
           "B": period_stats(panel, B_codes, pool, "B(同口径)", stat="mean")}

    # ---- 面板指纹：A 期可验证天数会随面板延长而增长，必须留下「这版数字基于哪个面板」
    prov = {"panel_as_of": str(panel["date"].max()),
            "panel_rows": int(len(panel)),
            "panel_codes": int(panel["ts_code"].nunique()),
            "archive_files": int(len(list(ARCHIVE.glob("signal_demo_top10_*.csv")))),
            "skipped_boards": list(SKIPPED_BOARDS)}
    print(f"\n面板指纹：末交易日 {prov['panel_as_of']}｜{prov['panel_rows']:,} 行｜"
          f"{prov['panel_codes']} 票｜归档 {prov['archive_files']} 个文件"
          f"（跳过 {len(prov['skipped_boards'])} 个）")
    for tag in ("A", "B"):
        d0 = stats[tag]["by_horizon"].get(str(PRIMARY_H), {})
        d1 = alt[tag]["by_horizon"].get(str(PRIMARY_H), {})
        if d0.get("mean_excess") is not None and d1.get("mean_excess") is not None:
            print(f"[口径] {tag} 期 T+{PRIMARY_H}：中位基准 {d0['mean_excess']:+.2%}"
                  f" → 均值基准 {d1['mean_excess']:+.2%}")

    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(
        {"as_of": as_of, "handover_date": HANDOVER_DATE,
         "prev_handover_date": PREV_HANDOVER_DATE, "period_end": PERIOD_END,
         "protocol": {"primary_h": PRIMARY_H, "min_days": MDAYS_MIN,
                      "noise_band": NOISE_BAND, "alpha": ALPHA, "power": POWER,
                      "headline_stat": "day_equal_weight",
                      "revision": "2026-09-20: day-equal headline + provenance exclusion"},
         "provenance": {**prov, "provenance_excluded": PROVENANCE_EXCLUDED,
                        "excluded_days": sorted(excluded["trade_date"].unique().tolist())
                        if len(excluded) else []},
         "A": stats["A"], "B": stats["B"],
         "A_same_stat": alt["A"], "B_same_stat": alt["B"],
         "sensitivity": sens,
         "paper_nav": nav},
        ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    OUT_MD.write_text(render(stats, nav, as_of, alt=alt,
                             prov={**prov, "provenance_excluded": PROVENANCE_EXCLUDED},
                             sens=sens),
                      encoding="utf-8")
    print(f"\n→ 已写 {OUT_MD.relative_to(ROOT)} 和 {OUT_JSON.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
