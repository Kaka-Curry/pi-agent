"""HBM / 存储链 A 股跟踪池（扩 universe 用）

为什么存在
----------
主因子面板 input_data_enriched.csv 是 187 只成长宇宙，偏半导体/光模块，
**未覆盖完整的 HBM / 存储 / DDR5 / 先进封装链**（尤其 HBM 上游材料与封测）。
而渗透率研究（knowledge/perez_cycle_and_sectors.md）显示 HBM 占 DRAM 比重
2026 年约 27.6% → 2030 年约 58%，处于 SCALE 主升区，是 AI 基础设施的另一条
「卖铲人」主线。本模块独立维护这份清单，供：
  - rebound_setup 反弹指纹扫描扩展候选；
  - mainline 板块主线扫描补充（HBM/存储动量共振）；
  - 日常跟踪（行情需独立拉取，不在 187 面板内）。

主题 → 生命周期档位（复用 lifecycle_overlay 口径）：HBM/材料/封测=SCALE，传统DRAM=MATURE。
代码人工标注，行情需外部喂入（mcp westock / tushare）。
"""
from __future__ import annotations

from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent
POOL_JSON = ROOT / "data" / "storage_universe.json"

# 主题 → 生命周期档位（佩雷斯 overlay 口径）
STORAGE_TIER = {
    "HBM": "SCALE",            # 高带宽存储，占DRAM比重27.6%→58%
    "HBM_MATERIAL": "SCALE",   # HBM上游材料（环氧塑封料/前驱体/硅微粉/电镀液）
    "HBM_PACKAGING": "SCALE",  # HBM先进封装（TSV/2.5D）
    "DRAM_NOR": "SCALE",       # 存储颗粒（NOR/NAND/DRAM模组）
    "ADV_PACKAGING": "SCALE",  # 先进封装（通用）
    "DRAM_CYCLICAL": "MATURE", # 传统DRAM周期，已成熟
}

# 代码 -> (名称, 主题)
STORAGE_UNIVERSE = {
    # ── HBM / 存储颗粒 ──
    "300475.SZ": ("香农芯创", "HBM"),
    "688525.SH": ("佰维存储", "HBM"),
    "301308.SZ": ("江波龙", "HBM"),
    "603986.SH": ("兆易创新", "HBM"),
    "300223.SZ": ("君正股份", "DRAM_NOR"),
    "688766.SH": ("普冉股份", "DRAM_NOR"),
    "688110.SH": ("东芯股份", "DRAM_NOR"),
    "688123.SH": ("聚辰股份", "DRAM_NOR"),
    "688416.SH": ("恒烁股份", "DRAM_NOR"),
    # ── HBM 上游材料 ──
    "002409.SZ": ("雅克科技", "HBM_MATERIAL"),   # 前驱体
    "688535.SH": ("华海诚科", "HBM_MATERIAL"),   # 环氧塑封料 EMC
    "688300.SH": ("联瑞新材", "HBM_MATERIAL"),   # 硅微粉
    "688035.SH": ("德邦科技", "HBM_MATERIAL"),   # 芯片粘接材料
    "688720.SH": ("艾森股份", "HBM_MATERIAL"),   # 电镀液
    "688019.SH": ("安集科技", "HBM_MATERIAL"),   # CMP 抛光液
    "300398.SZ": ("飞凯材料", "HBM_MATERIAL"),   # 环氧塑封料
    # ── HBM / 先进封装 ──
    "000021.SZ": ("深科技", "HBM_PACKAGING"),     # 沛顿，存储封测
    "002156.SZ": ("通富微电", "HBM_PACKAGING"),
    "600584.SH": ("长电科技", "HBM_PACKAGING"),   # XDFOI
    "600667.SH": ("太极实业", "HBM_PACKAGING"),   # 海太，SK海力士封测
    "688362.SH": ("甬矽电子", "HBM_PACKAGING"),
    "603005.SH": ("晶方科技", "HBM_PACKAGING"),
}


def storage_codes() -> list[str]:
    return list(STORAGE_UNIVERSE.keys())


def storage_meta(code: str) -> dict:
    """返回 {name, theme, tier}；未知代码返回空 dict。"""
    if code not in STORAGE_UNIVERSE:
        return {}
    name, theme = STORAGE_UNIVERSE[code]
    return {"name": name, "theme": theme, "tier": STORAGE_TIER.get(theme)}


