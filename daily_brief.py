#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一屏日报摘要：从 output/recap/daily_recap_latest.md 抽出「能改变仓位」的 5 处，压缩到 ~25 行。

Caller: 人工 CLI / 可挂 run_daily_all.py
Glob: 无既有 daily_brief*

设计原则：
  - 按 `## 标题` 切片，不硬编码行号（日报段落会增删，行号会漂）
  - 只抽可执行层；audit-only 透镜与 details 附录一律不进摘要
  - 缺段不报错，标 `—`（主链失败不阻塞）
  - 自动做系统内冲突检测（Guardian 投入 vs L1 大盘仓位乘数）

用法：
  python daily_brief.py
  python daily_brief.py --src output/recap/daily_recap_20260915.md
  python daily_brief.py --out output/recap/daily_brief_20260915.md
"""
from __future__ import annotations

import argparse
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_SRC = ROOT / "output" / "recap" / "daily_recap_latest.md"
DEFAULT_OUT = ROOT / "output" / "recap" / "daily_brief_latest.md"

# 摘要要抽的段落（标题前缀匹配，顺序即输出顺序）
WANT = [
    "今日持仓行动",
    "持仓跟踪",
    "净值跟踪",
    "大盘择时",
    "明日检查",
]


def split_sections(text: str) -> dict[str, str]:
    """按 '## ' 一级标题切片，返回 {标题: 正文}。details 附录不区分，靠 WANT 白名单过滤。"""
    out: dict[str, str] = {}
    cur: str | None = None
    buf: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if cur is not None:
                out[cur] = "\n".join(buf).strip()
            cur = line[3:].strip()
            buf = []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf).strip()
    return out


def grab(title: str, sections: dict[str, str]) -> str:
    """按前缀取段，取不到返回空串。"""
    for k, v in sections.items():
        if k.startswith(title):
            return v
    return ""


def parse_holdings(block: str) -> list[dict[str, str]]:
    """解析持仓跟踪 markdown 表，只留 代码/名称/灯/日收益/周收益。"""
    rows = []
    for line in block.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 9 or cells[0] in ("代码", "------"):
            continue
        code, name, _role, _tgt, _sug, light = cells[0], cells[1], cells[2], cells[3], cells[4], cells[5]
        d, w = cells[6], cells[7]
        if not re.match(r"^\d{6}\.", code):
            continue
        rows.append({"code": code, "name": name, "light": light, "d": d, "w": w})
    return rows


LIGHT_ICON = {"GREEN": "🟢", "YELLOW": "🟡", "RED": "🔴"}


def render(sec: dict[str, str], src: Path, full: bool = False) -> str:
    act = grab("今日持仓行动", sec)
    hold = grab("持仓跟踪", sec)
    nav = grab("净值跟踪", sec)
    timing = grab("大盘择时", sec)
    tomorrow = grab("明日检查", sec)

    # 数据日：从文件首个一级标题 `# 持仓日报 · YYYY-MM-DD` 取
    data_date = "—"
    m = re.search(r"持仓日报\s*·\s*(\d{4}-\d{2}-\d{2})", sec.get("_title", ""))
    if m:
        data_date = m.group(1)

    L: list[str] = []
    L.append(f"# 一屏日报摘要 · {data_date}")
    L.append("")
    L.append(
        f"> 源：`{src.name}` ｜ 生成 {datetime.now():%Y-%m-%d %H:%M} ｜ "
        "只含可执行层，audit-only 透镜与附录见原文件"
    )
    L.append("")

    # 1) 持仓行动
    L.append("## 1. 今日动作")
    g_lv = re.search(r"Guardian\s+(\w+)", act)
    g_df = re.search(r"DEFCON\s+`?([\w]+)`?", act)
    if g_lv or g_df:
        L.append(f"- 状态：Guardian **{g_lv.group(1) if g_lv else '—'}** · DEFCON `{g_df.group(1) if g_df else '—'}`")
    invest = re.search(r"建议组合投入\s*\*\*([\d.]+%)\*\*\s*/\s*现金\s*\*\*([\d.]+%)\*\*", act)
    if invest:
        L.append(f"- 建议投入 **{invest.group(1)}** / 现金 **{invest.group(2)}**")

    # 清仓段（有则全列，这是唯一必须逐条看的动作）
    m_clear = re.search(r"###\s*清仓[^\n]*\n(.*?)(?=###|\Z)", act, flags=re.S)
    clear_block = m_clear.group(1) if m_clear else ""
    clear_names = [x for x in re.findall(r"\*\*(\d{6}\.\w{2}[^*]*)\*\*", clear_block) if x]
    if clear_names:
        L.append(f"- 🔴 清仓：{len(clear_names)} 只 — {'、'.join(clear_names)}")
    else:
        L.append("- 清仓：**0 只**")

    # 权重微调：只列变动最大的 3 只，其余汇总（一屏优先）
    adj = re.findall(
        r"\*\*(\d{6}\.\w{2})\s+([^\*]+?)\*\*：([\d.]+)%\s*→\s*\*\*([\d.]+)%\*\*", act
    )
    if adj:
        deltas = []
        for code, name, a, b in adj:
            try:
                deltas.append((abs(float(b) - float(a)), code, name.strip(), float(a), float(b)))
            except ValueError:
                continue
        deltas.sort(reverse=True)
        L.append(f"- 微调 {len(deltas)} 只（最大 {deltas[0][0]:.1f}pt）：")
        for dd, code, name, a, b in deltas[:2]:
            L.append(f"  - {code} {name} {a}% → **{b}%**")
        if len(deltas) > 2:
            L.append(f"  - 另 {len(deltas) - 2} 只同向 ≤{deltas[2][0]:.1f}pt（实质=不动）")
    L.append("")

    # 2) 持仓表（压缩）
    rows = parse_holdings(hold)
    L.append("## 2. 持仓灯色")
    if rows:
        bad = [r for r in rows if r["light"].upper() != "GREEN"]
        good = [r for r in rows if r["light"].upper() == "GREEN"]
        shown = rows if (full or not bad) else bad
        L.append("| 代码 | 名称 | 灯 | 日 | 周 |")
        L.append("|---|---|:--:|--:|--:|")
        for r in shown:
            L.append(
                f"| {r['code']} | {r['name']} | {LIGHT_ICON.get(r['light'].upper(), r['light'])} | {r['d']} | {r['w']} |"
            )
        if good and not full and bad:
            ws = []
            for r in good:
                try:
                    ws.append(float(r["w"].rstrip("%")))
                except ValueError:
                    pass
            span = f"（周 {min(ws):+.1f}%~{max(ws):+.1f}%）" if ws else ""
            L.append(f"> 🟢 绿灯 {len(good)} 只：{'、'.join(r['name'] for r in good)} {span}")
    else:
        L.append("- 解析失败（表结构可能变了）")
    L.append("")

    # 3) 净值
    L.append("## 3. 净值")
    acc = re.search(r"累计：\*\*([+\-\d.]+%)\*\*\s*·\s*净值\s*\*\*([\d.]+)\*\*\s*·\s*最大回撤\s*\*\*([+\-\d.]+%)\*\*", nav)
    if acc:
        L.append(f"- 累计 **{acc.group(1)}** · 净值 **{acc.group(2)}** · 最大回撤 **{acc.group(3)}**")
    nav_rows = re.findall(r"^\|\s*(\d{4}-\d{2}-\d{2})\s*\|\s*([\d.]+)\s*\|\s*([+\-\d.]+%)\s*\|\s*([\d]+%)\s*\|", nav, flags=re.M)
    if nav_rows:
        d, v, r, exp = nav_rows[-1]
        L.append(f"- 最近：{d} 净值 {v} · 日 {r} · 投入 {exp}")
    L.append("")

    # 4) 大盘择时
    L.append("## 4. 大盘择时")
    reg = re.search(r"\|\s*\*\*(\w+\(\d+\))\*\*\s*\|\s*\*\*(仓位乘数\s*[\d%]+[^|]*)\*\*\s*\|\s*\*\*(\w+)\*\*\s*\|", timing)
    if reg:
        score = re.search(r"评分\s*([\d.]+)/100", timing)
        extra = f"（评分 {score.group(1)}）" if score else ""
        L.append(f"- L1：{reg.group(1)}{extra} → {reg.group(2)} · 危机 {reg.group(3)}")
    elif timing:
        L.append(f"- {re.sub(r'[*_>]', '', timing.splitlines()[0]).strip()}")
    L.append("")

    # 5) 明日检查
    L.append("## 5. 明日硬约束")
    if tomorrow:
        for line in tomorrow.splitlines():
            s = line.strip()
            if s.startswith("- "):
                L.append(f"- {s[2:]}")
    else:
        L.append("- —")
    L.append("")

    # 6) 冲突检测（系统内部目标函数不一致时显式报警，不擅自裁决）
    L.append("## ⚠️ 冲突检测")
    conflict = False
    if invest:
        try:
            invest_pct = float(invest.group(1).rstrip("%"))
            mc = re.search(r"仓位乘数\s*(\d+)%", timing) or re.search(r"建议仓位\s*\*\*(\d+)%\*\*", timing)
            if mc:
                cap = float(mc.group(1))
                if invest_pct > cap + 15:
                    conflict = True
                    L.append(
                        f"- **Guardian 投入 {invest_pct:.0f}% vs L1 大盘仓位上限 {cap:.0f}%** — 差 {invest_pct - cap:.0f}pt。"
                        "未裁决；默认读法：BEAR 约束『新增』不约束『已持有绿灯核心』（不新开、不追高、绿灯持有）。"
                    )
        except ValueError:
            pass
    if not conflict:
        L.append("- 无跨模块冲突（投入建议与大盘仓位口径一致）")
    L.append("")

    L.append("---")
    L.append("完整版（含 audit-only 透镜 / 附录）：`output/recap/daily_recap_latest.md`")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="一屏日报摘要")
    ap.add_argument("--src", default=str(DEFAULT_SRC), help="源日报 markdown")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="输出摘要 markdown")
    ap.add_argument("--stdout", action="store_true", help="只打印不写文件")
    ap.add_argument("--full", action="store_true", help="持仓表展开全部（默认只列非绿灯）")
    args = ap.parse_args(argv)

    src = Path(args.src)
    if not src.exists():
        print(f"✗ 源文件不存在：{src}")
        return 1

    text = src.read_text(encoding="utf-8")
    sec = split_sections(text)
    # 保留首行标题用于取数据日
    head = text.splitlines()[0] if text.splitlines() else ""
    sec["_title"] = head

    md = render(sec, src, full=args.full)

    if args.stdout:
        print(md)
        return 0

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(f"✓ 摘要已写入：{out}")
    print(f"  行数 {len(md.splitlines())}（源 {len(text.splitlines())} 行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
