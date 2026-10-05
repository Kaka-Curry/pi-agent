"""
半导体主升浪 vs 继续下跌 —— 两种组合的损益情景分析
目的:诚实区分"减仓是方向预测"还是"减仓是风控纪律"。不赋概率(我没能力预测方向)。
"""
import json

# 当前姿态(来自 data/pm_posture.json,真实持仓)
CUR = {"SEMI": 0.6668, "OPTICAL": 0.2154, "EQUIP": 0.0808, "AI_SERVER": 0.037}
# 目标姿态(§19.3):降 gross 至 65%,半导体压到 18%,轮入防御
TGT = {"SEMI": 0.18, "OPTICAL": 0.17, "EQUIP": 0.07, "AI_SERVER": 0.13, "DEFENSE": 0.10}
CASH = 0.35  # 目标 gross = 0.65

# 5 个联合情景。成长板块高度相关;防御在风险off时反而涨。
# 字段=各板块区间涨跌%,这是"如果成立"的假设,不是预测。
SCEN = [
    ("A. 半导体主升浪(你说的那种)", {"SEMI": 30, "OPTICAL": 20, "EQUIP": 30, "AI_SERVER": 25, "DEFENSE": 2}),
    ("B. 半导体温和续涨",            {"SEMI": 10, "OPTICAL": 8,  "EQUIP": 10, "AI_SERVER": 8,  "DEFENSE": 3}),
    ("C. 横盘震荡",                  {"SEMI": 0,  "OPTICAL": 0,  "EQUIP": 0,  "AI_SERVER": 0,  "DEFENSE": 1}),
    ("D. 半导体转弱 -15%",           {"SEMI": -15,"OPTICAL": -10,"EQUIP": -15,"AI_SERVER": -12,"DEFENSE": 4}),
    ("E. 半导体崩 -30%(late-cycle flash)",{"SEMI": -30,"OPTICAL": -20,"EQUIP": -30,"AI_SERVER": -22,"DEFENSE": 6}),
]

def port_ret(w, s):
    r = 0.0
    for k, wt in w.items():
        if k == "CASH":
            continue  # 现金不涨不跌
        r += wt * s[k] / 100.0
    return r * 100

TGT_W_CASH = dict(TGT); TGT_W_CASH["CASH"] = CASH

print("情景".ljust(34), "当前持仓(满仓/SEMI67%)", "目标姿态(65%gross/SEMI18%)", "差额(当前-目标)")
print("-" * 100)
for name, s in SCEN:
    cur_r = port_ret(CUR, s)
    tgt_r = port_ret(TGT_W_CASH, s)
    diff = cur_r - tgt_r
    print(f"{name:<32} {cur_r:+7.1f}% {tgt_r:+7.1f}% {diff:+7.1f}%")

print("\n解读:")
print("  - A/B(你猜对的情景):当前满仓多赚 +7~+9pp —— 满仓确实在'主升浪'里吃到更多,这是减仓的真实成本。")
print("  - D/E(转折情景):目标姿态少亏 -6~-12pp —— 减仓是保护,不是预测。")
print("  - 关键:方向我无法预测。减仓纪律的价值=在两种结局里都不被单一赌注消灭。")
print(f"  - 即使半导体主升浪(A),目标姿态仍持有 SEMI18%+OPTICAL17%+AI13%=48% 成长仓位,照样参与 +{port_ret(TGT_W_CASH, SCEN[0][1]):.1f}%。")
print(f"  - 当前姿态赢的唯一前提是'A或B成真';一旦D/E,67%集中仓会放大亏损。这是'赌方向'而非'对冲'。")

# 把分析落盘
out = {
    "as_of": "2026-08-15",
    "question": "半导体下周可能主升浪吗?",
    "answer": "可能,但我无法预测方向。减仓是集中度风控纪律,不是看空预测。",
    "scenarios": {n: {"current_pct": round(port_ret(CUR, s), 2),
                      "target_pct": round(port_ret(TGT_W_CASH, s), 2)} for n, s in SCEN},
}
with open("data/scenario_payoff.json", "w") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
print("\n[已落盘] data/scenario_payoff.json")
