# -*- coding: utf-8 -*-
"""小7 分析师账本：每份个股裁决都落一条可证伪记录，到期自动结算。

为什么存在
----------
系统里 score_v3 / paper AB / 各 lens 都有账本与回测，唯独「小7 给的个股裁决」
（目标价、止损、买/减/清、仓位）过去从不留档 —— 于是没法回答
「你上次说买它，后来准不准」。本模块补这一环：**发出即可证伪**。

设计原则
--------
- audit-only：只读行情、只写自己的账本，**绝不写回 score_v3 / monday_e_plan / 主链**；
- 单一事实源：analyst_ledger.json；模块本身只是读写与统计工具；
- 结算用本地面板（与威科夫/旗针同一口径），到期才算，未到期一律置空，不猜；
- 样本不足（n<10）显式标注「不足为例」，不拿小样本下结论；
- 历史裁决过去无存档 → 账本自 2026-09-10 起生效，不伪造回补。

用法
----
  python analyst_ledger.py emit --code 300760.SZ --verdict BUY --conviction 4 \
        --call "稳健 core，170.38 以下分批，破 MA20 走" --target 200 --stop 153.3
  python analyst_ledger.py settle            # 到期自动结算（读本地面板）
  python analyst_ledger.py show              # 打分板（同时写 output/analyst_ledger_scoreboard.md）
  python analyst_ledger.py seed-prewave      # 回填 prewave_now_plan.json 的发出单
  python analyst_ledger.py seed-monday       # 回填 monday_e_plan.json 的 open/sell
  python analyst_ledger.py refresh           # seed + settle + 写打分板（日链复盘用）
  python analyst_ledger.py selftest          # 临时账本上跑一遍真实行情的结算自检
"""
from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Optional

from universe import STOCK_NAME_MAP
import logging

ROOT = Path(__file__).resolve().parent
LEDGER_PATH = ROOT / "analyst_ledger.json"
PANEL_PATH = ROOT / "data" / "input_data_with_factors.csv"
GATE_PATH = ROOT / "output" / "market_gate_status.json"
PREWAVE_PLAN = ROOT / "output" / "prewave_now_plan.json"
MONDAY_PLAN = ROOT / "output" / "monday_e_plan.json"
OUT_MD = ROOT / "output" / "analyst_ledger_scoreboard.md"

HORIZONS = (1, 5, 10, 20)
MAX_HORIZON = max(HORIZONS)
MIN_N_VALID = 10  # 低于此样本数不下结论

# 裁决 → 方向。hold/watch 不判胜负，只记收益。
VERDICT_DIR: dict[str, str] = {
    "BUY": "bull",
    "ADD": "bull",
    "REDUCE": "bear",
    "CLEAR": "bear",
    "AVOID": "bear",
    "HOLD": "flat",
    "WATCH": "flat",
}
VALID_BOOKS = {"aggressive", "stable", "watch"}
FMT = "%Y-%m-%d"


def _today(today: Optional[str] = None) -> str:
    return today or date.today().strftime(FMT)


def _dash(asof: str) -> str:
    s = str(asof).replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}"


# ───────────────────────────── 账本读写 ─────────────────────────────
def _path(p: Optional[Path] = None) -> Path:
    return Path(p) if p else LEDGER_PATH


def load_ledger(path: Optional[Path] = None) -> dict[str, Any]:
    p = _path(path)
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "calls" in data:
                return data
        except Exception as exc:
            logging.warning("[SILENT-FAIL] 分析师账本 JSON 解析失败，按空账本继续: %s", exc)
            pass
    return {
        "version": 1,
        "notes": "小7 分析师账本：个股裁决的可证伪记录。audit-only，不写回 score_v3。",
        "calls": [],
    }


