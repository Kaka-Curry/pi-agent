#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
买入前公告闸门 buy_gate_check.py
=================================
补齐「买入前只查动量、不查公告」的缺口。

背景（真实教训）：
  2026-09-01 以 188.35 买入腾景科技 688195。
  而 8/31 18:57 已公告《股东询价转让计划书》，
  9/1 16:04 公告《股东询价转让定价情况提示性公告》，定价 170 元/股。
  → 买入价比产业资本出货价高 10.8%，且这是买入时可见的公开信息。

  同期动量闸门 mom_gate_check.py 只查价量因子，对公告完全盲。
  本脚本补公告这一维。

设计原则
--------
1. 只做「风险提示 + 阻断」，不产生任何买入信号。
2. 分三级：HIGH(禁买) / MID(警示) / INFO(中性利好，忽略)。
3. 命中 HIGH → 退出码 1，可被上层流水线当作硬阻断。
4. **不静默**：无法获取公告数据时明确 FAIL，不假装"无风险"。

用法
----
本脚本是纯分析器（自身不联网）。公告数据由调用方（agent）通过 MCP
拉取后传入：

    # 方式 A：从文件读入
    python3 buy_gate_check.py --file notices.json

    # 方式 B：从 stdin 读入
    cat notices.json | python3 buy_gate_check.py

    # 方式 C：直接传 JSON 字符串
    python3 buy_gate_check.py --json '{"sh688195": [...]}'

输入格式（与 westock data_notice 返回结构兼容）:
    {
      "sh688195": [
        {"title": "腾景科技：...股东询价转让定价情况提示性公告",
         "time": "2026-09-01 16:04:19", "id": "nos..."},
        ...
      ]
    }

也可传 westock 原始信封（{"ok":true,"data":{"data":[...]}} 单只模式），
脚本会自动识别。

可选参数
--------
    --days N     只检查最近 N 天的公告（默认 15）
    --show-all   连 INFO 级也打印（默认折叠）
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta

# ---------------------------------------------------------------- 风险词典
# 说明：按 A 股公告语境整理。每条 = (正则, 说明)
# HIGH = 产业资本/监管/基本面负面，买入前应阻断或至少强制人工确认
HIGH_PATTERNS: list[tuple[str, str]] = [
    (r"减持|拟减持|减持计划|减持完毕|减持进展", "股东减持"),
    (r"询价转让|协议转让|股份转让", "股东转让（产业资本出货）"),
    (r"定价情况", "⚠ 含转让定价，必须读取具体价格并与现价比较"),
    (r"业绩预亏|预亏|首亏|续亏|业绩预减|预减|净利.*下降|业绩下滑", "业绩负面"),
    (r"问询函|关注函|监管函|监管工作函|立案|调查|处罚|违规|警示函|自律监管", "监管风险"),
    (r"退市|暂停上市|ST|\*ST", "退市/ST 风险"),
    (r"司法冻结|冻结|拍卖|强制执行|轮候冻结", "司法风险"),
    (r"高比例质押|质押.*平仓|平仓风险|质押.*违约", "质押风险"),
    (r"商誉减值|资产减值|计提.*准备", "减值风险"),
    (r"重大诉讼|重大仲裁|诉讼.*进展", "重大诉讼"),
    (r"终止.*重组|重组.*终止|重组.*失败", "重组失败"),
    (r"审计.*保留意见|无法表示意见|否定意见", "审计非标"),
]

# MID = 需人工判断，不构成硬性阻断
MID_PATTERNS: list[tuple[str, str]] = [
    (r"解禁|限售股上市流通|限售.*流通", "限售解禁（供给冲击）"),
    (r"定增|非公开发行|向特定对象发行|配股|可转债|可转换公司债券", "潜在摊薄"),
    (r"质押", "股权质押"),
    (r"辞职|离任|变更.*负责人|变更.*董事|变更.*高管", "高管变动"),
    (r"对外担保|担保.*公告", "对外担保"),
    (r"股东.*权益变动|权益变动", "权益变动"),
    (r"大宗交易", "大宗交易"),
]

# INFO = 中性或正面，折叠不显示
INFO_PATTERNS: list[tuple[str, str]] = [
    (r"业绩预增|预增|扭亏|净利.*增长", "业绩正面"),
    (r"回购|增持", "回购/增持"),
    (r"中标|合同|订单|框架协议", "业务利好"),
    (r"分红|派息|权益分派", "分红"),
    (r"股权激励|员工持股", "股权激励"),
    (r"专利|新产品|认证|量产|突破", "技术/产品进展"),
    (r"投资者关系活动|调研", "投关活动"),
    (r"年度报告|半年度报告|季度报告|半年报|一季报|三季报", "定期报告"),
    (r"工作细则|管理制度|章程|议事规则", "治理文件"),
    (r"工商变更|营业执照", "工商变更"),
    (r"业绩说明会|股东大会|董事会决议|监事会", "常规会议"),
]


def classify(title: str) -> tuple[str, list[str]]:
    """返回 (等级, 命中说明列表)。等级 HIGH/MID/INFO/NONE"""
    hits: list[str] = []
    for pat, desc in HIGH_PATTERNS:
        if re.search(pat, title):
            hits.append(desc)
    if hits:
        return "HIGH", hits
    for pat, desc in MID_PATTERNS:
        if re.search(pat, title):
            hits.append(desc)
    if hits:
        return "MID", hits
    for pat, desc in INFO_PATTERNS:
        if re.search(pat, title):
            hits.append(desc)
    if hits:
        return "INFO", hits
    return "NONE", []