def export_json() -> None:
    """导出为 data/storage_universe.json（供外部扫描脚本读取）。"""
    out = {
        "as_of": "2026-08-14",
        "note": "HBM/存储链A股跟踪池；行情需外部独立拉取，不在187成长宇宙内",
        "tier_map": STORAGE_TIER,
        "universe": [
            {"code": c, "name": n, "theme": t, "tier": STORAGE_TIER.get(t)}
            for c, (n, t) in STORAGE_UNIVERSE.items()
        ],
    }
    ROOT.joinpath("data").mkdir(exist_ok=True)
    POOL_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


def scan_storage(enriched_csv: str | None = None) -> dict:
    """把存储池接入扫描：

    - 与 187 成长宇宙面板求重叠（overlap），面板内的标的可直接用 rebound/mainline 逻辑；
    - 面板外的标的产出 watchlist（行情需外部 mcp westock 拉取）；
    - 面板内标的顺手打反弹指纹（ret_60d≤-20% 视为 REBOUND_CANDIDATE）。

    返回结构化结果，写 data/storage_scan.json，供 daily_core / rebound 扩展消费。
    """
    import pandas as pd

    in_panel: list[str] = []
    panel_latest: dict[str, dict] = {}
    if enriched_csv:
        try:
            d = pd.read_csv(enriched_csv, usecols=[
                "trade_date", "ts_code", "ret_60d", "ret_20d", "ret_5d", "close"])
            d = d.dropna(subset=["trade_date"]).copy()
            d["trade_date"] = pd.to_datetime(d["trade_date"])
            latest = d.sort_values("trade_date").groupby("ts_code").tail(1)
            for _, r in latest.iterrows():
                panel_latest[r["ts_code"]] = {
                    "ret_60d": r.get("ret_60d"), "ret_20d": r.get("ret_20d"),
                    "ret_5d": r.get("ret_5d"), "close": r.get("close"),
                }
            in_panel = [c for c in STORAGE_UNIVERSE if c in set(latest["ts_code"])]
        except Exception as e:
            print(f"[storage] 面板读取失败: {e}")

    rows = []
    for c, (n, t) in STORAGE_UNIVERSE.items():
        meta = {"code": c, "name": n, "theme": t, "tier": STORAGE_TIER.get(t),
                "in_panel": c in in_panel}
        if c in panel_latest:
            p = panel_latest[c]
            meta.update({k: (round(float(v), 4) if pd.notna(v) else None)
                         for k, v in p.items()})
            # 反弹指纹：深坑（面板内才打得动）
            meta["signal"] = "REBOUND_CANDIDATE" if (
                pd.notna(p.get("ret_60d")) and p["ret_60d"] <= -0.20) else "WATCH"
        else:
            meta["signal"] = "WATCH_EXTERNAL"  # 需外部行情
        rows.append(meta)

    out = {
        "as_of": "2026-08-14",
        "n_total": len(STORAGE_UNIVERSE),
        "n_in_panel": len(in_panel),
        "overlap_codes": in_panel,
        "watchlist_external": [r["code"] for r in rows if not r["in_panel"]],
        "rebound_candidates": [r["code"] for r in rows if r.get("signal") == "REBOUND_CANDIDATE"],
        "rows": rows,
    }
    ROOT.joinpath("data").mkdir(exist_ok=True)
    scan_path = ROOT / "data" / "storage_scan.json"
    scan_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    from collections import Counter
    export_json()
    cnt = Counter(t for _, t in STORAGE_UNIVERSE.values())
    print(f"[HBM/存储池] 共 {len(STORAGE_UNIVERSE)} 只；主题分布 {dict(cnt)}")
    print(f"[导出] {POOL_JSON}")
    # 接入扫描
    res = scan_storage(str(ROOT / "data" / "input_data_enriched.csv"))
    print(f"[扫描] 面板重叠 {res['n_in_panel']}/{res['n_total']} 只；"
          f"反弹候选 {res['rebound_candidates'] or '无'}")
    print(f"[导出] {ROOT / 'data' / 'storage_scan.json'}")
    print("\n代码        名称        主题            tier        in_panel  signal")
    print("-" * 70)
    for r in res["rows"]:
        print(f"{r['code']:12} {r['name']:10} {r['theme']:16} {r['tier']:8} "
              f"{str(r['in_panel']):5}  {r['signal']}")