def save_ledger(ledger: dict[str, Any], path: Optional[Path] = None) -> None:
    _path(path).write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def live_regime() -> str:
    """emit 时的环境标签。取 market_gate_status 的 gate_mode，缺则 unknown。"""
    try:
        g = json.loads(GATE_PATH.read_text(encoding="utf-8"))
        mode = str(g.get("gate_mode") or "").strip()
        lvl = str(g.get("crisis_level") or "").strip()
        if mode:
            return f"{mode}/{lvl}" if lvl else mode
    except Exception as exc:
        logging.warning("[SILENT-FAIL] live regime 读取失败，返回 unknown: %s", exc)
        pass
    return "unknown"


# ───────────────────────────── emit ─────────────────────────────
def call_id(asof: str, ts_code: str, verdict: str) -> str:
    return f"call_{_dash(asof).replace('-', '')}_{ts_code.replace('.', '_')}_{verdict.lower()}"


def emit_call(
    ts_code: str,
    verdict: str,
    call: str,
    asof: Optional[str] = None,
    exec_date: Optional[str] = None,
    book: str = "watch",
    conviction: int = 3,
    entry_zone: Optional[list[float]] = None,
    target_price: Optional[float] = None,
    stop_loss: Optional[float] = None,
    horizon_days: int = 20,
    ref_close: Optional[float] = None,
    source: str = "manual",
    regime: Optional[str] = None,
    name: Optional[str] = None,
    size_shares: Optional[int] = None,
    size_amount: Optional[float] = None,
    evidence: Optional[dict[str, Any]] = None,
    note: str = "",
    ledger_path: Optional[Path] = None,
) -> str:
    """记一条裁决。同标的同日同裁决 → 去重更新（保留原 emit 时间与结算）。"""
    v = str(verdict).upper()
    if v not in VERDICT_DIR:
        raise ValueError(f"未知 verdict: {verdict}，可选 {list(VERDICT_DIR)}")
    if book not in VALID_BOOKS:
        raise ValueError(f"book 须为 {VALID_BOOKS}")
    if not call.strip():
        raise ValueError("call 不能为空：账本要的是可证伪的原话")
    if not 1 <= int(conviction) <= 5:
        raise ValueError("conviction 须为 1-5")

    asof_d = _dash(asof or _today())
    led = load_ledger(ledger_path)
    cid = call_id(asof_d, ts_code, v)
    rec = {
        "id": cid,
        "asof": asof_d,
        "exec_date": _dash(exec_date) if exec_date else None,
        "book": book,
        "ts_code": ts_code,
        "name": name or STOCK_NAME_MAP.get(ts_code, ts_code),
        "verdict": v,
        "direction": VERDICT_DIR[v],
        "conviction": int(conviction),
        "call": call.strip(),
        "entry_zone": entry_zone,
        "target_price": target_price,
        "stop_loss": stop_loss,
        "horizon_days": int(horizon_days),
        "size_shares": size_shares,
        "size_amount": size_amount,
        "ref_close": ref_close,
        "regime": regime or live_regime(),
        "source": source,
        "evidence": evidence or {},
        "settle": {
            "status": "open",
            "settled_at": None,
            "ref_date": None,
            "ref_close": None,
            "ret_1d": None,
            "ret_5d": None,
            "ret_10d": None,
            "ret_20d": None,
            "ex_5d": None,
            "ex_10d": None,
            "first_touch": None,
            "max_gain": None,
            "max_draw": None,
            "verdict_ok": None,
            "basis": "close_to_close",
        },
        "note": note,
    }
    for i, c in enumerate(led["calls"]):
        if c.get("id") == cid:
            keep = c.get("settle") or {}
            rec["settle"] = keep  # 已结算的结论不因重发被抹掉
            led["calls"][i] = rec
            save_ledger(led, ledger_path)
            return cid
    led["calls"].append(rec)
    save_ledger(led, ledger_path)
    return cid


# ───────────────────────────── settle ─────────────────────────────
def _price_book(panel) -> dict[str, dict[str, Any]]:
    book: dict[str, dict[str, Any]] = {}
    for code, g in panel.groupby("ts_code", sort=False):
        g = g.sort_values("trade_date")
        days = [str(x)[:10] for x in g["trade_date"]]
        book[str(code)] = {
            "days": days,
            "pos": {d: i for i, d in enumerate(days)},
            "close": [float(x) for x in g["close"]],
        }
    return book


