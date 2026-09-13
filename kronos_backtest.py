# -*- coding: utf-8 -*-
"""
Kronos 透镜有效性回填检验（audit-only 结论，不改主链）。

目的：回答「启用 Kronos 到底有多大帮助」。用历史数据实测，不靠印象。

三组检验：
  A. 采样稳定性 —— 同一只票同一天重复预测 N 次，看预测值自身的方差。
     Kronos 是采样生成（T=1.0, top_p=0.9, sample_count=1），若自身都不稳定，
     则信号噪声比极低，任何下游使用都要先做多次采样平均。
  B. 截面 IC —— 每个推荐日，Kronos 预测值 vs 实际 T+5 池内超额，Spearman 相关。
  C. Top3 增量 —— 按 Kronos 预测取 Top3 vs Top10 等权，算池内超额差
     （与 ADX +58bp/期 同口径可比），并过留一法闸门。

前视防护：每只票只用 as_of 当日及之前的 120 根 K 线，严格截断。
收益口径：T+1 开盘买，T+5 收盘卖；基准 = 全池当日同口径收益均值（池内超额）。

跑法：
  /Users/kaka/miniconda3/bin/python kronos_backtest.py --days 60
  （必须用 miniconda：只有它装了 torch；项目 .venv 没有）
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# 预测失败记录（2026-09-06）：单只预测失败若被静默跳过，样本会悄悄缩水而
# 结果看起来完全正常 —— 结束时必须汇总告警，不能无声无息。
_PRED_ERRORS: list[str] = []

KRONOS_ROOT = Path.home() / "Kronos"
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
LOG = ROOT / "output" / "reco_performance_log.csv"

LOOKBACK = 120
PRED_LEN = 5


def load_model():
    sys.path.insert(0, str(KRONOS_ROOT))
    from model import Kronos, KronosPredictor, KronosTokenizer

    tok = KronosTokenizer.from_pretrained(str(KRONOS_ROOT / "tokenizers" / "tokenizer-base"))
    mdl = Kronos.from_pretrained(str(KRONOS_ROOT / "models" / "kronos-mini"))
    return KronosPredictor(mdl, tok, device="cpu", max_context=256)


def build_price_maps() -> tuple[pd.DataFrame, pd.DataFrame]:
    """返回 (close 宽表, open 宽表)，索引=日期，列=ts_code。"""
    p = pd.read_parquet(PANEL, columns=["ts_code", "date", "open", "close"])
    p["d"] = pd.to_datetime(p["date"].astype(str), format="%Y%m%d")
    close = p.pivot_table(index="d", columns="ts_code", values="close").sort_index()
    openp = p.pivot_table(index="d", columns="ts_code", values="open").sort_index()
    return close, openp


def fwd_returns(close: pd.DataFrame, openp: pd.DataFrame) -> pd.DataFrame:
    """T+1 开盘买 → T+5 收盘卖。索引 = t 日。"""
    buy = openp.shift(-1)
    sell = close.shift(-5)
    return (sell / buy - 1.0).astype(float)


def bars_for(code: str, as_of: pd.Timestamp, panel: pd.DataFrame) -> pd.DataFrame:
    """取 as_of 及之前最后 LOOKBACK 根 K 线（严格无前视）。"""
    sub = panel[(panel["ts_code"] == code) & (panel["d"] <= as_of)]
    return sub.tail(LOOKBACK)


def kronos_predict(predictor, bars: pd.DataFrame, as_of: pd.Timestamp) -> float | None:
    """返回 fwd_median_ret（预测路径收盘价相对最后收盘的中位收益）。"""
    if len(bars) < 60:
        return None
    x = pd.DataFrame({
        "open": bars["open"].astype(float).values,
        "high": bars["high"].astype(float).values,
        "low": bars["low"].astype(float).values,
        "close": bars["close"].astype(float).values,
        "volume": bars["vol"].astype(float).values,
        "amount": bars["amount"].astype(float).values,
    })
    x_ts = pd.Series(bars["d"].values)
    y_ts = pd.Series(pd.bdate_range(start=as_of + pd.Timedelta(days=1), periods=PRED_LEN))
    try:
        pred = predictor.predict(df=x, x_timestamp=x_ts, y_timestamp=y_ts,
                                 pred_len=PRED_LEN, T=1.0, top_p=0.9,
                                 sample_count=1)
    except Exception as exc:
        # 2026-09-06：原为 `except Exception: return None` —— 单只预测失败被
        # 调用方 `if p is None: continue` 静默跳过，样本悄悄缩水而结果看起来
        # 完全正常（铁律 ①）。改为记录 + 限频打印（稳定性测试会重复调用，
        # 全量打印会刷屏），并在结束时汇总。
        _PRED_ERRORS.append(f"{type(exc).__name__}: {exc}")
        if len(_PRED_ERRORS) <= 3:
            print(f"[kronos] ⚠️ 预测失败 #{len(_PRED_ERRORS)}："
                  f"{type(exc).__name__}: {exc}")
        return None
    last = float(x["close"].iloc[-1])
    closes = [float(v) for v in pred["close"].tolist()]
    rets = [c / last - 1.0 for c in closes]
    return float(pd.Series(rets).median())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=60, help="回填最近 N 个推荐日")
    ap.add_argument("--repeat", type=int, default=15, help="采样稳定性测试的重复次数")
    ap.add_argument("--skip-stability", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    print("加载模型…", flush=True)
    predictor = load_model()
    print(f"  {time.time() - t0:.0f}s", flush=True)

    print("读取行情…", flush=True)
    close, openp = build_price_maps()
    panel = pd.read_parquet(PANEL, columns=["ts_code", "date", "open", "high", "low", "close", "amount"])
    panel["d"] = pd.to_datetime(panel["date"].astype(str), format="%Y%m%d")
    panel["vol"] = pd.to_numeric(panel["amount"], errors="coerce").fillna(0.0)
    panel["amount"] = panel["vol"]
    fwd = fwd_returns(close, openp)
    bench = fwd.mean(axis=1)          # 池内基准
    print(f"  行情 {close.shape[0]} 日 × {close.shape[1]} 只", flush=True)

    log = pd.read_csv(LOG, dtype={"reco_date": str, "ts_code": str})
    log["d"] = pd.to_datetime(log["reco_date"])
    all_days = pd.Index(sorted(log["d"].unique()))
    valid = [d for d in all_days if d in fwd.index and fwd.loc[d].notna().sum() > 50]
    valid = valid[-args.days:] if args.days > 0 else valid
    print(f"  可回填推荐日 {len(valid)}（{valid[0].date()} ~ {valid[-1].date()}）", flush=True)

    # ── A. 采样稳定性 ──
    if not args.skip_stability:
        print(f"\n{'=' * 66}\nA. 采样稳定性（同一只票同一天重复预测 {args.repeat} 次）\n{'=' * 66}", flush=True)
        d0 = valid[-1]
        picks0 = log[log["d"] == d0]["ts_code"].tolist()[:5]
        sds = []
        for code in picks0:
            b = bars_for(code, d0, panel)
            if len(b) < 60:
                continue
            vals = [kronos_predict(predictor, b, d0) for _ in range(args.repeat)]
            vals = [v for v in vals if v is not None]
            if len(vals) < 3:
                continue
            v = np.array(vals)
            sds.append(v.std(ddof=1))
            print(f"  {code}  均值 {v.mean() * 100:+7.2f}%  标准差 {v.std(ddof=1) * 100:6.2f}%"
                  f"  极差 {(v.max() - v.min()) * 100:6.2f}%  "
                  f"方向翻转 {min((v > 0).sum(), (v <= 0).sum())}/{len(v)}", flush=True)
        if sds:
            print(f"\n  → 单次采样自身噪声均值 {np.mean(sds) * 1e4:.0f} bp"
                  f"（对照：Top10 实际 T+5 收益标准差 1328 bp）", flush=True)

    # ── B/C. 截面 IC 与 Top3 增量 ──
    print(f"\n{'=' * 66}\nB/C. 回填 {len(valid)} 个推荐日\n{'=' * 66}", flush=True)
    rows = []
    t1 = time.time()
    for i, d in enumerate(valid):
        picks = sorted(set(log[log["d"] == d]["ts_code"]))
        if len(picks) < 6:
            continue
        y = fwd.loc[d]
        b = bench.get(d, np.nan)
        preds, actual = {}, {}
        for code in picks:
            if code not in fwd.columns or pd.isna(y.get(code)):
                continue
            bars = bars_for(code, d, panel)
            if len(bars) < 60:
                continue
            p = kronos_predict(predictor, bars, d)
            if p is None:
                continue
            preds[code] = p
            actual[code] = float(y[code]) - (b if np.isfinite(b) else 0.0)
        if len(preds) < 6:
            continue
        ps = pd.Series(preds)
        as_ = pd.Series(actual)
        ic = ps.corr(as_, method="spearman")
        hit = float(((ps > 0) == (as_ > 0)).mean())
        top3 = ps.nlargest(3).index
        d3 = float(as_[top3].mean() - as_.mean())
        rows.append({
            "date": d.strftime("%Y-%m-%d"),
            "n": len(preds),
            "ic": ic,
            "hit": hit,
            "top3_excess_bp": d3 * 1e4,
            "pool_mean_bp": as_.mean() * 1e4,
            "pred_sd_bp": float(ps.std(ddof=1)) * 1e4,
            "act_sd_bp": float(as_.std(ddof=1)) * 1e4,
        })
        if (i + 1) % 10 == 0:
            print(f"  …{i + 1}/{len(valid)}  {time.time() - t1:.0f}s", flush=True)

    df = pd.DataFrame(rows)
    if df.empty:
        print("❌ 无有效样本")
        return 1
    df.to_csv(ROOT / "output" / "kronos_backtest.csv", index=False, encoding="utf-8-sig")

    def _t(x):
        x = np.asarray([v for v in x if np.isfinite(v)], dtype=float)
        if len(x) < 3:
            return np.nan, np.nan, len(x)
        m = x.mean()
        s = x.std(ddof=1) / np.sqrt(len(x))
        return m, (m / s if s > 0 else np.nan), len(x)

    print(f"\n有效样本日 {len(df)}，平均每日 {df.n.mean():.1f} 只")
    print(f"耗时 {time.time() - t0:.0f}s")

    print("\n" + "=" * 66)
    print("B. 截面 IC（Kronos 预测 vs T+5 池内超额，Spearman）")
    m, t, n = _t(df["ic"])
    print(f"   均值 IC = {m:+.4f}   t = {t:+.2f}   n = {n}")
    print(f"   IC>0 天数占比 {(df['ic'] > 0).mean():.1%}")
    print("   ⚠️ 项目门槛：IC > 0.02 才有信息（H5 overlay = +0.0210）")

    print("\nC. 方向命中率（预测符号 vs 实际超额符号）")
    mh = df["hit"].mean()
    th = (mh - 0.5) / (df["hit"].std(ddof=1) / np.sqrt(len(df)))
    print(f"   均值 {mh:.1%}   t vs 50% = {th:+.2f}")
    print("   ⚠️ 项目基线：单一指标前向 5 日命中仅 46-52%")

    print("\nD. Top3 增量（按 Kronos 预测取前 3 vs Top10 等权，池内超额）")
    mt, tt, nt = _t(df["top3_excess_bp"])
    loo = [df["top3_excess_bp"].drop(df.index[i]).mean() for i in range(len(df))]
    loo_min = min(loo) if loo else np.nan
    print(f"   均值 {mt:+.1f} bp/期   t = {tt:+.2f}   n = {nt}")
    print(f"   留一法最差 {loo_min:+.1f} bp/期")
    print("   ⚠️ 对比：ADX≥20 过闸值 +58.1 bp/期（t=+2.84，留一 +54.7）")
    print(f"   同期池内基准（Top10 等权）{df['pool_mean_bp'].mean():+.1f} bp/期")
    print(f"   预测值自身截面标准差 {df['pred_sd_bp'].mean():.0f} bp"
          f"  vs  实际超额截面标准差 {df['act_sd_bp'].mean():.0f} bp")

    print("\n" + "=" * 66)
    ok_ic = np.isfinite(m) and m > 0.02
    ok_t3 = np.isfinite(mt) and mt > 58.1 and tt > 2.0 and loo_min > 0
    if ok_ic or ok_t3:
        print("✅ Kronos 达门槛，可作为 Top10 内二阶信号考虑晋升")
    else:
        print("❌ Kronos 未达门槛 —— 维持 audit-only（或停用），不进主链")
        if not ok_ic:
            print(f"   · IC {m:+.4f} 未过 0.02 门槛")
        if not ok_t3:
            print(f"   · Top3 增量 {mt:+.1f}bp 未超过 ADX 的 +58.1bp，或未过留一法闸门")
    print("=" * 66)
    return 0


if __name__ == "__main__":
    rc = main()
    if _PRED_ERRORS:
        print(f"\n⚠️ Kronos 预测失败 {len(_PRED_ERRORS)} 次"
              f"（已静默跳过 → 有效样本缩水，结论可信度下降）：")
        for e in _PRED_ERRORS[:8]:
            print(f"   {e}")
        if len(_PRED_ERRORS) > 8:
            print(f"   … 另有 {len(_PRED_ERRORS) - 8} 条")
    sys.exit(rc)
