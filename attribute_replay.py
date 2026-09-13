# -*- coding: utf-8 -*-
"""attribute_replay.py — 在**重放大样本**上检验候选优化（不是 14 天的小样本）。

════════════════════════════════════════════════════════════════════════
与 attribute_picks.py 的区别（不要合并，两者数据来源不同）
════════════════════════════════════════════════════════════════════════
| | attribute_picks.py | 本脚本 |
|---|---|---|
| 数据 | 归档的真实推荐（19 天，8/10–9/3） | `backfill_recommendations.py` 重放（可达 500+ 天）|
| 优点 | 是**当日真实**产出 | 样本大，结论可信 |
| 缺点 | 只有 14 天可验证 | 用当前代码跑历史，早期与当日真实推荐有偏差 |

两者结论应互相印证。**只有两边都成立的优化，才有资格讨论进主链。**

════════════════════════════════════════════════════════════════════════
纪律（沿用 2026-09-04 血泪教训）
════════════════════════════════════════════════════════════════════════
· 阈值一律用**绝对阈值**，绝不用全样本分位数（那是拿未来数据定规则）。
· 任何「发现」未过 `loo_gate`（逐日剔除），一律不得进主链。
· 分组前**先验证排名列的值域**。2026-09-04 踩过：归档的 `adjusted_rank`
  是 0~1 分位数不是 1–10 名次，用它做 `(rk<=3)` 分组，样本落空，
  输出全 0.00% **但格式完全正常**。
"""
from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import backfill_recommendations as BF  # noqa: E402
from attribute_picks import loo_gate  # 复用唯一实现，不重写  # noqa: E402

PICKS = ROOT / "data" / "rec_backfill_picks.csv"
OUT_JSON = ROOT / "data" / "replay_attribution.json"
OUT_MD = ROOT / "output" / "recap" / "replay_attribution.md"


def load() -> pd.DataFrame:
    """读重放推荐 + 前向收益 + 池内基准，merge 回特征列。"""
    df = pd.read_csv(PICKS, dtype={"ts_code": str})
    df["trade_date"] = df["trade_date"].astype(str)
    wide, bm, ctx = BF.forward_returns(df, (1, 3, 5, 10))
    if wide.empty:
        raise RuntimeError("前向收益为空 —— 后续行情不足或面板未刷新")
    wide["trade_date"] = wide["trade_date"].astype(str)
    m = wide.merge(df, on=["trade_date", "ts_code"], how="left", suffixes=("", "_y"))
    return m


def check_rank(df: pd.DataFrame) -> dict:
    """分组前先验证排名列值域 —— 防 0~1 分位数被当名次用（踩过的坑）。"""
    out = {}
    for c in ["rank_today_v3", "rank_today_v2", "rank_today"]:
        if c not in df.columns:
            continue
        s = pd.to_numeric(df[c], errors="coerce").dropna()
        if s.empty:
            out[c] = {"note": "全空"}
            continue
        out[c] = {"min": float(s.min()), "max": float(s.max()),
                  "is_quantile": bool(s.max() <= 1.0 + 1e-9),
                  "n": int(len(s))}
    return out


def candidates(df: pd.DataFrame) -> list[tuple]:
    """候选优化清单。全部用**绝对阈值**，无一分位数。"""
    rk = pd.to_numeric(df["rank_today_v3"], errors="coerce")
    bias = pd.to_numeric(df.get("bias_ma60"), errors="coerce")
    r5d = pd.to_numeric(df.get("ret_5d"), errors="coerce")
    r20d = pd.to_numeric(df.get("ret_20d"), errors="coerce")
    vol20 = pd.to_numeric(df.get("vol_20d"), errors="coerce")
    sec20 = pd.to_numeric(df.get("sector_ret_20d"), errors="coerce")
    dd = pd.to_numeric(df.get("v3_dd120"), errors="coerce")
    df = df.assign(_rk=rk, _bias=bias, _r5d=r5d, _r20d=r20d,
                   _vol20=vol20, _sec20=sec20, _dd=dd)

    c = [
        (lambda d: d["_rk"] <= 1, "集中度 Top1"),
        (lambda d: d["_rk"] <= 3, "集中度 Top3"),
        (lambda d: d["_rk"] <= 5, "集中度 Top5"),
        (lambda d: d["_bias"] <= 0, "乖离过滤 bias60≤0"),
        (lambda d: d["_r5d"] <= 0.10, "超涨过滤 ret5d≤10%"),
        (lambda d: d["_r20d"] <= 0.20, "中期超涨 ret20d≤20%"),
        (lambda d: (d["_rk"] <= 3) & (d["_bias"] <= 0), "Top3 + 乖离≤0"),
        (lambda d: (d["_rk"] <= 1) & (d["_bias"] <= 0), "Top1 + 乖离≤0"),
        (lambda d: (d["_rk"] <= 3) & (d["_r5d"] <= 0.10), "Top3 + 超涨≤10%"),
        (lambda d: (d["_rk"] <= 3) & (d["_sec20"] > 0), "Top3 + 板块20日为正"),
        (lambda d: (d["_rk"] <= 3) & (d["_dd"] > -0.10), "Top3 + 回撤<10%"),
    ]
    return c, df