def _first_touch(
    closes: list[float], i: int, target: Optional[float], stop: Optional[float], h: int
) -> tuple[Optional[str], Optional[float], Optional[float]]:
    """窗口内先触目标还是先触止损（按收盘，与「收盘跌破」类卖因同口径）。"""
    seg = closes[i + 1 : i + 1 + h]
    if not seg:
        return None, None, None
    gain = max(seg) / closes[i] - 1.0 if closes[i] else None
    draw = min(seg) / closes[i] - 1.0 if closes[i] else None
    touch = "none"
    for j, c in enumerate(seg):
        hit_t = target is not None and c >= target
        hit_s = stop is not None and c <= stop
        if hit_t and hit_s:
            touch = f"both_day{j + 1}"
            break
        if hit_t:
            touch = f"target_day{j + 1}"
            break
        if hit_s:
            touch = f"stop_day{j + 1}"
            break
    return touch, gain, draw


def _judge(direction: str, ex_5d: Optional[float], ret_5d: Optional[float]) -> Optional[bool]:
    """胜负只认超额；超额缺失时退回落绝对。flat 裁决不判。"""
    if direction not in ("bull", "bear"):
        return None
    x = ex_5d if ex_5d is not None else ret_5d
    if x is None:
        return None
    return bool(x > 0) if direction == "bull" else bool(x <= 0)


def settle(ledger_path: Optional[Path] = None, panel_path: Optional[Path] = None,
           today: Optional[str] = None) -> dict[str, Any]:
    """到期自动结算：读本地面板，按 horizon 填收益/超额/首触/胜负。不猜未到期的。"""
    from wyckoff_spring import _fwd_from, attach_forwards, load_panel

    panel = load_panel() if panel_path is None else _load_panel_at(panel_path)
    book = _price_book(panel)
    led = load_ledger(ledger_path)
    calls = led.get("calls", [])
    pending = [c for c in calls if (c.get("settle") or {}).get("status") != "settled"]

    # 5d/10d 超额：复用威科夫同一套等权池基准，避免两套口径
    fakes = [
        {"ts_code": c["ts_code"], "entry_date": (c.get("exec_date") or c.get("asof"))}
        for c in pending
    ]
    try:
        with_ex = attach_forwards(fakes, panel) if fakes else []
    except Exception:
        with_ex = []
    exmap = {
        (r.get("ts_code"), str(r.get("entry_date"))[:10]): (r.get("ex_5d"), r.get("ex_10d"))
        for r in with_ex
    }

    now = _today(today)
    done = 0
    for c in calls:
        st = c["settle"]
        if st.get("status") == "settled":
            continue
        rec = book.get(c["ts_code"])
        ref = c.get("exec_date") or c.get("asof")
        if not rec:
            st["status"] = "no_price"
            st["settled_at"] = now
            continue
        if ref not in rec["pos"]:
            # 执行日还没到 / 该日无行情（停牌）：分开记，别混成一种
            st["status"] = "pending_date" if ref > rec["days"][-1] else "no_price"
            st["settled_at"] = now
            continue
        i = rec["pos"][ref]
        closes = rec["close"]
        rets = {h: _fwd_from(_arr(closes), i, h) for h in HORIZONS}
        st["ref_date"] = ref
        st["ref_close"] = round(closes[i], 4)
        for h in HORIZONS:
            st[f"ret_{h}d"] = _r(rets[h])
        ex5, ex10 = exmap.get((c["ts_code"], ref), (None, None))
        st["ex_5d"] = _r(ex5)
        st["ex_10d"] = _r(ex10)
        touch, gain, draw = _first_touch(
            closes, i, c.get("target_price"), c.get("stop_loss"), MAX_HORIZON
        )
        st["first_touch"] = touch
        st["max_gain"] = _r(gain)
        st["max_draw"] = _r(draw)
        st["verdict_ok"] = _judge(c.get("direction", ""), st["ex_5d"], st["ret_5d"])
        full = i + MAX_HORIZON < len(closes)
        st["status"] = "settled" if full else ("partial" if any(
            v is not None for v in rets.values()
        ) else "open")
        st["settled_at"] = now
        if st["status"] == "settled":
            done += 1
    save_ledger(led, ledger_path)
    return {"calls": len(calls), "settled_now": done}


