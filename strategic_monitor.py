# -*- coding: utf-8 -*-
"""战略主题每日监控 v1 —— 评估 strategic_overlay.json 中各主题的战术触发条件。

数据驱动（§21/§23）：只对我们「已有数据源」的触发条件给确定状态；
依赖外部源（DRAM价/光刻胶进口/稀土价/Brent/Optimus产量/GROOT里程碑）的触发，
诚实标注「待接入(本环境外部网不可达)」，绝不编造状态。

输入：
  - data/strategic_overlay.json   (主题 + tactical_triggers)
  - data/pm_posture.json          (当日 regime + 真实板块动量快照 + 战略对账)
输出：
  - data/strategic_monitor.json   (每主题触发状态看板)
  - output/recap/strategic_monitor_{date}.md
"""
from __future__ import annotations
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OVERLAY = ROOT / "data" / "strategic_overlay.json"
POSTURE = ROOT / "data" / "pm_posture.json"
OUT_JSON = ROOT / "data" / "strategic_monitor.json"


def load(p):
    return json.load(open(p, encoding="utf-8")) if p.exists() else {}


def main() -> None:
    ov = load(OVERLAY)
    posture = load(POSTURE)
    themes = ov.get("themes", [])
    mom = posture.get("sector_momentum_snapshot", {})
    regime = posture.get("regime", "UNKNOWN")

    # ── A股可内部判定的触发（基于真实板块动量 + regime） ──────────────
    semi = mom.get("半导体", {})
    semi_zdf20 = semi.get("zdf20")
    semi_trend = semi.get("trend", "")
    # SEMI 动量转正触发：20日由负转正 且 趋势不再"转弱"
    semi_momentum_triggered = (semi_zdf20 is not None and semi_zdf20 > 0
                               and "转弱" not in semi_trend)
    # regime 去险触发：脱离 MANIC_END
    regime_de_risked = regime not in ("MANIC_END", "MANIC")

    def ext_pending(note="外部源未接入(本环境外部网不可达)"):
        return {"status": "PENDING_EXTERNAL", "note": note}

    board = []
    for t in themes:
        tid = t["id"]
        triggers = []
        # 内置可判定触发
        if tid == "policy":
            triggers.append({"key": "SEMI动量转正(战术回升至战略核心25%的先决)",
                             "status": "TRIGGERED" if semi_momentum_triggered else "NOT_YET",
                             "evidence": f"半导体zdf20={semi_zdf20}%, trend={semi_trend}"})
            triggers.append({"key": "地方专项细则/大基金三期出资公告", **ext_pending()})
        elif tid == "japan_materials_control":
            triggers.append({"key": "国产光刻胶中标/验证通过公告", **ext_pending()})
            triggers.append({"key": "稀土出口反制表态", **ext_pending()})
            triggers.append({"key": "SEMI材料板块动量(内部代理)",
                             "status": "WATCH", "note": f"半导体zdf20={semi_zdf20}%(转弱则谨慎)"})
        elif tid == "storage_cycle":
            triggers.append({"key": "DRAM/NAND现货价周度拐头", **ext_pending()})
            triggers.append({"key": "龙头财报指引下修", **ext_pending()})
            triggers.append({"key": "regime去险(移动止盈解除前提)",
                             "status": "TRIGGERED" if regime_de_risked else "NOT_YET",
                             "evidence": f"regime={regime}"})
        elif tid == "nvidia_jensen":
            triggers.append({"key": "Vera Rubin出货节奏", **ext_pending()})
            triggers.append({"key": "GROOT量产里程碑", **ext_pending()})
        elif tid == "musk_layout":
            triggers.append({"key": "Optimus周度产量披露", **ext_pending()})
            triggers.append({"key": "Terafab动工", **ext_pending()})
        elif tid == "middle_east":
            triggers.append({"key": "Brent破$100且冲突升级", **ext_pending()})
            triggers.append({"key": "冲突缓和(避险溢价回吐)", **ext_pending()})

        n_trig = len(triggers)
        n_ext = sum(1 for x in triggers if x.get("status") == "PENDING_EXTERNAL")
        n_fired = sum(1 for x in triggers if x.get("status") == "TRIGGERED")
        board.append({
            "id": tid, "name": t["name"], "conviction": t["conviction"],
            "tilt_direction": t["tilt_direction"],
            "triggered_count": n_fired, "external_pending_count": n_ext,
            "total_triggers": n_trig,
            "triggers": triggers,
        })

    res = {
        "as_of": date.today().isoformat(),
        "regime": regime,
        "semi_momentum_triggered": semi_momentum_triggered,
        "regime_de_risked": regime_de_risked,
        "note": "只对我们已有数据源(板块动量/regime)给确定状态；外部触发诚实标注PENDING_EXTERNAL，不编造。",
        "themes": board,
    }
    OUT_JSON.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    # 控制台 + md
    print(f"=== 战略主题监控 · {res['as_of']} · regime={regime} ===")
    print(f"SEMI动量转正(战术回升先决): {'是' if semi_momentum_triggered else '否'} ｜ regime去险: {'是' if regime_de_risked else '否'}")
    for b in board:
        print(f"\n● {b['name']}  [conviction={b['conviction']}]")
        for tr in b["triggers"]:
            print(f"   - [{tr['status']:<16}] {tr['key']}")
    print(f"\n→ 已写 {OUT_JSON.name}")

    lines = [
        f"# 战略主题监控看板 · {res['as_of']}",
        "",
        f"> regime=**{regime}** ｜ SEMI动量转正(战术回升至战略核心25%先决): **{'是' if semi_momentum_triggered else '否'}** ｜ regime去险: **{'是' if regime_de_risked else '否'}**",
        f"> {res['note']}",
        "",
        "## 各主题战术触发状态",
    ]
    for b in board:
        lines.append(f"\n### {b['name']} 〔conviction={b['conviction']} · 方向={b['tilt_direction']}〕")
        for tr in b["triggers"]:
            lines.append(f"- **[{tr['status']}]** {tr['key']}"
                         + (f" —— {tr['evidence']}" if tr.get('evidence') else "")
                         + (f"（{tr['note']}）" if tr.get('note') and not tr.get('evidence') else ""))
    lines += ["", "> 触发=可行动信号；NOT_YET=条件未满足；PENDING_EXTERNAL=依赖外部数据源（DRAM价/光刻胶进口/稀土价/Brent/Optimus/GROOT），本环境外部网不可达，需接入后自动判定。"]
    (ROOT / "output" / "recap").mkdir(parents=True, exist_ok=True)
    md = ROOT / "output" / "recap" / f"strategic_monitor_{res['as_of']}.md"
    md.write_text("\n".join(lines), encoding="utf-8")
    print(f"→ 已写 {md.name}")


if __name__ == "__main__":
    main()
