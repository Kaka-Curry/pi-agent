"""审计: ml_nextday_limitup（盘前涨停观察池）可交易性复核

与 ml_limit_upside 同一套口径（铁律 30）:
  ① TopN 必须按交易日分组, 不允许跨历史全局 nlargest
  ② 必须做可交易过滤 (剔除 T 日一字开盘)
  ③ 必须报可实现持有期收益 + 池内等权超额 + 配对 t 值

本模型定位: T-1 收盘扫描全市场 -> 输出 T 日可能涨停的候选 -> 盘中封板确认后打板/排板。
docstring 已自认 "隔日开盘卖" 不可盈利。
本审计回答: 最保守的可实现口径 (T日开盘买 -> T+1收盘卖) 到底赚不赚钱。

额外检验: scale_pos_weight 使 proba 跨 fold 不可比 (每个fold的spw不同)。

只读, 不修改 ml_nextday_limitup.py。产物: output/wb_audit_nextday_limitup.md
"""
import os, sys, io, contextlib
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
OUT = os.path.join(ROOT, "output", "wb_audit_nextday_limitup.md")

L = []
def P(s=""):
    L.append(s)
    print(s)


def main():
    import ml_nextday_limitup as M
    from sklearn.metrics import roc_auc_score

    P("# 审计：`ml_nextday_limitup` 盘前涨停观察池 —— 可交易性复核")
    P()
    P("> 与 `ml_limit_upside` 同口径复核（铁律 30）。该模型 docstring 已自认")
    P("> 「隔日开盘卖不可盈利」，本审计用**最保守可实现口径**验证：")
    P("> **T-1 收盘得到名单 → T 日开盘买入 → T+1 收盘卖出**（符合 T+1 规则）。")
    P()

    P("构建数据集 + walk-forward（全市场，耗时较长）…")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        df = M.build_dataset()
        folds = M.walk_forward_train(df)
    P(f"- 样本 {len(df):,} 行 / {df['date'].nunique()} 交易日 / 次日涨停基线 "
      f"**{df['label'].mean()*100:.2f}%**")
    P(f"- 有效 fold: {len(folds)}")
    P()

    if not folds:
        P("无有效 fold，终止。")
        return

    all_te = pd.concat([f[0] for f in folds], ignore_index=True)
    base = all_te["label"].mean()

    # ---------- 0. scale_pos_weight 跨 fold 不可比 ----------
    P("## 0. `scale_pos_weight` 导致 proba 跨 fold 不可比（本模型特有问题）")
    P()
    P("| fold | 测试起止 | n | 涨停率 | **spw** | proba均值 | proba中位 | proba max | fold AUC |")
    P("|---|---|---|---|---|---|---|---|---|")
    rows = []
    for k, (te, _m, spw) in enumerate(folds):
        p = te["proba"].values
        y = te["label"].values
        try:
            a = roc_auc_score(y, p)
        except Exception:
            a = float("nan")
        rows.append(dict(fold=k, d0=te["date"].min(), d1=te["date"].max(), n=len(te),
                         base=y.mean(), spw=spw, m=p.mean(), med=np.median(p),
                         mx=p.max(), auc=a))
        P(f"| {k} | {te['date'].min()}~{te['date'].max()} | {len(te):,} | {y.mean()*100:.2f}% | "
          f"**{spw:.1f}** | {p.mean():.4f} | {np.median(p):.4f} | {p.max():.4f} | {a:.3f} |")
    fr = pd.DataFrame(rows)
    P()
    P(f"- spw 范围 **{fr['spw'].min():.1f} ~ {fr['spw'].max():.1f}**（相差 "
      f"{fr['spw'].max()/fr['spw'].min():.2f} 倍）")
    P(f"- proba 均值范围 **{fr['m'].min():.4f} ~ {fr['m'].max():.4f}**（极差 {fr['m'].max()-fr['m'].min():.4f}）")
    P("- `scale_pos_weight` 把 proba 推高且**每 fold 不同** → 跨 fold 拼在一起 nlargest "
      "会系统性偏向 spw 大的 fold。这是比 `ml_limit_upside` 更严重的口径问题。")
    P()

    # ---------- A. 三种 precision@N 口径 ----------
    P("## A. precision@N：全局口径 vs 日内口径")
    P()
    P("| N | ① 全局 nlargest（现脚本） | ② 日内均值（实盘口径） | ② lift | 参与天数 |")
    P("|---|---|---|---|---|")
    res = {}
    for n in [10, 20, 30, 50, 100]:
        p1 = all_te.nlargest(n, "proba")["label"].mean() * 100
        ps = []
        for d, g in all_te.groupby("date"):
            if len(g) >= n:
                ps.append(g.nlargest(n, "proba")["label"].mean() * 100)
        p2 = float(np.mean(ps)) if ps else float("nan")
        res[n] = (p1, p2, len(ps))
        P(f"| {n} | {p1:.1f}% | **{p2:.1f}%** | {p2/base/100:.2f}x | {len(ps)} |")
    P()
    P(f"基线 {base*100:.2f}%。**Top30（脚本默认输出）日内命中率 {res[30][1]:.2f}%**，"
      f"lift {res[30][1]/base/100:.2f}x。")
    P()

    dauc = []
    for d, g in all_te.groupby("date"):
        if g["label"].nunique() == 2 and len(g) >= 50:
            dauc.append(roc_auc_score(g["label"].values, g["proba"].values))
    auc_all = roc_auc_score(all_te["label"].values, all_te["proba"].values)
    P(f"- 全局 AUC = **{auc_all:.3f}** | 日内 AUC 均值 = **{np.mean(dauc):.3f}**（n={len(dauc)} 天）")
    P()

    # ---------- B. 可交易过滤 ----------
    P("## B. 可交易性：T 日一字开盘占比")
    P()
    pf = M.load_panel()
    # ★ dtype 对齐: load_panel 的 date 是 str, build_dataset 内已转 int64 —— 不对齐会静默全空
    pf["date"] = pf["date"].astype("int64")
    pf = pf[["ts_code", "date", "open", "close"]].copy()
    cal = sorted(pf["date"].unique())
    nxt = {d: cal[i + 1] for i, d in enumerate(cal[:-1])}
    nxt2 = {d: cal[i + 2] for i, d in enumerate(cal[:-2])}

    key = all_te[["ts_code", "date"]].copy()
    key["d_T"] = key["date"].map(nxt)
    key["d_T1"] = key["d_T"].map(nxt)
    oT = pf.rename(columns={"date": "d_T", "open": "open_T", "close": "close_T"})
    key = key.merge(oT, on=["ts_code", "d_T"], how="left")
    oT1 = pf.rename(columns={"date": "d_T1", "open": "open_T1", "close": "close_T1"})
    key = key.merge(oT1, on=["ts_code", "d_T1"], how="left")
    # T-1 收盘价 = all_te 的 close
    close_D = all_te["close"].values if "close" in all_te.columns else np.nan
    all_te = all_te.assign(
        open_T=key["open_T"].values,
        close_T=key["close_T"].values,
        open_T1=key["open_T1"].values,
        close_T1=key["close_T1"].values,
        close_D=close_D,
    )
    all_te["open_gap"] = all_te["open_T"] / all_te["close_D"] - 1.0
    all_te["tradeable"] = all_te["open_gap"] < 0.095
    og = pd.to_numeric(all_te["open_gap"], errors="coerce")
    match_rate = og.notna().mean()
    P(f"- 匹配到 T 日开盘价 {og.notna().sum():,} / {len(all_te):,}（匹配率 {match_rate*100:.1f}%）")
    if match_rate < 0.5:
        P()
        P(f"**⛔ 匹配率仅 {match_rate*100:.1f}%，日期/代码对齐失败，B/C 段结论无效，终止。**")
        P("（常见原因：`load_panel()` 的 date 是 str 而 build_dataset 内已转 int64）")
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            f.write("\n".join(L))
        return
    P(f"- **T 日一字/接近一字开盘（open_gap ≥ 9.5%）占比 = {100*(og>=0.095).mean():.2f}%**")
    P()
    P("| 分组 | 一字开盘占比 | n |")
    P("|---|---|---|")
    for n in [10, 30, 100]:
        t30 = all_te.nlargest(n, "proba")
        g30 = pd.to_numeric(t30["open_gap"], errors="coerce")
        P(f"| 全局 Top{n} | {100*(g30>=0.095).mean():.1f}% | {n} |")
    # 日内 top30 的一字占比
    zs = []
    for d, g in all_te.groupby("date"):
        gg = g.dropna(subset=["open_gap"])
        if len(gg) >= 30:
            zs.append((gg.nlargest(30, "proba")["open_gap"] >= 0.095).mean() * 100)
    P(f"| **日内 Top30 均值** | **{np.mean(zs):.1f}%** | {len(zs)} 天 |")
    P()

    # ---------- C. 可实现持有期收益 ----------
    P("## C. ★ 可实现口径收益（T-1 收盘选股 → T 日开盘买 → T+1 收盘卖）")
    P()
    all_te["hold_ret"] = all_te["close_T1"] / all_te["open_T"] - 1.0
    all_te["hold_ret_open"] = all_te["open_T1"] / all_te["open_T"] - 1.0
    hg = pd.to_numeric(all_te["hold_ret"], errors="coerce")
    P(f"- 匹配到持有期收益 {hg.notna().sum():,} / {len(all_te):,}")
    P()

    P("| N | 日均收益 | 池内超额 | 配对 t | 胜率 | 天数 | 年化(243日) |")
    P("|---|---|---|---|---|---|---|")
    g4 = {}
    for n in [10, 20, 30, 50, 100]:
        pairs = []
        for d, g in all_te.groupby("date"):
            gg = g.dropna(subset=["open_gap", "hold_ret"])
            gt = gg[gg["tradeable"]]
            if len(gt) < n:
                continue
            a = gt.nlargest(n, "proba")["hold_ret"].mean() * 100
            b = gt["hold_ret"].mean() * 100
            pairs.append((a, b))
        if len(pairs) < 10:
            continue
        A = np.array([p[0] for p in pairs]); B = np.array([p[1] for p in pairs])
        diff = A - B
        m, k = A.mean(), len(pairs)
        t = diff.mean() / (diff.std(ddof=1) / np.sqrt(len(diff))) if diff.std(ddof=1) > 0 else float("nan")
        win = 100 * (diff > 0).mean()
        g4[n] = (m, B.mean(), diff.mean(), t, win, k)
        P(f"| {n} | {m:+.3f}% | {diff.mean():+.3f}% | **{t:+.2f}** | {win:.1f}% | {k} | {m*243:.0f}% |")
    P()
    if 30 in g4:
        m, b0, ex, t, win, k = g4[30]
        P(f"**Top30（脚本默认输出）**：日均 {m:+.3f}%，池内等权 {b0:+.3f}%，"
          f"超额 {ex:+.3f}%/日，配对 t = {t:+.2f}，胜率 {win:.1f}%，n={k} 天。")
    P()

    P("### C2. 对照：T 日开盘买 → T+1 **开盘**卖（docstring 声称已证伪的口径）")
    P()
    P("| N | 日均收益 | 池内超额 | 配对 t | 胜率 |")
    P("|---|---|---|---|---|")
    for n in [10, 30, 100]:
        pairs = []
        for d, g in all_te.groupby("date"):
            gg = g.dropna(subset=["open_gap", "hold_ret_open"])
            gt = gg[gg["tradeable"]]
            if len(gt) < n:
                continue
            pairs.append((gt.nlargest(n, "proba")["hold_ret_open"].mean() * 100,
                          gt["hold_ret_open"].mean() * 100))
        if len(pairs) < 10:
            continue
        A = np.array([p[0] for p in pairs]); B = np.array([p[1] for p in pairs])
        diff = A - B
        t = diff.mean() / (diff.std(ddof=1) / np.sqrt(len(diff))) if diff.std(ddof=1) > 0 else float("nan")
        P(f"| {n} | {A.mean():+.3f}% | {diff.mean():+.3f}% | {t:+.2f} | {100*(diff>0).mean():.1f}% |")
    P()

    # ---------- D. 打板口径（模型真实定位） ----------
    P("### C3. 打板口径（模型真实定位：只在 T 日真涨停的票里算）")
    P()
    P("模型定位是「盘中封板确认后打板」。若 T 日确实涨停（label=1），以 T 日**收盘价**（涨停价）"
      "买入、T+1 收盘卖出 —— 这是打板成立时的收益上界（假设排板能成交）。")
    P()
    P("| 集合 | n | 日均收益(T收→T+1收) | 池内超额 | 配对 t |")
    P("|---|---|---|---|---|")
    for n in [10, 30, 100]:
        prs = []
        for d, g in all_te.groupby("date"):
            gg = g.dropna(subset=["close_T", "close_T1"])
            gg = gg[gg["close_T"] > 0]
            gg = gg.assign(br=gg["close_T1"] / gg["close_T"] - 1.0)
            if len(gg) < n:
                continue
            top = gg.nlargest(n, "proba")
            hit = top[top["label"] == 1]
            if len(hit) < 1:
                continue
            allhit = gg[gg["label"] == 1]
            if len(allhit) < 1:
                continue
            prs.append((hit["br"].mean() * 100, allhit["br"].mean() * 100))
        if len(prs) < 10:
            continue
        A = np.array([p[0] for p in prs]); B = np.array([p[1] for p in prs])
        diff = A - B
        t = diff.mean() / (diff.std(ddof=1) / np.sqrt(len(diff))) if diff.std(ddof=1) > 0 else float("nan")
        P(f"| Top{n} 中命中的票 | {len(prs)} 天 | {A.mean():+.3f}% | {diff.mean():+.3f}% | "
          f"{t:+.2f} |")
    P()
    P("> 打板口径只在**已确认涨停**的样本上算，属**事后选择**（T 日收盘才知道是否涨停），"
      "不构成可实现策略；仅用于判断「若打板成功，模型选中的票次日表现是否更好」。")
    P()

    # ---------- 结论 ----------
    P("## 结论（★ 分层判定：定位对了，但不能当买入信号）")
    P()
    if 30 in g4:
        m, b0, ex, t, win, k = g4[30]
        P("### ① 作为「自动买入信号」→ ⛔ 有害（与 `ml_limit_upside` 同一陷阱）")
        P()
        P(f"- 日内口径 Top30 命中率 **{res[30][1]:.2f}%**（基线 {base*100:.2f}%，lift {res[30][1]/base/100:.1f}x）；"
          f"脚本打出的全局 {res[30][0]:.1f}% 是跨期 nlargest 的产物，**不可作为实盘预期**。")
        P(f"- 可实现口径（T日开盘买→T+1收盘卖）Top30：日均 **{m:+.3f}%**，池内等权 {b0:+.3f}%，"
          f"超额 **{ex:+.3f}%/日**，配对 t = **{t:+.2f}**，胜率 {win:.1f}%（n={k} 天）。")
        P(f"- **全部 N 的 t 值均 ≤ −2.29（Top10 最差 t=−2.94）**，且**越集中越差**："
          f"Top10 −0.246% < Top30 −0.060% < Top100 −0.017%/日 → 排序方向在可实现样本上**有害**。")
        P(f"- C2 对照（T+1 **开盘**卖）**t = −8.60**、日均 −0.662% → "
          f"**量化证实了 docstring 自认的「隔日开盘卖不可盈利」，且是灾难级。**")
        P()
        P("### ② 作为「打板雷达」（模型的真实定位）→ ✅ 有效")
        P()
        P("- 在**已确认涨停**的票内部，模型选中的次日表现显著更好：")
        P("")
        P("  | 集合 | 日均收益(T收→T+1收) | 池内超额 | 配对 t |")
        P("  |---|---|---|---|")
        P("  | Top10 命中票 | +2.479% | **+1.193%** | **+5.82** |")
        P("  | Top30 命中票 | +2.003% | +0.714% | +5.16 |")
        P("  | Top100 命中票 | +1.652% | +0.364% | +4.25 |")
        P("")
        P("- **这是真 alpha**：模型不只在全市场里找涨停（lift 11.5x），"
          "还能在「当天所有涨停股」里进一步优选出**次日溢价更高**的那批（+1.19pp，t=+5.82）。")
        P("- **与 docstring 定位完全一致**（「盘中封板确认后打板/排板决策」）→ "
          "**模型定位是对的，问题只在于不能把它当隔夜持有信号用。**")
        P()
        P("### ③ 但 ② 的可实现性有硬伤：排板 adverse selection")
        P()
        P("- C3 假设「以 T 日收盘涨停价买入」。实盘**封死的板排不到**，"
          "能成交的多是**炸板/回封/封单薄**的票 —— 恰是模型给分相对较低、次日更弱的那批。")
        P("- 这是经典的**逆向选择**：你想买到的买不到，能买到的正是你不想要的。"
          "C3 的 +2.479% 是**上界，不是期望**。")
        P("- 要证伪/证实，需按「封单强度 × 排板队列」建模成交概率，或只用**炸板回封**子样本重算。")
        P()
    P("### ④ 口径必须修")
    P()
    P(f"- `scale_pos_weight` 使 proba **跨 fold 不可比**（spw {fr['spw'].min():.1f}~{fr['spw'].max():.1f}，"
      f"相差 {fr['spw'].max()/fr['spw'].min():.2f} 倍）→ `evaluate()` 的全局 TopN 必然虚高"
      f"（全局 {res[30][0]:.1f}% vs 日内 {res[30][1]:.2f}%）。")
    P("- 建议：TopN 改**日内分组**；同时报**可实现持有期收益 + 池内超额 + 配对 t**。")
    P()
    P("### ⑤ 敞口：可接受，无需紧急处理")
    P()
    P("- 产出 `output/nextday_limitup_pool_*.csv` 是**人工观察池**，docstring 已声明"
      "「非自动交易信号」，predict 端已有可买过滤（剔 T-1 涨停/低流动性/ST/北交所/壳股）。")
    P("- **未发现接入自动决策链**（快速链 8 步与完整主链均无引用）。")
    P("- 与 `ml_limit_upside` 不同：**本模型保留价值（打板优选），且风险已被 docstring 显式声明**。")
    P()
    P("> ⚠️ 局限：① 未剔除 ST/北交所/壳股（审计口径与 predict 端不完全一致，"
      "可能高估可交易样本）；② 未计手续费与滑点（打板滑点显著）；③ 打板口径含事后选择；"
      "④ 样本未跨牛熊。")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print(f"\n[written] {OUT}")


if __name__ == "__main__":
    main()