def _arr(xs):
    import numpy as np

    return np.asarray(xs, dtype=float)


def _r(x: Optional[float], nd: int = 4) -> Optional[float]:
    if x is None:
        return None
    try:
        f = float(x)
    except Exception:  # AUDIT-OK: _r 浮点格式化助手：不可解析返回 None，展示为 -
        return None
    return f if f == f else None


def _load_panel_at(path: Path):
    import pandas as pd

    df = pd.read_csv(path)
    df["ts_code"] = df["ts_code"].astype(str)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df.sort_values(["ts_code", "trade_date"])


# ───────────────────────────── 打分板 ─────────────────────────────
def _agg(rows: list[dict[str, Any]]) -> dict[str, Any]:
    import numpy as np

    def col(k: str) -> list[float]:
        return [
            float(c["settle"][k])
            for c in rows
            if isinstance(c.get("settle"), dict)
            and c["settle"].get(k) is not None
        ]

    ret5, ex5 = col("ret_5d"), col("ex_5d")
    judged = [c for c in rows if (c.get("settle") or {}).get("verdict_ok") is not None]
    wins = [c for c in judged if (c["settle"] or {}).get("verdict_ok")]
    return {
        "n": len(rows),
        "n_5d": len(ret5),
        "ret_5d": round(float(np.mean(ret5)), 4) if ret5 else None,
        "n_ex5": len(ex5),
        "ex_5d": round(float(np.mean(ex5)), 4) if ex5 else None,
        "n_judged": len(judged),
        "hit_rate": round(len(wins) / len(judged), 4) if judged else None,
    }


def build_scoreboard(ledger_path: Optional[Path] = None) -> dict[str, Any]:
    led = load_ledger(ledger_path)
    calls = led.get("calls", [])
    settled = [
        c
        for c in calls
        if (c.get("settle") or {}).get("ret_5d") is not None
        or (c.get("settle") or {}).get("ex_5d") is not None
    ]

    def group(key: str) -> dict[str, Any]:
        buckets: dict[str, list[dict[str, Any]]] = {}
        for c in settled:
            buckets.setdefault(str(c.get(key) or "?"), []).append(c)
        return {k: _agg(v) for k, v in sorted(buckets.items())}

    return {
        "asof": _today(),
        "total_calls": len(calls),
        "settled_calls": len(settled),
        "open_calls": len(calls) - len(settled),
        "overall": _agg(settled),
        "by_verdict": group("verdict"),
        "by_book": group("book"),
        "by_source": group("source"),
        "by_regime": group("regime"),
        "open_list": [
            {
                "id": c["id"],
                "name": c.get("name"),
                "verdict": c.get("verdict"),
                "book": c.get("book"),
                "asof": c.get("asof"),
                "exec_date": c.get("exec_date"),
                "status": (c.get("settle") or {}).get("status"),
                "call": c.get("call"),
            }
            for c in calls
            if c not in settled
        ],
        "writes_score_v3": False,
    }


def _pct(x: Optional[float]) -> str:
    return "—" if x is None else f"{x * 100:+.2f}%"


def _rate(x: Optional[float], n: int) -> str:
    if x is None:
        return "—"
    txt = f"{x * 100:.1f}%"
    return txt if n >= MIN_N_VALID else f"{txt}（不足为例）"