def run(h: int = 5) -> dict:
    df = load()
    rank_info = check_rank(df)
    col = f"r{h}"
    bcol = f"bench{h}"
    s = df.dropna(subset=[col]).copy()

    # 排名列若被识别为 0~1 分位数，直接拒绝往下走
    for c, info in rank_info.items():
        if info.get("is_quantile"):
            print(f"⚠️ {c} 是 0~1 分位数（max={info['max']}）不是名次 —— "
                  f"用它做 <=3 分组会落空。请改列名。")
    if rank_info.get("rank_today_v3", {}).get("is_quantile"):
        raise RuntimeError("rank_today_v3 是分位数，分组口径不可用")

    cands, s = candidates(s)
    base_mean = s[col].mean()
    base_bm = s[bcol].mean() if bcol in s.columns else np.nan

    print("=" * 88)
    print(f"重放大样本归因 — 持有期 T+{h}，口径 T+1开盘买→T+{h}收盘卖，基准=池内其余")
    print("=" * 88)
    print(f"样本：{len(s)} 条 / {s['trade_date'].nunique()} 个推荐日 / "
          f"{s['ts_code'].nunique()} 只票")
    print(f"基准：推荐收益 {base_mean:+.2%}  池内其余 {base_bm:+.2%}  "
          f"超额 {base_mean - base_bm:+.2%}")
    print(f"排名列校验：{ {k: (v.get('min'), v.get('max')) for k, v in rank_info.items()} }")

    print(f"\n{'候选优化':<22}{'n':>6}{'收益':>9}{'超额':>9}{'胜率':>7}"
          f"{'跌超5%':>8}{'留一中位':>10}{'最差':>9}{'每日为正':>10}")
    print("-" * 92)
    results = []
    for fn, label in cands:
        try:
            k = s[fn(s)]
        except Exception as e:
            print(f"  {label:<20} 过滤函数出错 {type(e).__name__}: {e}")
            continue
        if len(k) < 20:
            print(f"  {label:<20}{len(k):>6}  样本不足（<20），不下结论")
            continue
        ex = k[col].mean() - (k[bcol].mean() if bcol in k.columns else np.nan)
        g = loo_gate(s, fn, label, h=h, min_n=20)
        loo_txt = f"{g['median']:+.2%}" if g.get("ok") else "—"
        mn = f"{g['min']:+.2%}" if g.get("ok") else "—"
        ok = ("✅" if g.get("all_pos") else "❌") if g.get("ok") else "—"
        print(f"  {label:<20}{len(k):>6}{k[col].mean():>+9.2%}{ex:>+9.2%}"
              f"{(k[col] > 0).mean():>7.1%}{(k[col] < -0.05).mean():>8.1%}"
              f"{loo_txt:>10}{mn:>9}{ok:>10}")
        results.append({"label": label, "n": int(len(k)),
                        "mean_ret": float(k[col].mean()),
                        "mean_excess": float(ex),
                        "win_rate": float((k[col] > 0).mean()),
                        "pct_lt_m5": float((k[col] < -0.05).mean()),
                        "loo": {k2: v for k2, v in g.items()}})

    # 持有期曲线（Top1-3 vs Top10）
    print(f"\n【持有期曲线】")
    curve = []
    for n in [1, 3, 5, 10]:
        cn, bn = f"r{n}", f"bench{n}"
        if cn not in s.columns:
            continue
        t3 = s[s["rank_today_v3"] <= 3][cn].dropna()
        t1 = s[s["rank_today_v3"] <= 1][cn].dropna()
        allr = s[cn].dropna()
        bmv = s[bn].mean() if bn in s.columns else np.nan
        curve.append({"h": n, "top1": float(t1.mean()), "top3": float(t3.mean()),
                      "all": float(allr.mean()), "bench": float(bmv),
                      "excess_top3": float(t3.mean() - bmv),
                      "win_top3": float((t3 > 0).mean())})
        print(f"  T+{n:<2} Top1 {t1.mean():+.2%}  Top3 {t3.mean():+.2%}  "
              f"Top10 {allr.mean():+.2%}  池内其余 {bmv:+.2%}  "
              f"Top3超额 {t3.mean()-bmv:+.2%}  胜率{(t3>0).mean():.0%}")

    # 分样本稳定性：前半 vs 后半（大样本独有的检验，14 天时做不了）
    days = sorted(s["trade_date"].unique())
    half = len(days) // 2
    split = {"first_half": days[:half], "second_half": days[half:]}
    stability = []
    if half >= 20:
        print(f"\n【分样本稳定性】前段 {days[0]}~{days[half-1]}（{half} 天）"
              f" vs 后段 {days[half]}~{days[-1]}（{len(days)-half} 天）")
        print(f"  {'候选优化':<22}{'前段超额':>10}{'后段超额':>10}{'都为正':>8}")
        for fn, label in cands:
            row = {"label": label}
            both = True
            for sk, dlist in split.items():
                sub = s[s["trade_date"].isin(dlist)]
                try:
                    k = sub[fn(sub)]
                except Exception:
                    both = False
                    break
                if len(k) < 10:
                    both = False
                    break
                row[sk] = float(k[col].mean() - (k[bcol].mean() if bcol in k.columns else np.nan))
                if row[sk] <= 0:
                    both = False
            if len(row) >= 3:
                row["both_pos"] = both
                stability.append(row)
                print(f"  {label:<20}{row.get('first_half', float('nan')):>+10.2%}"
                      f"{row.get('second_half', float('nan')):>+10.2%}"
                      f"{'✅' if both else '❌':>8}")

    passed = [r for r in results
              if r["loo"].get("ok") and r["loo"].get("all_pos")]
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
        "horizon": h, "n_picks": int(len(s)),
        "n_days": int(s["trade_date"].nunique()),
        "date_range": [days[0], days[-1]],
        "base_mean": float(base_mean), "base_bench": float(base_bm),
        "base_excess": float(base_mean - base_bm),
        "rank_check": rank_info,
        "candidates": results, "horizon_curve": curve, "stability": stability,
        "passed_gate": [r["label"] for r in passed],
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n【闸门结果】{len(passed)}/{len(results)} 项通过留一法：")
    for r in sorted(passed, key=lambda x: -x["loo"]["median"]):
        print(f"  ✅ {r['label']:<20} 中位提升 {r['loo']['median']:+.2%}  "
              f"（{r['loo']['min']:+.2%} ~ {r['loo']['max']:+.2%}）")
    print(f"\n→ 已写 {OUT_JSON.name}")
    return {"passed": [r["label"] for r in passed], "curve": curve}


