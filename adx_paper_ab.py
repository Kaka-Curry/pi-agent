#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ADX overlay —— paper A/B 影子运行（**不改主链**，纯观测）。

背景
----
2026-09-05 实测（adx_overlay_test.py，500 天 / 476 推荐日）：
  Top10 内取 ADX≥20 的最高 3 只 vs Top10 等权：
    毛提升 +58.1 bp/期，t=+2.84，留一法最差 +54.7（>0）
    6/6 参数组净过闸 +8.4~+14.1 bp/天
    置换检验 B=2000：随机挑 3 只期望 +0.5±19.4 bp → p=0.0060
    vol_60d 三层中性化后仍 +50.9~+69.8 bp（非波动率影子）
  但：8 组参数是看到结果后挑的（多重检验，铁律 21），且 2026 贡献 +125bp
  vs 2024 仅 +24bp → **必须先 paper 两周，确认无意外再改主链**（方案 C）。

本脚本做什么
------------
每天（收盘后）跑一次，做**影子记录**：
  A 组 base = 主链 Top10 等权（就是现在真正在跑的东西）
  B 组 adx  = Top10 内 ADX≥thr 取前 k 只（候选新规则）
两组都按 T+1 开盘买 / T+(1+H) 收盘卖的口径记账，收益用**真实价格**回填。

**本脚本不产生任何交易信号、不写回主链任何文件**（除自己的 log/CSV）。
推广进主链是独立决策，需要 Kaka 拍板。

幂等性
------
可以反复运行。已记录的 (signal_date, arm, ts_code) 不会被覆盖；
未成交的记录在价格可得后自动回填。

用法
----
    ./.venv/bin/python adx_paper_ab.py                # 默认回顾最近 20 个交易日
    ./.venv/bin/python adx_paper_ab.py --days 3       # 只跑最近 3 天（快）
    ./.venv/bin/python adx_paper_ab.py --thr 25 --k 3 # 换参数（默认 20/3 = 方案 A）
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
LOG_CSV = ROOT / "data" / "adx_paper_ab.csv"
SUMMARY_JSON = ROOT / "data" / "adx_paper_ab_summary.json"
SUMMARY_MD = ROOT / "output" / "adx_paper_ab.md"

DEFAULT_THR = 20.0       # 方案 A：三年唯一全正的阈值
DEFAULT_K = 3
DEFAULT_H = 4            # 持有期，与 adx_overlay_test 同口径
COST_ONE_WAY_PCT = 0.20  # 单边成本，与 turnover_scan 同口径（百分数）