def format_scoreboard_md(sb: dict[str, Any]) -> str:
    o = sb["overall"]
    lines = [
        f"# 小7 分析师账本 · 打分板（{sb['asof']}）",
        "",
        "> audit-only：只读行情、只写本账本。**不写 score_v3，不进 monday_e_plan / B。**",
        "> 历史裁决过去无存档 → 账本自 2026-09-10 起生效，不伪造回补。",
        "",
        "## 总览",
        "",
        "| 指标 | 值 |",
        "|---|---:|",
        f"| 已发出裁决 | {sb['total_calls']} |",
        f"| 已可结算(5d) | {sb['settled_calls']} |",
        f"| 未结算/pending | {sb['open_calls']} |",
        f"| 平均 5d 收益 | {_pct(o['ret_5d'])} (n={o['n_5d']}) |",
        f"| 平均 5d 超额 | {_pct(o['ex_5d'])} (n={o['n_ex5']}) |",
        f"| 判断胜率（超额>0 记对；减/清/避 反向） | {_rate(o['hit_rate'], o['n_judged'])} (n={o['n_judged']}) |",
        "",
        "**裁决口径**：bull 看多(BUY/ADD)，bear 看空(REDUCE/CLEAR/AVOID)，flat 不判(HOLD/WATCH)。",
        "胜负只认**池均等权超额**（与威科夫/旗针同一口径）；超额缺失时退回落绝对收益。",
        f"样本 n<{MIN_N_VALID} 一律标「不足为例」。",
        "",
    ]
    for title, key in (
        ("按裁决", "by_verdict"),
        ("按账户", "by_book"),
        ("按来源", "by_source"),
        ("按环境", "by_regime"),
    ):
        lines += [
            f"## {title}",
            "",
            "| 分组 | n | 已结算5d | 5d | 超额5d | 胜率 | 判胜负 n |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for k, a in (sb.get(key) or {}).items():
            lines.append(
                f"| {k} | {a['n']} | {a['n_5d']} | {_pct(a['ret_5d'])} | "
                f"{_pct(a['ex_5d'])} | {_rate(a['hit_rate'], a['n_judged'])} | {a['n_judged']} |"
            )
        if not sb.get(key):
            lines.append("| （空） | 0 | 0 | — | — | — | 0 |")
        lines.append("")
    lines += [
        "## 未结算",
        "",
        "| id | 名称 | 裁决 | 账户 | emit | 执行 | 状态 | 原话 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in sb.get("open_list") or []:
        lines.append(
            f"| {c['id']} | {c['name']} | {c['verdict']} | {c['book']} | {c['asof']} | "
            f"{c.get('exec_date') or '—'} | {c.get('status')} | {str(c.get('call'))[:40]} |"
        )
    if not sb.get("open_list"):
        lines.append("| （无） | | | | | | | |")
    lines += ["", f"生成 {sb['asof']}", ""]
    return "\n".join(lines)


def write_scoreboard(ledger_path: Optional[Path] = None, out_path: Optional[Path] = None) -> Path:
    sb = build_scoreboard(ledger_path)
    out = Path(out_path) if out_path else OUT_MD
    out.write_text(format_scoreboard_md(sb), encoding="utf-8")
    return out


# ───────────────────────────── 回填 ─────────────────────────────
def seed_prewave(ledger_path: Optional[Path] = None, plan_path: Optional[Path] = None) -> int:
    """回填 prewave_now_plan.json 的发出单（真实存在、带来源标签，不伪造）。"""
    p = Path(plan_path) if plan_path else PREWAVE_PLAN
    if not p.exists():
        return 0
    plan = json.loads(p.read_text(encoding="utf-8"))
    asof, exec_date = plan.get("asof"), plan.get("exec_date")
    n = 0
    for row in plan.get("open") or []:
        now_role = str(row.get("now_role") or row.get("role") or "")
        emit_call(
            ts_code=row["ts_code"],
            verdict="BUY",
            call=f"浪前第三门（{now_role}）{row.get('lg_consec', '?')}连入，"
            f"{plan.get('window', '14:30')} 一手",
            asof=asof,
            exec_date=exec_date,
            book="aggressive" if row.get("book") == "aggressive" else "stable",
            conviction=4 if row.get("hard") else 3,
            horizon_days=20,
            source=f"prewave_now_plan:{plan.get('source', '')}",
            evidence={
                "score_v3": row.get("score_v3"),
                "lg_consec": row.get("lg_consec"),
                "lot_notional": row.get("lot_notional"),
                "role": row.get("role"),
            },
            note=plan.get("note", "")[:200],
            ledger_path=ledger_path,
        )
        n += 1
    return n


def seed_monday_e_plan(ledger_path: Optional[Path] = None, plan_path: Optional[Path] = None) -> int:
    """回填 monday_e_plan.json 的 planned.open / planned.sell（不发 keep，避免日更刷 HOLD）。"""
    p = Path(plan_path) if plan_path else MONDAY_PLAN
    if not p.exists():
        return 0
    plan = json.loads(p.read_text(encoding="utf-8"))
    asof, exec_date = plan.get("asof"), plan.get("exec_date")
    window = plan.get("window", "14:30-14:50")
    n = 0
    planned = plan.get("planned") or {}
    for book, block in planned.items():
        if book not in VALID_BOOKS:
            continue
        for row in block.get("open") or []:
            role = str(row.get("role") or "")
            src = str(row.get("source") or "emit")
            emit_call(
                ts_code=row["ts_code"],
                verdict="BUY",
                call=f"周一E开（{role or 'open'} / {src}）{window} {row.get('shares', '?')}股",
                asof=asof,
                exec_date=exec_date,
                book=book,
                conviction=4 if src == "hard" else 3,
                horizon_days=20,
                size_shares=row.get("shares"),
                name=row.get("name"),
                source=f"monday_e_plan:{src}",
                evidence={"role": role, "source": src, "shares": row.get("shares")},
                ledger_path=ledger_path,
            )
            n += 1
        for row in block.get("sell") or []:
            reason = str(row.get("reason") or "sell")
            emit_call(
                ts_code=row["ts_code"],
                verdict="CLEAR",
                call=f"周一E出 {row.get('shares', '?')}股：{reason}",
                asof=asof,
                exec_date=exec_date,
                book=book,
                conviction=4,
                horizon_days=20,
                size_shares=row.get("shares"),
                name=row.get("name"),
                source=f"monday_e_plan:{reason}",
                evidence={"reason": reason, "shares": row.get("shares")},
                ledger_path=ledger_path,
            )
            n += 1
    return n


def refresh_loop(
    ledger_path: Optional[Path] = None,
    panel_path: Optional[Path] = None,
    today: Optional[str] = None,
    out_path: Optional[Path] = None,
    *,
    seed_plans: bool = True,
) -> dict[str, Any]:
    """日链闭环：计划回填 emit → settle → 写打分板。"""
    seeded = {"prewave": 0, "monday": 0}
    if seed_plans:
        seeded["prewave"] = seed_prewave(ledger_path=ledger_path)
        seeded["monday"] = seed_monday_e_plan(ledger_path=ledger_path)
    stats = settle(ledger_path=ledger_path, panel_path=panel_path, today=today)
    write_scoreboard(ledger_path=ledger_path, out_path=out_path)
    stats["seeded"] = seeded
    return stats


def format_recap_section(
    as_of: Optional[str] = None,
    ledger_path: Optional[Path] = None,
) -> str:
    """复盘置顶段：先看打分板摘要，不写 score_v3。"""
    sb = build_scoreboard(ledger_path)
    o = sb["overall"]
    lines = [
        "## 分析师账本（复盘先看）",
        "",
        "> audit-only。发出必 emit；日链 settle 后写打分板。**不写 score_v3。**",
        "",
        f"- 发出 {sb['total_calls']} · 已结算5d {sb['settled_calls']} · pending {sb['open_calls']}",
        f"- 5d超额 {_pct(o['ex_5d'])} · 胜率 {_rate(o['hit_rate'], o['n_judged'])}",
        "",
    ]
    opens = sb.get("open_list") or []
    if opens:
        lines.append("未结（最近）：")
        for c in opens[:8]:
            lines.append(f"- {c.get('name')} {c.get('verdict')} {c.get('asof')}")
        if len(opens) > 8:
            lines.append(f"- …另 {len(opens) - 8} 条见 `output/analyst_ledger_scoreboard.md`")
        lines.append("")
    lines += ["完整打分板：`output/analyst_ledger_scoreboard.md`", ""]
    return "\n".join(lines)


# ───────────────────────────── 自检 ─────────────────────────────
def selftest() -> dict[str, Any]:
    """在临时账本 + 真实面板上跑一遍 emit→settle，验证结算链路真的能算。"""
    tmp = Path(tempfile.mkdtemp(prefix="analyst_ledger_"))
    try:
        lp = tmp / "analyst_ledger.json"
        # 2026-08-21 买入 300760.SZ，20 个交易日后应已结算
        emit_call(
            ts_code="300760.SZ",
            verdict="BUY",
            call="自检样本：主升浪前形态",
            asof="2026-08-20",
            exec_date="2026-08-21",
            book="stable",
            conviction=3,
            target_price=999.0,
            stop_loss=1.0,
            source="selftest",
            ledger_path=lp,
        )
        settle(ledger_path=lp)
        led = load_ledger(lp)
        c = led["calls"][0]
        st = c["settle"]
        sb = build_scoreboard(lp)
        return {
            "status": st.get("status"),
            "ref_date": st.get("ref_date"),
            "ref_close": st.get("ref_close"),
            "ret_5d": st.get("ret_5d"),
            "ret_20d": st.get("ret_20d"),
            "ex_5d": st.get("ex_5d"),
            "first_touch": st.get("first_touch"),
            "verdict_ok": st.get("verdict_ok"),
            "scoreboard_overall": sb["overall"],
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ───────────────────────────── CLI ─────────────────────────────
def main() -> None:
    ap = argparse.ArgumentParser(description="小7 分析师账本（audit-only）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("emit", help="记一条裁决")
    e.add_argument("--code", required=True)
    e.add_argument("--verdict", required=True, choices=sorted(VERDICT_DIR))
    e.add_argument("--call", required=True)
    e.add_argument("--asof")
    e.add_argument("--exec-date")
    e.add_argument("--book", default="watch", choices=sorted(VALID_BOOKS))
    e.add_argument("--conviction", type=int, default=3)
    e.add_argument("--target", type=float)
    e.add_argument("--stop", type=float)
    e.add_argument("--zone", help="买区 lo,hi")
    e.add_argument("--horizon", type=int, default=20)
    e.add_argument("--source", default="manual")
    e.add_argument("--note", default="")

    sub.add_parser("settle", help="到期自动结算")
    sub.add_parser("show", help="打分板")
    sub.add_parser("seed-prewave", help="回填 prewave_now_plan.json")
    sub.add_parser("seed-monday", help="回填 monday_e_plan.json 的 open/sell")
    sub.add_parser("refresh", help="seed + settle + 写打分板")
    sub.add_parser("selftest", help="临时账本结算自检")

    a = ap.parse_args()
    if a.cmd == "emit":
        zone = None
        if a.zone:
            lo, hi = a.zone.split(",")
            zone = [float(lo), float(hi)]
        cid = emit_call(
            ts_code=a.code, verdict=a.verdict, call=a.call, asof=a.asof,
            exec_date=a.exec_date, book=a.book, conviction=a.conviction,
            entry_zone=zone, target_price=a.target, stop_loss=a.stop,
            horizon_days=a.horizon, source=a.source, note=a.note,
        )
        print("emit", cid)
    elif a.cmd == "settle":
        print(json.dumps(settle(), ensure_ascii=False))
    elif a.cmd == "show":
        p = write_scoreboard()
        print(format_scoreboard_md(build_scoreboard()))
        print("wrote", p)
    elif a.cmd == "seed-prewave":
        print("seeded", seed_prewave(), "calls")
    elif a.cmd == "seed-monday":
        print("seeded", seed_monday_e_plan(), "calls")
    elif a.cmd == "refresh":
        print(json.dumps(refresh_loop(), ensure_ascii=False))
        print("wrote", OUT_MD)
    elif a.cmd == "selftest":
        print(json.dumps(selftest(), ensure_ascii=False))


if __name__ == "__main__":
    main()