def render_md(res: dict) -> None:
    d = json.loads(OUT_JSON.read_text(encoding="utf-8"))
    L = ["# 重放大样本归因", "",
         f"- 生成：{d['generated']}",
         f"- 样本：{d['n_picks']} 条 / **{d['n_days']} 个推荐日** / "
         f"{d['date_range'][0]} ~ {d['date_range'][1]}",
         f"- 口径：T+1 开盘买 → T+{d['horizon']} 收盘卖；基准 = 池内其余",
         f"- 基线：推荐 {d['base_mean']:+.2%} vs 池内其余 {d['base_bench']:+.2%} "
         f"→ 超额 **{d['base_excess']:+.2%}**",
         "",
         "## 通过留一法闸门的优化", ""]
    if d["passed_gate"]:
        for lab in d["passed_gate"]:
            r = next((x for x in d["candidates"] if x["label"] == lab), None)
            if not r:
                continue
            L.append(f"- **{lab}** — 收益 {r['mean_ret']:+.2%}、超额 {r['mean_excess']:+.2%}、"
                     f"胜率 {r['win_rate']:.0%}、跌超5% {r['pct_lt_m5']:.0%}；"
                     f"留一法中位 {r['loo']['median']:+.2%} "
                     f"（{r['loo']['min']:+.2%}~{r['loo']['max']:+.2%}）")
    else:
        L.append("- 无。")
    L += ["", "## 持有期曲线", "",
          "| 周期 | Top1 | Top3 | Top10 | 池内其余 | Top3超额 | Top3胜率 |",
          "|---|---|---|---|---|---|---|"]
    for c in d["horizon_curve"]:
        L.append(f"| T+{c['h']} | {c['top1']:+.2%} | {c['top3']:+.2%} | "
                 f"{c['all']:+.2%} | {c['bench']:+.2%} | {c['excess_top3']:+.2%} | "
                 f"{c['win_top3']:.0%} |")
    if d.get("stability"):
        L += ["", "## 分样本稳定性（前段 vs 后段）", "",
              "| 候选 | 前段超额 | 后段超额 | 两段都为正 |", "|---|---|---|---|"]
        for srow in d["stability"]:
            L.append(f"| {srow['label']} | {srow.get('first_half', float('nan')):+.2%} | "
                     f"{srow.get('second_half', float('nan')):+.2%} | "
                     f"{'✅' if srow.get('both_pos') else '❌'} |")
    L += ["", "## 局限", "",
          "- 重放用**当前**评分代码跑历史，早期与当日真实推荐有偏差（见 `backfill --verify`）",
          "- 不含 ML overlay（模型是 2026-08-31 训练的，用于历史即前视）",
          "- 池为当前精选池回溯，**绝对收益含幸存者偏差、偏高**；池内超额受影响小",
          "- 推荐日已剔除风控停手日，样本含条件偏差"]
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(L), encoding="utf-8")
    print(f"→ 已写 {OUT_MD.name}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--h", type=int, default=5, help="持有期，默认 5")
    a = ap.parse_args()
    res = run(a.h)
    render_md(res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