def parse_time(t: str) -> datetime | None:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(t)[: len(fmt) + 2].strip(), fmt)
        except ValueError:
            continue
    return None


def normalize(raw: dict) -> dict[str, list[dict]]:
    """兼容多种输入结构 → {symbol: [notice, ...]}"""
    out: dict[str, list[dict]] = {}

    # 单只 westock 信封: {"ok":true,"data":{"data":[...]}}
    if "data" in raw and isinstance(raw["data"], dict) and "data" in raw["data"]:
        rows = raw["data"]["data"] or []
        if rows:
            sym = rows[0].get("symbol", "UNKNOWN")
            out[sym] = rows
        return out

    for k, v in raw.items():
        if k in ("ok", "code", "message", "msg"):
            continue
        if isinstance(v, list):
            out[k] = [x for x in v if isinstance(x, dict)]
        elif isinstance(v, dict) and "data" in v:
            out[k] = [x for x in (v["data"] or []) if isinstance(x, dict)]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="买入前公告闸门（纯分析器，不联网）")
    ap.add_argument("--file", help="公告 JSON 文件路径")
    ap.add_argument("--json", help="公告 JSON 字符串")
    ap.add_argument("--days", type=int, default=15, help="只检查最近 N 天（默认 15）")
    ap.add_argument("--show-all", action="store_true", help="连 INFO 级也打印")
    args = ap.parse_args()

    # ---- 载入数据 ----
    if args.file:
        try:
            raw = json.load(open(args.file, encoding="utf-8"))
        except Exception as e:
            print(f"🔴 读取文件失败：{e}")
            return 2
    elif args.json:
        try:
            raw = json.loads(args.json)
        except Exception as e:
            print(f"🔴 JSON 解析失败：{e}")
            return 2
    else:
        try:
            raw = json.load(sys.stdin)
        except Exception as e:
            print(f"🔴 未提供公告数据（--file / --json / stdin），或解析失败：{e}")
            print("   本脚本不联网：请由调用方先用公告接口取数再传入。")
            return 2

    data = normalize(raw)
    if not data:
        print("🔴 未识别到任何公告数据 — 不能据此判定「无风险」，检查中止。")
        return 2

    cutoff = datetime.now() - timedelta(days=args.days)
    n_high = n_mid = 0
    blocked: list[str] = []
    missing: list[str] = []

    print("=" * 72)
    print("  买入前公告闸门")
    print(f"  检查窗口：最近 {args.days} 天（{cutoff:%Y-%m-%d} 起）")
    print("=" * 72)

    for sym, rows in data.items():
        # 取不到公告 ≠ 没有风险。空列表多半是接口故障/代码传错，
        # 静默放行等于把「未知」当「安全」——这是本闸最危险的失效模式。
        if not rows:
            missing.append(sym)
            print(f"\n【{sym}】 🔴 未取到任何公告 —— 无法判定风险，按「未知」处理（非无风险）")
            continue

        recent = []
        for r in rows:
            t = parse_time(r.get("time") or r.get("update_time") or "")
            if t is None or t >= cutoff:
                recent.append((t, r))
        recent.sort(key=lambda x: (x[0] is None, x[0] or datetime.min), reverse=True)

        highs = [(t, r, h) for t, r in recent if classify(r.get("title", ""))[0] == "HIGH"
                 for h in [classify(r.get("title", ""))[1]]]
        mids = [(t, r, h) for t, r in recent if classify(r.get("title", ""))[0] == "MID"
                for h in [classify(r.get("title", ""))[1]]]
        infos = [(t, r, h) for t, r in recent if classify(r.get("title", ""))[0] == "INFO"
                 for h in [classify(r.get("title", ""))[1]]]

        n_high += len(highs)
        n_mid += len(mids)
        if highs:
            blocked.append(sym)

        print(f"\n【{sym}】 共 {len(recent)} 条（窗口内）")
        if highs:
            print(f"  🔴 高风险 {len(highs)} 条 —— 禁止买入 / 需人工逐条确认")
            for t, r, hh in highs:
                ts = t.strftime("%m-%d %H:%M") if t else "??"
                print(f"     [{ts}] {r.get('title', '')}")
                print(f"        └ 命中：{' / '.join(hh)}")
        if mids:
            print(f"  🟡 中风险 {len(mids)} 条 —— 需人工判断")
            for t, r, hh in mids[:6]:
                ts = t.strftime("%m-%d %H:%M") if t else "??"
                print(f"     [{ts}] {r.get('title', '')[:56]}")
                print(f"        └ 命中：{' / '.join(hh)}")
        if args.show_all and infos:
            print(f"  🟢 中性/利好 {len(infos)} 条（折叠）")
            for t, r, hh in infos[:5]:
                ts = t.strftime("%m-%d %H:%M") if t else "??"
                print(f"     [{ts}] {r.get('title', '')[:56]}")
        if not highs and not mids:
            print("  ✅ 窗口内未发现 HIGH/MID 风险公告")

    print("\n" + "=" * 72)
    print(f"  汇总：🔴 {n_high} 条高风险 ｜ 🟡 {n_mid} 条中风险")
    if missing:
        print(f"  ❓ 数据缺失（无法判定，非无风险）：{', '.join(missing)}")
        print("     多为接口故障或代码有误，请重取公告后再判。")
        print("=" * 72)
        return 2
    if blocked:
        print(f"  🚫 阻断买入：{', '.join(blocked)}")
        print("     注：本闸只做禁止/警示，不产生任何买入信号。")
        print("=" * 72)
        return 1
    print("  ✅ 无 HIGH 级风险，未阻断（仍建议人工复核 MID 项）")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
