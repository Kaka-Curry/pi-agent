"""产业生命周期 / 渗透率 overlay —— 佩雷斯框架的工程化接入层。

作用：给个股/板块打"生命周期档位"，作为评分系统的结构性 overlay（非 ML 训练特征）。
档位定义（见 knowledge/perez_cycle_and_sectors.md §2.2）：
    EARLY      <3%   导入前夜（安装期·爆发）   高期权/高波动/小仓试错
    INFLECTION 3-15% 加速拐点（十倍股主战场）   重仓但不追高
    SCALE      15-50% 陡峭主升（安装期·狂热）   业绩兑现主仓区
    MATURE     >50%   成熟饱和（部署期·成熟）   降级观察/防饱和

数据性质：渗透率为机构预测（2026-08 时点），会修正；本模块仅做定位，
          不替代实时行情与因子回测。接入时由 indicator_scoreboard 调用。

注意：本模块是"定性框架"的工程外壳，定性判断来自研究底稿，
      个股主题归属为人工标注（非自动识别），新增标的需手动补表。
"""
from __future__ import annotations

# 生命周期档位
TIER = {
    "EARLY": "导入前夜(<3%渗透率)",
    "INFLECTION": "加速拐点(3%-15%)",
    "SCALE": "陡峭主升(15%-50%)",
    "MATURE": "成熟饱和(>50%)",
}

# 主题 -> 档位（2026-08 机构预测口径，来源见 knowledge 文档）
THEME_TIER = {
    "CPO_NPO": "EARLY",        # CPO渗透率<1%(2026)->35%(2030)
    "TFLN": "EARLY",           # 薄膜铌酸锂，CPO/NPO上游材料，更早期
    "SILICON_PHOTONICS": "SCALE",  # 硅光在800G/1.6T渗透50%-70%(2026)
    "OPTICAL_800G_1P6T": "SCALE",  # 800G标配+1.6T商用元年，规模化主升
    "HBM": "SCALE",            # HBM占DRAM 27.6%(2026)->58%(2030)
    "DRAM_CYCLICAL": "MATURE", # 传统DRAM周期成熟
    "ADV_PACKAGING": "SCALE",  # 先进封装，AI双轮之一
    "SEMI_EQUIP": "SCALE",     # 半导体设备，周期+结构
    "SEMI_MATERIAL": "SCALE", # 半导体材料（特气/靶材/焊料）
    "SEMI_CHIP": "SCALE",     # 芯片设计（GPU/射频等）
    "AI_SERVER": "SCALE",     # AI服务器/算力链（FPC/液冷/电源）
    "CERAMIC_PKG": "SCALE",     # 陶瓷封装（三环等）
}