# ------------------------------------------------------------ 面板与特征
def load_panel_ohlc(panel_path: Path, codes: set[str],
                    start: pd.Timestamp, end: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """行=日期、列=股票的 OHLC 宽表（铁律 17：时间轴必须沿 index 移动）。"""
    d = pd.read_parquet(panel_path)
    d = d[d["ts_code"].isin(codes)].copy()
    d["date"] = pd.to_datetime(d["date"].astype(str), format="%Y%m%d", errors="coerce")
    d = d.dropna(subset=["date"])
    d = d[(d["date"] >= start) & (d["date"] <= end)]
    out = {}
    for col in ["open", "high", "low", "close"]:
        w = d.pivot_table(index="date", columns="ts_code", values=col, aggfunc="last")
        out[col] = w.sort_index()
        assert w.shape[0] > 30, f"{col} 宽表行数异常: {w.shape}"
    common = out["close"].columns
    for k in out:
        out[k] = out[k][common]
    return out


def compute_adx(o: dict[str, pd.DataFrame], n: int = 14) -> pd.DataFrame:
    """Wilder ADX(14)。行=日期、列=股票。带取值范围断言。"""
    h, l, c = o["high"], o["low"], o["close"]
    pc, ph, pl = c.shift(1), h.shift(1), l.shift(1)

    tr = pd.DataFrame(
        np.fmax.reduce([(h - l).values, (h - pc).abs().values, (l - pc).abs().values]),
        index=h.index, columns=h.columns)
    up, dn = h - ph, pl - l
    plus_dm = pd.DataFrame(np.where((up > dn) & (up > 0), up, 0.0),
                           index=h.index, columns=h.columns)
    minus_dm = pd.DataFrame(np.where((dn > up) & (dn > 0), dn, 0.0),
                            index=h.index, columns=h.columns)

    a = 1.0 / n
    atr = tr.ewm(alpha=a, adjust=False).mean()
    pdi = 100 * plus_dm.ewm(alpha=a, adjust=False).mean() / atr.replace(0, np.nan)
    mdi = 100 * minus_dm.ewm(alpha=a, adjust=False).mean() / atr.replace(0, np.nan)
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    adx = dx.ewm(alpha=a, adjust=False).mean()

    # 铁律 17：取值范围断言。ADX 理论域 [0,100]，实际中枢 15~35
    med = float(np.nanmedian(adx.values))
    if not (5.0 <= med <= 60.0):
        raise RuntimeError(f"ADX 中位数异常: {med:.2f}（期望 5~60）→ 疑似算错")
    if np.isnan(adx.values).mean() > 0.6:
        raise RuntimeError("ADX 缺失率 > 60%，拒绝继续")
    print(f"  _sanity adx14 median={med:6.2f} "
          f"nan={np.isnan(adx.values).mean():5.1%} ✅")
    return adx


def forward_view(o: dict[str, pd.DataFrame], h: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """T+1 开盘买 → T+1 起第 h 个交易日收盘卖。返回 (绝对收益, 池内超额)。

    与 indicator_incremental_test.forward_excess 完全同口径：
        buy  = open.shift(-1)
        sell = close.shift(-(1 + h))
    """
    op, cl = o["open"], o["close"]
    buy = op.shift(-1)
    sell = cl.shift(-(1 + h))
    ret = (sell / buy - 1.0).replace([np.inf, -np.inf], np.nan)

    R = ret.values
    valid = ~np.isnan(R)
    n_valid = valid.sum(axis=1, keepdims=True)
    sum_valid = np.nansum(R, axis=1, keepdims=True)
    own = np.where(valid, R, 0.0)
    denom = np.maximum(n_valid - valid.astype(float), 1.0)
    other_mean = (sum_valid - own) / denom
    ex = pd.DataFrame(R - other_mean, index=ret.index, columns=ret.columns)
    return ret, ex


# ------------------------------------------------------------ 主链 Top10
def load_base_full() -> pd.DataFrame:
    """复用主链的加载方式（**不要自己解析日期**——input_data_with_factors.csv
    的 trade_date 是 '2022-01-04' 形式，用 format='%Y%m%d' 会全变 NaT，
    静默得到空集合。铁律 18 同类踩第 3 次）。"""
    import backfill_recommendations as BR
    return BR.load_panel()


def replay_top10(base_full: pd.DataFrame, as_of: pd.Timestamp) -> tuple[list[str], str, float]:
    """重放主链，返回 (Top10 代码列表, 状态, 本次实际施加的滞回加成)。

    2026-09-05 起跟随 live 的换手滞回：base 组必须等于「用户真实拿到的那份
    Top10」，否则 paper 测的就不是真实基线。滞回开关与加成来源都直接复用
    live_primary_picks（signal_demo 用的同一套），保证口径不漂移。
    """
    from backfill_recommendations import replay_one
    try:
        from live_primary_picks import (CARRY_BONUS_ENABLED, CARRY_BONUS_VALUE,
                                        load_prev_picks)
    except Exception as e:
        print(f"⚠️ [paper] 滞回模块导入失败，按无滞回重放：{type(e).__name__}: {e}")
        prev, bonus = set(), 0.0
    else:
        if CARRY_BONUS_ENABLED:
            prev, _ = load_prev_picks(as_of)
            bonus = CARRY_BONUS_VALUE if prev else 0.0
        else:
            prev, bonus = set(), 0.0
    r = replay_one(base_full, as_of, carry_bonus=bonus, prev_codes=prev)
    if r.status != "ok" or r.top is None or r.top.empty:
        return [], r.status, bonus
    col = "ts_code" if "ts_code" in r.top.columns else r.top.columns[0]
    return list(r.top[col].astype(str)), r.status, bonus


# ------------------------------------------------------------ 记账
def pick_adx_arm(codes: list[str], adx_row: pd.Series, thr: float, k: int) -> tuple[list[str], str]:
    """Top10 内按 ADX 挑票。与回测逻辑严格一致。"""
    a = adx_row.reindex(codes).astype(float).dropna()
    elig = a[a >= thr]
    if len(elig) >= k:
        return list(elig.nlargest(k).index), "filtered"
    if len(elig) >= 2:
        return list(elig.index), "partial"
    return list(a.index), "fallback"   # 合格不足 → 等权 Top10，不集中


def upsert(records: list[dict], log: pd.DataFrame) -> pd.DataFrame:
    """幂等写入：已存在的 (signal_date, arm, ts_code) 保留原值。"""
    if not records:
        return log
    new = pd.DataFrame(records)
    if log.empty:
        return new
    key = ["signal_date", "arm", "ts_code"]
    merged = new.merge(log[key].drop_duplicates(), on=key, how="left", indicator=True)
    fresh = merged[merged["_merge"] == "left_only"].drop(columns=["_merge"])
    if fresh.empty:
        return log
    return pd.concat([log, fresh], ignore_index=True)


def _norm_exit_date(v) -> str:
    """`exit_date` 归一化成 8 位 'YYYYMMDD' 字符串；无退场日 → ''。

    2026-09-30 新增。CSV 往返会把看起来像数字的日期列读成 float64（'20260921'
    → 20260921.0），直接 `astype(object)` 会把这个脏值留在审计留痕里。
    兼容：20260921.0 / '20260921' / '2026-09-21' / NaN / None / '' → 'YYYYMMDD' | ''。
    """
    if v is None:
        return ""
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        return ""
    if isinstance(v, float) and not float(v).is_integer():
        return ""                      # 非整数的浮点不是合法交易日，判为未填
    s = str(v).strip().replace("-", "").replace("/", "")
    if s.endswith(".0"):
        s = s[:-2]
    return s if (s.isdigit() and len(s) == 8) else ""


def fill_prices(log: pd.DataFrame, ret: pd.DataFrame, ex: pd.DataFrame,
                dates: pd.DatetimeIndex) -> pd.DataFrame:
    """回填尚未成交的记录。未到期（exit 日无数据）保持 NaN。"""
    if log.empty:
        return log
    log = log.copy()
    for col in ["ret", "pool_excess", "exit_date"]:
        if col not in log.columns:
            log[col] = np.nan
    # 2026-09-30 修正：`exit_date` 是**字符串语义**列（写 'YYYYMMDD' 或 ''），但
    # 从 CSV 回读时若该列**整列为空**，pandas 会把它推断成 float64；随后 line 232
    # 写入 '20260928' 即 `TypeError: Invalid value '20260928' for dtype 'float64'`。
    # 实测自 2026-09-17 起本步几乎每日必挂，并**独立阻断 step 8b 发布**。
    # 根因是「类型由数据内容隐式决定」。这里改为显式声明：字符串列一律 object。
    # 另外做一次归一化（float64 往返会留下 20260921.0 这类脏值，而该列是纯审计
    # 留痕列，全库无消费方，必须人可读）——非空值统一成 8 位 'YYYYMMDD'，空值统一成 ''。
    log["exit_date"] = log["exit_date"].map(_norm_exit_date)
    todo = log["ret"].isna()
    if not todo.any():
        return log
    pos = {d: i for i, d in enumerate(dates)}
    n = 0
    for idx in log.index[todo]:
        sd = pd.Timestamp(log.at[idx, "signal_date"])
        if sd not in pos:
            continue
        code = log.at[idx, "ts_code"]
        if code not in ret.columns:
            continue
        r = ret.iloc[pos[sd]].get(code, np.nan)
        e = ex.iloc[pos[sd]].get(code, np.nan)
        if pd.isna(r):
            continue                      # 还没到期，下次再填
        log.at[idx, "ret"] = float(r)
        log.at[idx, "pool_excess"] = float(e)
        j = pos[sd] + 1 + int(log.at[idx, "hold_h"])
        log.at[idx, "exit_date"] = dates[j].strftime("%Y%m%d") if j < len(dates) else ""
        n += 1
    if n:
        print(f"  回填 {n} 条记录")
    return log


def _turnover(sets: list[set]) -> float:
    vals = [len(a ^ b) / max(len(a | b), 1)
            for a, b in zip(sets[:-1], sets[1:]) if a or b]
    return float(np.mean(vals)) if vals else float("nan")


BACKTEST_PICKS_CSV = ROOT / "data" / "rec_backfill_post_defcon.csv"  # 回测样本边界


def _backtest_last_date() -> str:
    """回测样本的最后一天。paper 里晚于它的日期才算**独立样本**——
    早于它的日期只是回测的重算，零增量信息（2026-09-05 首次运行时的实情）。"""
    try:
        d = pd.read_csv(BACKTEST_PICKS_CSV, usecols=["trade_date"],
                        dtype={"trade_date": str})["trade_date"]
        last = str(d.max())
        if not last or last == "nan":
            raise RuntimeError("回测样本末日为空")
        return last
    except Exception as e:
        # 铁律 9：兜底**必须留痕**。这里静默返回 "" 会让下游
        # 「独立样本数」变成 0，读起来像「全部与回测重叠」，实为「不知道」。
        print(f"  ⚠️ 读回测样本末日失败（{type(e).__name__}: {e}）"
              f"→ 无法判定独立样本，独立性一栏显示 unknown")
        return ""


def summarize(log: pd.DataFrame, h: int) -> dict:
    """按 arm 汇总：已成交记录的收益、池内超额、换手、净收益。"""
    from scipy import stats

    if log is None or log.empty or "ret" not in log.columns:
        return {"hold_h": h, "note": "尚无记录"}
    out = {}
    done = log[log["ret"].notna()]
    # 口径混杂检测：滞回于 2026-09-05 开启，之前的记录无加成。
    # 两种口径混在同一次配对检验里会污染结论，必须显式暴露。
    if "carry_bonus" in log.columns:
        cv = pd.to_numeric(done["carry_bonus"], errors="coerce").fillna(0.0)
        uniq = sorted(set(round(float(x), 4) for x in cv.unique()))
        if len(uniq) > 1:
            out["carry_mixed"] = {
                "values": uniq,
                "periods_by_value": {
                    str(u): int(done[cv.round(4) == u]["signal_date"].nunique())
                    for u in uniq},
                "warning": "⚠️ 已成交记录包含多种滞回口径，配对检验混用了不同策略，"
                           "结论仅供 referenc，达标判定应只看最新口径的那一段",
            }
    for arm, g in log.groupby("arm"):
        d = g[g["ret"].notna()]
        # 每期（signal_date）等权组合
        per = d.groupby("signal_date").agg(ret=("ret", "mean"),
                                           ex=("pool_excess", "mean"))
        n_period = len(per)
        sets = [set(v) for _, v in g.groupby("signal_date")["ts_code"]]
        to = _turnover(sorted(sets, key=lambda s: sorted(s)[0] if s else ""))
        # 净收益：每期换手 × 2 × 单边成本 / 持有天数 → 换算成「每期」
        cost_per_period = to * 2 * (COST_ONE_WAY_PCT / 100.0)
        out[arm] = {
            "n_records": int(len(g)),
            "n_settled": int(len(d)),
            "n_period": int(n_period),
            "mean_ret_bp": float(per["ret"].mean() * 1e4) if n_period else float("nan"),
            "mean_excess_bp": float(per["ex"].mean() * 1e4) if n_period else float("nan"),
            "turnover": to,
            "cost_bp_per_period": float(cost_per_period * 1e4),
            "net_excess_bp": (float(per["ex"].mean() * 1e4 - cost_per_period * 1e4)
                              if n_period else float("nan")),
            "avg_size": float(g.groupby("signal_date")["ts_code"].size().mean()),
        }
    bt_last = _backtest_last_date()

    if {"base", "adx"} <= out.keys():
        b, a = out["base"], out["adx"]
        out["delta_excess_bp"] = a["mean_excess_bp"] - b["mean_excess_bp"]
        out["delta_net_bp"] = a["net_excess_bp"] - b["net_excess_bp"]

        # 配对差（逐期 adx − base），配对 t 检验 + 留一法
        pb = done[done.arm == "base"].groupby("signal_date")["pool_excess"].mean()
        pa = done[done.arm == "adx"].groupby("signal_date")["pool_excess"].mean()
        d = (pa - pb).dropna()
        v = d.values
        if len(v) >= 3:
            tot = v.sum()
            loo = (tot - v) / (len(v) - 1)
            out["paired"] = {
                "n": int(len(v)),
                "mean_bp": float(v.mean() * 1e4),
                "t": float(stats.ttest_1samp(v, 0).statistic),
                "loo_min_bp": float(loo.min() * 1e4),
                "gate_pass": bool(loo.min() > 0 and
                                  stats.ttest_1samp(v, 0).statistic > 2.0),
            }
        # 独立样本：晚于回测样本末日的期数（早于它的只是回测重算，零增量）
        indep = [x for x in d.index if bt_last and str(x) > bt_last]
        out["sample"] = {
            "backtest_last_date": bt_last,
            "n_period_total": int(len(d)),
            "n_period_independent": int(len(indep)),
            "independent_bp": float(d.reindex(indep).mean() * 1e4) if indep else None,
        }
    out["hold_h"] = h
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=20, help="回顾最近 N 个交易日")
    ap.add_argument("--thr", type=float, default=DEFAULT_THR)
    ap.add_argument("--k", type=int, default=DEFAULT_K)
    ap.add_argument("--h", type=int, default=DEFAULT_H)
    ap.add_argument("--rebuild", action="store_true", help="丢弃旧 log 重建（慎用）")
    args = ap.parse_args()

    print(f"[1/5] 加载面板 …")
    import universe
    codes = set(universe.CANDIDATE_TS_CODES)
    panel_path = ROOT / "data" / "all_a" / "panel_long.parquet"
    raw = pd.read_parquet(panel_path, columns=["date"])
    raw["date"] = pd.to_datetime(raw["date"].astype(str), format="%Y%m%d", errors="coerce")
    all_dates = pd.DatetimeIndex(sorted(raw["date"].dropna().unique()))
    latest = all_dates[-1]
    print(f"  面板最新数据日 {latest:%Y%m%d}，共 {len(all_dates)} 个交易日")

    start = all_dates[-1] - pd.Timedelta(days=args.days * 2 + 320)
    o = load_panel_ohlc(panel_path, codes, start, latest)
    dates = o["close"].index
    print(f"  宽表 {o['close'].shape[0]} 日 × {o['close'].shape[1]} 只")

    print(f"[2/5] 计算 ADX(14) …")
    adx = compute_adx(o)
    ret, ex = forward_view(o, args.h)
    print(f"  前向收益 {ret.shape}，池内超额口径同 IIT.forward_excess")

    print(f"[3/5] 重放主链 Top10（最近 {args.days} 个交易日）…")
    base_full = load_base_full()
    pool_dates = [d for d in base_full["trade_date"].unique()]
    pool_dates = sorted(pd.to_datetime(pool_dates))[-args.days:]
    # 只保留面板里也有、且 T+1+H 已到期的（未到期也记录，等未来回填）
    signal_dates = [d for d in pool_dates if d in set(dates)]

    records: list[dict] = []
    skipped = {"risk_off": 0, "failed": 0, "no_adx": 0}
    for sd in signal_dates:
        top10, status, carry = replay_top10(base_full, sd)
        if not top10:
            skipped[status if status in skipped else "failed"] += 1
            continue
        if sd not in adx.index:
            skipped["no_adx"] += 1
            continue
        row = adx.loc[sd]
        arms = {"base": (top10, "top10_equal"),
                "adx": pick_adx_arm(top10, row, args.thr, args.k)}
        for arm, (sel, mode) in arms.items():
            for c in sel:
                records.append({
                    "signal_date": sd.strftime("%Y%m%d"),
                    "arm": arm,
                    "ts_code": c,
                    "adx14": float(row.get(c, np.nan)) if c in row.index else np.nan,
                    "picked_by": mode,
                    "hold_h": args.h,
                    "thr": args.thr,
                    # 滞回加成留痕：历史记录（无滞回期）与新增记录口径不同，
                    # 不标记就会把两种口径混进同一次配对检验（2026-09-05 教训）
                    "carry_bonus": float(carry),
                    "ret": np.nan,
                    "pool_excess": np.nan,
                    "exit_date": "",
                    "logged_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                })
    print(f"  生成 {len(records)} 条记录（跳过：风控停手 {skipped['risk_off']}，"
          f"失败 {skipped['failed']}，无ADX {skipped['no_adx']}）")

    print(f"[4/5] 落盘并回填价格 …")
    if args.rebuild and LOG_CSV.exists():
        LOG_CSV.unlink()
    # 空文件（0 字节）也算「读失败」，不能当成空 log 静默继续 —— 上一次
    # 崩溃可能已留下残骸，读出来是 EmptyDataError 而不是空表
    log = pd.DataFrame()
    if LOG_CSV.exists() and LOG_CSV.stat().st_size > 0:
        try:
            log = pd.read_csv(LOG_CSV, dtype={"signal_date": str, "exit_date": str})
        except pd.errors.EmptyDataError:
            print(f"  ⚠️ {LOG_CSV.name} 是空文件，按空 log 处理")
            log = pd.DataFrame()
    log = upsert(records, log)
    log = fill_prices(pd.DataFrame(log), ret, ex, dates)
    LOG_CSV.parent.mkdir(parents=True, exist_ok=True)
    log.to_csv(LOG_CSV, index=False, encoding="utf-8-sig")
    print(f"  log 共 {len(log)} 条 → {LOG_CSV.name}")

    print(f"[5/5] 汇总 …")
    summ = summarize(log, args.h)
    SUMMARY_JSON.write_text(json.dumps(summ, ensure_ascii=False, indent=2, default=float))

    lines = [f"# ADX overlay · paper A/B 影子运行", "",
             f"> 生成时间 {datetime.now():%Y-%m-%d %H:%M} ｜ "
             f"参数 thr={args.thr:g} k={args.k} H=T+{args.h} ｜ "
             f"**本脚本不改主链，仅观测**", ""]
    lines += ["| 组 | 记录 | 已成交 | 期数 | 平均持仓 | 绝对收益 | 池内超额 | 换手 | 净超额 |",
              "|---|---|---|---|---|---|---|---|---|"]
    for arm in ["base", "adx"]:
        if arm not in summ:
            continue
        s = summ[arm]
        lines.append(f"| {arm} | {s['n_records']} | {s['n_settled']} | {s['n_period']} | "
                     f"{s['avg_size']:.1f} | {s['mean_ret_bp']:+.1f}bp | "
                     f"{s['mean_excess_bp']:+.1f}bp | {s['turnover']:.2f} | "
                     f"{s['net_excess_bp']:+.1f}bp |")
    if "delta_excess_bp" in summ:
        lines += ["", f"**ADX 组 − base 组：毛超额 {summ['delta_excess_bp']:+.1f} bp/期，"
                      f"扣成本后净 {summ['delta_net_bp']:+.1f} bp/期**"]
        p = summ.get("paired")
        if p:
            lines.append("")
            lines.append(f"配对检验（逐期 adx − base）：n={p['n']}，均值 {p['mean_bp']:+.1f} bp，"
                         f"t={p['t']:+.2f}，留一最差 {p['loo_min_bp']:+.1f} bp → "
                         f"{'过闸 ✅' if p['gate_pass'] else '未过闸 ❌'}")
        s = summ.get("sample")
        if s:
            lines.append("")
            if not s["backtest_last_date"]:
                lines.append("> ⚠️ **回测样本边界读取失败 → 无法判定独立性**，"
                             "「独立 0」不等于「全部重叠」。请检查 "
                             f"{BACKTEST_PICKS_CSV.name} 是否可读。")
            elif s["n_period_independent"] == 0:
                lines.append(f"> ⚠️ **当前 {s['n_period_total']} 期全部落在回测样本内"
                             f"（回测末日 {s['backtest_last_date']}），零增量信息** —— "
                             f"只是把回测重算了一遍。独立样本从回测末日之后才开始累积。")
            else:
                lines.append(f"> 独立样本（晚于回测末日 {s['backtest_last_date']}）："
                             f"**{s['n_period_independent']} 期**，"
                             f"均值 {s['independent_bp']:+.1f} bp/期")
        lines += ["", "> 判定门槛：独立样本 ≥ 8 期 **且** 净超额 > 0 **且** 留一法最差 > 0，"
                  "三条同时满足才建议提交推广决策。否则继续影子运行，**不改主链**。"]
    SUMMARY_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    for arm in ["base", "adx"]:
        if arm in summ:
            s = summ[arm]
            print(f"  {arm:5s} 期数={s['n_period']:3d} 平均持仓={s['avg_size']:.1f} "
                  f"绝对={s['mean_ret_bp']:+7.1f}bp 超额={s['mean_excess_bp']:+7.1f}bp "
                  f"换手={s['turnover']:.2f} 净={s['net_excess_bp']:+7.1f}bp")
    if "delta_excess_bp" in summ:
        print(f"  → 毛 {summ['delta_excess_bp']:+.1f} bp/期，"
              f"净 {summ['delta_net_bp']:+.1f} bp/期")
    print(f"\n  日志 {LOG_CSV}\n  摘要 {SUMMARY_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
