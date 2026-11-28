# -*- coding: utf-8 -*-
"""portfolio_risk_budget.py — ③ 组合风险预算（波动率目标 / 风险平价）。

⚠️ 2026-09-03 标注：**无消费方**（无人读 data/portfolio_risk_budget.json），
产出自 2026-08-14 起未再刷新（as_of 停在 20 天前）。它不是故障，但是地雷：
谁哪天读到它，都会拿到 20 天前的目标权重而毫无提示。
按项目铁律（孤儿输出也是地雷）**不擅自删除**，改以标注处置：
  - 若要用它：先跑 portfolio_risk.py 保证上游新鲜，再跑本脚本；
  - 若要下线：走目录卫生流程归档（删文件需 Kaka 授权）。
本脚本运行时会打印一次「无消费方」提示，避免产出被误当成活数据。

深度自检发现：当前组合 β=1.69（裸奔），且用"等金额权重"导致高 β 名字隐形主导。
成熟 PM 的第一杠杆不是找新因子，而是把风险预算做对。

做法（可证伪、工程化）：
  1) 用 portfolio_risk 的日收益表，对每只票回归沪深300算逐票 β（120日窗）。
  2) 风险平价初值：w_i ∝ 1/β_i  → 高 β 票自动降权，组合 β 趋近 1.0。
  3) 单主题 ≤30% 上限（佩雷斯纪律）截断后重归一到 100%。
  4) 用 lot_guard 把目标权重转成合规交易单位（688=200股起 / 创业板100股起）。
  5) 输出目标权重、组合 β、HHI、与当前仓位的增减手建议（只建议不执行）。

对比 portfolio_risk（只报警）：本脚本给出"如何把 β 从 1.69 降到 ~1.0 且不过度集中"的可落地路径。
"""
from __future__ import annotations
import json
from datetime import date
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
import portfolio_risk as PR
try:
    import lot_guard as LG
except Exception:
    LG = None
try:
    import lifecycle_overlay as life
except Exception:
    life = None

OUT_JSON = ROOT / "data" / "portfolio_risk_budget.json"
TARGET_BETA = 1.0
WIN = 120
THEME_CAP = 0.30


def per_name_beta(holdings, rets, mkt):
    betas = {}
    for h in holdings:
        code = h["ts_code"]
        if code in rets.columns:
            aligned = pd.concat([rets[code], mkt.rename("mkt")], axis=1).dropna().tail(WIN)
            if len(aligned) > 30 and aligned["mkt"].std() > 0:
                x = aligned["mkt"].values
                y = aligned[code].values
                betas[code] = float(np.cov(x, y)[0, 1] / np.var(x))
            else:
                betas[code] = 1.0
        else:
            betas[code] = 1.0
    return betas


def main():
    print("[risk_budget] ⚠️ 本脚本的产出 data/portfolio_risk_budget.json "
          "**无任何消费方**，且已 20 天未刷新 —— 结论仅供阅读，勿被其他脚本引用。")
    holdings = PR.load_holdings()
    if not holdings:
        print("[risk_budget] 无持仓"); return
    rets = PR.load_returns()
    mkt = PR.load_mkt_returns()
    res = PR.compute(holdings, rets, mkt)
    betas = per_name_beta(holdings, rets, mkt)

    rows = res["holdings"]
    total = res["total_cost_basis"]
    # 风险平价初值：w_i ∝ 1/β_i
    # 关键：1/β 归一化后的组合β = β的调和平均（仍≈1.7，到不了1.0）。
    # 要真正把组合β压到目标，必须引入杠杆因子 L = 目标β/调和平均β，
    # 使 gross = L（留 1-L 现金）。这是"目标β风险平价"的正确数学。
    raw = {r["code"]: 1.0 / max(betas[r["code"]], 0.3) for r in rows}
    S = sum(raw.values()) or 1.0
    beta_raw = sum((raw[c] / S) * betas[c] for c in raw)   # 调和平均β
    L = min(1.0, max(0.3, TARGET_BETA / beta_raw))          # gross 暴露（≤1，留现金）
    w = {c: raw[c] / S * L for c in raw}

    # 单主题上限截断（仅做主题内缩放+再分配，不把总和重归一，保持 gross≈L）
    theme_of = {r["code"]: r["theme"] for r in rows}
    cap_ok = False
    for _ in range(50):
        theme_w = {}
        for c, wt in w.items():
            theme_w[theme_of[c]] = theme_w.get(theme_of[c], 0.0) + wt
        excess = {th: max(0.0, tw - THEME_CAP) for th, tw in theme_w.items()}
        if not any(excess.values()):
            cap_ok = True; break
        reclaim = sum(excess.values())
        for c in w:
            if excess.get(theme_of[c], 0) > 0:
                w[c] *= (THEME_CAP / theme_w[theme_of[c]])
        under = {th: THEME_CAP - sum(wt for c, wt in w.items() if theme_of[c] == th)
                 for th in theme_w if excess.get(th, 0) == 0}
        tot_under = sum(under.values()) or 1.0
        for c in w:
            if excess.get(theme_of[c], 0) == 0:
                w[c] += reclaim * (under[theme_of[c]] / tot_under)

    # 目标 β / HHI
    port_beta = sum(w[c] * betas[c] for c in w)
    hhi = float(np.sum([v * v for v in w.values()]))

    # 转成合规交易手（对比当前）
    actions = []
    if LG is not None:
        for r in rows:
            code = r["code"]
            last = r.get("last_price") or r.get("cost") or 0
            cur_sh = r["shares"]
            tgt_w = w[code]
            tgt_mv = tgt_w * total
            tgt_sh = int(tgt_mv / last / 100) * 100 if last else cur_sh
            b = LG.board_of(code)
            lot = LG.STAR_MIN if b == "star" else LG.MAIN_MIN
            tgt_sh = max(0, (tgt_sh // lot) * lot)
            d = tgt_sh - cur_sh
            if abs(d) >= lot:
                actions.append({"code": code, "name": r["name"], "cur_shares": cur_sh,
                                 "tgt_shares": tgt_sh, "delta": d, "tgt_weight": round(tgt_w, 4),
                                 "compliant": LG.compliant_action_line(code, cur_sh)})

    out = {
        "as_of": date.today().isoformat(),
        "target_beta": TARGET_BETA,
        "current_portfolio_beta": res["portfolio_beta"],
        "risk_parity_portfolio_beta": round(port_beta, 3),
        "current_hhi": res["hhi"],
        "risk_parity_hhi": round(hhi, 4),
        "gross_exposure": round(sum(w.values()), 3),
        "cash_buffer": round(1.0 - sum(w.values()), 3),
        "cap_ok": cap_ok,
        "per_name_beta": {c: round(b, 3) for c, b in betas.items()},
        "target_weights": {c: round(v, 4) for c, v in sorted(w.items(), key=lambda x: -x[1])},
        "rebalance_actions": actions,
        "note": "只建议不执行；目标β=1.0靠杠杆因子L=目标β/调和平均β达成（gross=L,留现金），非归一化到100%。",
    }
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"当前β={res['portfolio_beta']} → 风险平价β={round(port_beta,3)}  "
          f"HHI {res['hhi']}→{round(hhi,4)}  gross={out['gross_exposure']} 现金={out['cash_buffer']} 主题达标={cap_ok}")
    print(f"  需调整 {len(actions)} 只（见 {OUT_JSON.name}）")


if __name__ == "__main__":
    main()