# ts_code -> 主题（我们跟踪/持仓的 AI 基础设施标的，人工标注）
# 仅覆盖已知标的；不在表的返回 None，由调用方降级处理
STOCK_THEME = {
    # 光模块 / CPO / 硅光
    "300620.SZ": "TFLN",          # 光库科技 薄膜铌酸锂
    "300757.SZ": "SILICON_PHOTONICS",  # 罗博特科 硅光
    "300308.SZ": "OPTICAL_800G_1P6T",  # 中际旭创
    "300502.SZ": "OPTICAL_800G_1P6T",  # 新易盛
    "300394.SZ": "OPTICAL_800G_1P6T",  # 天孚通信 光引擎
    "688313.SH": "SILICON_PHOTONICS",  # 仕佳光子 AWG
    "601869.SH": "OPTICAL_800G_1P6T",  # 长飞光纤
    "688205.SH": "OPTICAL_800G_1P6T",  # 德科立
    "688195.SH": "SILICON_PHOTONICS",  # 腾景科技 光学元件
    "300570.SZ": "OPTICAL_800G_1P6T",  # 太辰光
    # HBM / 存储（多数不在187宇宙，建独立池用）
    "300475.SZ": "HBM",          # 香农芯创
    "688525.SH": "HBM",          # 佰维存储
    "301308.SZ": "HBM",          # 江波龙
    "603986.SH": "HBM",          # 兆易创新
    "000021.SZ": "ADV_PACKAGING",  # 深科技 封测
    "002156.SZ": "ADV_PACKAGING",  # 通富微电
    # 半导体设备 / 封装
    "688012.SH": "SEMI_EQUIP",   # 中微公司 刻蚀
    "300408.SZ": "CERAMIC_PKG",  # 三环集团 陶瓷封装
    "301377.SZ": "SEMI_EQUIP",   # 鼎泰高科（标注待核，设备/材料）
    # —— 真实持仓（data/holdings.json, 2026-08-13）——
    "688146.SH": "SEMI_MATERIAL", # 中船特气 电子特气
    "688025.SH": "SEMI_EQUIP",   # 杰普特 激光设备
    "688700.SH": "SEMI_EQUIP",   # 东威科技 电镀设备（PCB/半导体）
    "300474.SZ": "SEMI_CHIP",    # 景嘉微 GPU/军工芯片
    "300657.SZ": "AI_SERVER",    # 弘信电子 FPC/柔性电子（AI服务器）
    "300548.SZ": "OPTICAL_800G_1P6T", # 长芯博创 光通信
    "300666.SZ": "SEMI_MATERIAL", # 江丰电子 靶材
    "301319.SZ": "SEMI_MATERIAL", # 唯特偶 焊料
    "002957.SZ": "SEMI_EQUIP",   # 科瑞技术 自动化设备
    # —— 2026-09-03 补录：当时 STOCK_THEME 只覆盖 11 只持仓中的 3 只，
    #    其余 8 只静默落 UNKNOWN → portfolio_risk 输出「UNKNOWN 71%」的假主题暴露，
    #    并据此报出一条**凭空产生**的纪律 breach（UNKNOWN 71% > 30% 上限）。
    #    分类依据：data/sector_map.json 的 business 原文 + universe.STOCK_THEME_TAGS，
    #    两表不一致的用 ⚠️ 标出并注明分歧（不擅自替 Kaka 拍板）。
    "600183.SH": "AI_SERVER",    # 生益科技 覆铜板/粘结片/算力PCB（sector_map high）
    "601208.SH": "AI_SERVER",    # 东材科技 覆铜板/功能膜/算力PCB（sector_map medium）
    "603256.SH": "AI_SERVER",    # 宏和科技 电子级玻纤布→CCL上游（sector_map high）
    "600206.SH": "SEMI_MATERIAL",  # 有研新材 靶材/半导体材料/InP衬底（类比江丰电子）
    "001309.SZ": "HBM",          # 德明利 存储主控+模组（类比江波龙/佰维）
    "300857.SZ": "HBM",          # 协创数据 存储模组/物联网终端
    "688167.SH": "SEMI_EQUIP",   # ⚠️待核 炬光科技 激光光学元器件/半导体激光（类比杰普特）；
                                 #       亦可归 SILICON_PHOTONICS（光芯片），取决于是否押光芯片逻辑
    "600176.SH": "AI_SERVER",    # ⚠️待核 中国巨石 主业玻纤，电子布→CCL链为 AI 逻辑；
                                 #       sector_map 归 EQUIP、universe 标签归覆铜板链，两表不一致
    # —— 2026-09-10：C2 接 daily_core 后，现网 4 只不得静默 UNKNOWN ——
    "688807.SH": "OPTICAL_800G_1P6T",  # 优迅股份 光芯片/CPO
    "688183.SH": "AI_SERVER",          # 生益电子 算力PCB
    "300760.SZ": "MEDICAL_DEVICE",     # 迈瑞医疗；非佩雷斯主线，单独主题避免 UNKNOWN
    "300776.SZ": "SEMI_EQUIP",         # 帝尔激光 光伏激光设备
}

# 佩雷斯环境 overlay：判定当前处于 AI 安装期狂热段时的规则
PERIOD_OVERLAY = {
    "phase": "INSTALL_FRENZY",   # AI 安装期·狂热（2026-08 定性判断）
    "rules": {
        "strategic_overweight": ["OPTICAL_800G_1P6T", "CPO_NPO", "TFLN", "HBM", "ADV_PACKAGING"],
        "single_theme_cap": 0.30,      # 单主题集中度硬上限（防泡沫）
        "early_tier_single_cap": 0.08, # EARLY 档单票上限
        "keep_cash_buffer": True,      # 保留现金应对转折点
    },
}


def lifecycle_tier(ts_code: str) -> str | None:
    """返回个股生命周期档位；未知标的返回 None。"""
    theme = STOCK_THEME.get(ts_code)
    if theme is None:
        return None
    return THEME_TIER.get(theme)


def theme_of(ts_code: str) -> str | None:
    return STOCK_THEME.get(ts_code)


def is_strategic(theme: str | None) -> bool:
    """主题是否属于安装期战略超配（卖铲人）清单。"""
    if theme is None:
        return False
    return theme in PERIOD_OVERLAY["rules"]["strategic_overweight"]


def tier_weight_adj(tier: str | None) -> float:
    """生命周期档位对主线信号权重的乘子（overlay 用）。

    EARLY 高波动->折让；INFLECTION/SCALE 主战区->上浮；MATURE->降级。
    """
    if tier is None:
        return 1.0
    return {
        "EARLY": 0.7,
        "INFLECTION": 1.25,
        "SCALE": 1.15,
        "MATURE": 0.6,
    }.get(tier, 1.0)


if __name__ == "__main__":
    # 自检：打印已知标的的档位
    for code, th in STOCK_THEME.items():
        print(f"{code:12} {th:22} -> tier={THEME_TIER[th]:8} adj={tier_weight_adj(THEME_TIER[th])}")
    print("\nPERIOD_OVERLAY:", PERIOD_OVERLAY["phase"])
