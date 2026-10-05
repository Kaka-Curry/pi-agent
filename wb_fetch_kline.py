#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
wb_fetch_kline.py —— 为 wb_trend_watch.py 取数的兜底通道（只读，不碰持仓/主链）

背景：哨兵原设计依赖 westock MCP 的 data_kline 结果文件（tool-results/*.txt）。
自动化无人值守运行时 MCP 通道不一定挂载，此时脚本找不到 K 线会直接 exit 2 ——
静默失败比误报危险。本脚本用 westock CLI 取数并转成哨兵期望的 JSON，
保证「拿不到数据」不会退化成「一切正常」。

用法：
  ./.venv/bin/python wb_fetch_kline.py                     # 取 POS 里 7 只票，写 data/_kline_tmp/kline_<今天>.json
  ./.venv/bin/python wb_fetch_kline.py --out <路径> --limit 90
  ./.venv/bin/python wb_fetch_kline.py --codes sh688167,sh601869

前置：westock CLI（~/.local/bin/westock）。缺失时先跑：
  bash ~/.workbuddy/plugins/cache/cb_teams_marketplace/finance-data/1.5.0/skills/westock-data/scripts/setup.sh -y

产出 JSON 结构（与 MCP 结果等价）：
  {"data": [{"symbol": code, "data": {"nodes": [{date,open,last,high,low,volume}, ...]}}]}
  每个 symbol 的 nodes 为新→旧倒序。
"""
import argparse
import collections
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
TMP_DIR = os.path.join(BASE, "data", "_kline_tmp")

# ★ 2026-09-15 修：原为硬编码的 2026-09-07 七只票（炬光/长飞/优迅/生益电子/协创/迈瑞/帝尔），
#   其中 5 只已不在持仓、炬光科技已清仓 ⇒ 脚本会**静默拉错标的的 K 线**（输出格式完全正常）。
#   现改为从权威源 data/holdings.json 派生；缺源 / 空表 / 重复代码一律显式失败，不退化成空表。
def _derive_codes():
    _hp = os.path.join(BASE, "data", "holdings.json")
    if not os.path.exists(_hp):
        sys.exit(f"❌ 权威持仓源不存在：{_hp}（拒绝退化成空表静默跑完）")
    with open(_hp, encoding="utf-8") as f:
        _rows = json.load(f)
    if not isinstance(_rows, list) or not _rows:
        sys.exit(f"❌ {_hp} 为空或非 list —— 拒绝静默跑空")
    _codes = [("sh" if r["ts_code"].endswith(".SH") else "sz") + r["ts_code"][:6] for r in _rows]
    if len(set(_codes)) != len(_codes):
        _dup = sorted({c for c in _codes if _codes.count(c) > 1})
        sys.exit(f"❌ data/holdings.json 存在重复代码：{_dup}")
    return _codes


DEFAULT_CODES = _derive_codes()

WESTOCK_BIN = os.path.expanduser("~/.local/bin/westock")
SETUP_SH = os.path.expanduser(
    "~/.workbuddy/plugins/cache/cb_teams_marketplace/finance-data/1.5.0"
    "/skills/westock-data/scripts/setup.sh"
)


def find_westock():
    """优先 PATH，其次默认安装位"""
    p = shutil.which("westock")
    if p:
        return p
    if os.path.exists(WESTOCK_BIN) and os.access(WESTOCK_BIN, os.X_OK):
        return WESTOCK_BIN
    return None


def parse_batch_md(text):
    """解析 westock kline 批量输出的 markdown 表格 -> {code: [node,...]}"""
    rows = collections.defaultdict(list)
    hdr = None
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells[0] == "code":
            hdr = cells
            continue
        if set(cells[0]) <= set("-: ") or hdr is None:
            continue
        if len(cells) != len(hdr):
            continue
        d = dict(zip(hdr, cells))
        code = d.get("code")
        if not code:
            continue
        try:
            rows[code].append(dict(
                date=d["date"],
                open=float(d["open"]),
                last=float(d["last"]),
                high=float(d["high"]),
                low=float(d["low"]),
                volume=float(d["volume"]),
            ))
        except (ValueError, KeyError):
            continue
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", default=",".join(DEFAULT_CODES))
    ap.add_argument("--limit", type=int, default=90)
    ap.add_argument("--fq", default="qfq")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    binp = find_westock()
    if binp is None:
        print("❌ 未找到 westock CLI。先安装：")
        print(f"   bash {SETUP_SH} -y")
        sys.exit(2)

    codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    cmd = [binp, "kline", ",".join(codes), "--period", "day",
           "--limit", str(args.limit), "--fq", args.fq]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"❌ westock kline 调用失败（exit {r.returncode}）")
        print(r.stderr.strip()[:500])
        sys.exit(2)

    rows = parse_batch_md(r.stdout)
    if not rows:
        print("❌ K 线返回为空，无法构造输入。原始输出前 300 字：")
        print(r.stdout[:300])
        sys.exit(2)

    missing = [c for c in codes if c not in rows]
    if missing:
        print(f"❌ 以下代码无数据：{missing}")
        sys.exit(2)

    # 统一为「新→旧」倒序
    for c in rows:
        rows[c].sort(key=lambda n: n["date"], reverse=True)

    out = args.out
    if out is None:
        os.makedirs(TMP_DIR, exist_ok=True)
        stamp = rows[codes[0]][0]["date"].replace("-", "")
        out = os.path.join(TMP_DIR, f"kline_{stamp}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump({"data": [{"symbol": c, "data": {"nodes": rows[c]}} for c in codes]},
              open(out, "w", encoding="utf-8"), ensure_ascii=False)

    latest = {c: rows[c][0]["date"] for c in codes}
    dates = set(latest.values())
    print(f"✅ 取到 {len(codes)} 只，最新交易日 {sorted(dates)[-1]}，写入 {out}")
    for c in codes:
        n = rows[c][0]
        print(f"   {c}: {len(rows[c])} 条, {n['date']} 收 {n['last']}")
    if len(dates) > 1:
        print(f"  ⚠️ 最新日期不一致：{latest} —— 个别票可能停牌或数据缺口")
    # 供调用方直接 --kl 使用
    print(out)


if __name__ == "__main__":
    main()
