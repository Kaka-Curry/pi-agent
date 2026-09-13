#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
案例库日更：跟踪 draft 手法案例，确认/失败后升格或归档。

用法：
  python3 track_pattern_cases.py
  python3 track_pattern_cases.py 2026-07-28

Called by: CLI；pipeline_dual_account_v13.run 收尾（best-effort）。
Reads: 案例库/*_track.json, data/input_data_with_factors.csv
Writes: 同 JSON（追加 logs / 改 status）；确认时复制正式 md。
        output/guardian/pattern_cases_status.md
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent
CASE_DIR = ROOT / "案例库"
FACTORS = ROOT / "data" / "input_data_with_factors.csv"
FOCUS_WL = ROOT / "data" / "focus_watchlist.json"
OUT_MD = ROOT / "output" / "guardian" / "pattern_cases_status.md"
OUT_FOCUS = ROOT / "output" / "guardian" / "focus_watch_status.md"


def _load_tracks() -> list[Path]:
    return sorted(CASE_DIR.glob("*_track.json"))


def _asof_row(fac: pd.DataFrame, code: str, asof: pd.Timestamp) -> pd.Series | None:
    g = fac[(fac["ts_code"] == code) & (fac["trade_date"] <= asof)].sort_values("trade_date")
    if g.empty:
        return None
    return g.iloc[-1]


def _score_lite(fac: pd.DataFrame, code: str, asof: pd.Timestamp) -> dict[str, Any]:
    """Best-effort score_v3；失败则只返回价量。"""
    out: dict[str, Any] = {}
    try:
        from scoring import assert_v2_input_factors, get_latest_snapshot, score_cross_section
        from scoring_config import PRIMARY_RANK_COL, V3_SCORE_COL
        from universe import CANDIDATE_TS_CODES

        base = fac[fac["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
        assert_v2_input_factors(base)
        snap = base[base["trade_date"] == asof]
        if snap.empty:
            _, snap = get_latest_snapshot(base[base["trade_date"] <= asof])
        scored = score_cross_section(snap)
        row = scored[scored["ts_code"] == code]
        if not row.empty:
            r = row.iloc[0]
            out["score_v3"] = float(r[V3_SCORE_COL]) if pd.notna(r.get(V3_SCORE_COL)) else None
            out["rank_today_v3"] = float(r[PRIMARY_RANK_COL]) if pd.notna(r.get(PRIMARY_RANK_COL)) else None
    except Exception as e:
        out["score_err"] = str(e)[:120]
    try:
        from rebound_hold_v13 import evaluate_code
        import stability_check

        stab = stability_check.check_stability(str(asof.date()))["stocks"]
        rh = evaluate_code(code, str(asof.date()), stability=(stab.get(code) or {}).get("stability"))
        out["rh_score"] = int(rh.get("score") or 0)
        out["rh_hold"] = bool(rh.get("hold"))
    except Exception:
        pass
    return out


def _flag_for(track: dict, close: float) -> str:
    rules = track.get("rules") or {}
    confirm = float(rules["confirm"]["price"])
    fail = float(rules["fail"]["price"])
    warn = float(rules["warn"]["price"])
    strengthen = rules.get("strengthen")
    strengthen_px = float(strengthen["price"]) if strengthen else None
    if close > confirm:
        # 德石=二波确认；多氟多=趋势修复强确认（仍不自动升格主线）
        return "confirm_wave2" if track.get("case_type") != "risk_and_rebound_review" else "confirm_trend_repair"
    if strengthen_px is not None and close > strengthen_px:
        return "strengthen_repair"
    if close < fail:
        return "fail_structure"
    if close < warn:
        return "warn_weak"
    if track.get("case_type") == "risk_and_rebound_review":
        return "rebound_watching"
    return "watching"


def _promote_doc(track: dict, asof: str) -> Path | None:
    """draft md → 正式案例 md（保留草稿备份）。"""
    doc = track.get("doc")
    if not doc:
        return None
    src = ROOT / doc
    if not src.exists():
        return None
    dst = CASE_DIR / f"{track['symbol_name']}_{track['name']}_正式_{asof.replace('-', '')}.md"
    text = src.read_text(encoding="utf-8")
    text = text.replace("📝 草稿（跟踪中，第二波拉升未确认）", "✅ 正式案例（二波已确认）")
    text = text.replace(
        "归档条件**: 确认第二波拉升后转为正式案例",
        f"归档日期**: {asof}（收盘确认）",
    )
    text = text.replace(
        "第二波拉升是否触发 | ⏳ 待确认",
        f"第二波拉升是否触发 | ✅ 已确认（{asof}）",
    )
    text = text.replace("触发日期 | —", f"触发日期 | {asof}")
    shutil.copy2(src, CASE_DIR / f"_backup_{src.name}")
    dst.write_text(text, encoding="utf-8")
    track["doc_formal"] = str(dst.relative_to(ROOT))
    track["promote_to_engine"] = True
    return dst


def update_track(path: Path, fac: pd.DataFrame, asof: pd.Timestamp) -> dict[str, Any]:
    track = json.loads(path.read_text(encoding="utf-8"))
    if track.get("status") not in ("draft", "watching", "review_active"):
        return {"case_id": track.get("case_id"), "status": track.get("status"), "skipped": True}

    code = track["ts_code"]
    row = _asof_row(fac, code, asof)
    if row is None:
        return {"case_id": track["case_id"], "error": "no_bars"}

    close = float(row["close"])
    ret1 = float(row["ret_1d"]) if pd.notna(row.get("ret_1d")) else None
    phases = track.get("phases") or {}
    # 兼容德石(launch/shakeout) 与 多氟多(climax_distribute/panic_bottom)
    swing = None
    for path_keys in (
        ("launch", "swing_high"),
        ("climax_distribute", "swing_high"),
    ):
        node = phases.get(path_keys[0]) or {}
        if path_keys[1] in node:
            swing = float(node[path_keys[1]])
            break
    sh_low = None
    for path_keys in (
        ("shakeout", "low"),
        ("panic_bottom", "low"),
    ):
        node = phases.get(path_keys[0]) or {}
        if path_keys[1] in node:
            sh_low = float(node[path_keys[1]])
            break
    if swing is None:
        swing = float(track["rules"]["confirm"]["price"])
    if sh_low is None:
        sh_low = float(track["rules"]["fail"]["price"])
    flag = _flag_for(track, close)
    lite = _score_lite(fac, code, pd.Timestamp(row["trade_date"]))

    entry = {
        "asof": str(pd.Timestamp(row["trade_date"]).date()),
        "close": round(close, 4),
        "ret_1d": None if ret1 is None else round(ret1, 4),
        "score_v3": lite.get("score_v3"),
        "rank_today_v3": lite.get("rank_today_v3"),
        "rh_score": lite.get("rh_score"),
        "vs_swing_high_pct": round((close / swing - 1) * 100, 2),
        "vs_shakeout_low_pct": round((close / sh_low - 1) * 100, 2),
        "flag": flag,
        "note": "",
    }

    prev_logs = track.get("logs") or []
    same_day = prev_logs and prev_logs[-1].get("asof") == entry["asof"]
    if flag in ("confirm_wave2", "confirm_trend_repair"):
        entry["note"] = f"收盘 {close} > 确认闸 {track['rules']['confirm']['price']}"
        if track.get("case_type") == "risk_and_rebound_review":
            entry["note"] += " → 反抽升格趋势修复观察（仍不 promote 主线引擎）"
            track["status"] = "review_confirmed"
            if "rebound" in track.get("phases", {}):
                track["phases"]["rebound"]["status"] = "trend_repair"
                track["phases"]["rebound"]["triggered_on"] = entry["asof"]
            track["promote_to_engine"] = False
        else:
            entry["note"] += " → 升格 confirmed"
            track["status"] = "confirmed"
            if "wave2" in track.get("phases", {}):
                track["phases"]["wave2"]["status"] = "confirmed"
                track["phases"]["wave2"]["triggered_on"] = entry["asof"]
            if "shakeout" in track.get("phases", {}):
                after = fac[
                    (fac["ts_code"] == code)
                    & (fac["trade_date"] >= pd.Timestamp(track["phases"]["shakeout"]["date"]))
                ]
                if not after.empty and sh_low:
                    peak = float(after["high"].max())
                    track["phases"]["wave2"]["peak_after"] = peak
                    track["phases"]["wave2"]["peak_ret_from_shakeout_low"] = round(
                        (peak / sh_low - 1) * 100, 2
                    )
            formal = _promote_doc(track, entry["asof"])
            if formal:
                entry["note"] += f"；正式文档 {formal.name}"
    elif flag == "strengthen_repair":
        entry["note"] = (
            f"收盘 {close} > 强化闸 {track['rules']['strengthen']['price']} → 趋势修复观察"
        )
    elif flag == "fail_structure":
        entry["note"] = f"收盘 {close} < 失败闸 {track['rules']['fail']['price']} → failed"
        track["status"] = "failed"
        for ph in ("wave2", "rebound"):
            if ph in track.get("phases", {}):
                track["phases"][ph]["status"] = "failed"
    elif flag == "warn_weak":
        entry["note"] = f"跌破预警线 {track['rules']['warn']['price']}，结构未毁，继续观察"
    else:
        conf = float(track["rules"]["confirm"]["price"])
        entry["note"] = f"观察中；距确认闸 {(close/conf-1)*100:.2f}%"

    if same_day:
        track["logs"][-1] = entry
    else:
        track["logs"].append(entry)

    track["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    path.write_text(json.dumps(track, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    doc = track.get("doc")
    if doc and (ROOT / doc).exists() and track["status"] == "draft":
        md = (ROOT / doc).read_text(encoding="utf-8")
        stamp = (
            f"> **状态**: 📝 草稿（跟踪中）｜最近：{entry['asof']} 收 {close:.2f}"
            f"｜{flag}｜距前高 {entry['vs_swing_high_pct']}%\n"
        )
        md2, n = re.subn(r"> \*\*状态\*\*:.*\n", stamp, md, count=1)
        if n:
            (ROOT / doc).write_text(md2, encoding="utf-8")

    return {
        "case_id": track["case_id"],
        "status": track["status"],
        "flag": flag,
        "close": close,
        "asof": entry["asof"],
        "promote_to_engine": track.get("promote_to_engine", False),
    }


def run_daily(asof: str | None = None) -> list[dict[str, Any]]:
    CASE_DIR.mkdir(parents=True, exist_ok=True)
    if not FACTORS.exists():
        return [{"error": "missing_factors"}]
    fac = pd.read_csv(FACTORS, parse_dates=["trade_date"], dtype={"ts_code": str})
    day = pd.Timestamp(asof) if asof else fac["trade_date"].max()

    results = [update_track(p, fac, day) for p in _load_tracks()]

    lines = [
        f"# 手法案例跟踪  asof={day.date()}",
        "",
        "| case | status | flag | close | note |",
        "|------|--------|------|------:|------|",
    ]
    for r in results:
        if r.get("skipped"):
            lines.append(f"| {r.get('case_id')} | {r.get('status')} | — | — | skipped |")
        elif r.get("error"):
            lines.append(f"| {r.get('case_id', '?')} | err | — | — | {r['error']} |")
        else:
            lines.append(
                f"| {r.get('case_id')} | {r.get('status')} | {r.get('flag')} | "
                f"{r.get('close')} | asof {r.get('asof')} |"
            )
    lines += ["", "规则：`confirmed` 后人工校准 checklist，再考虑写入 SELECTION_ENGINE。", ""]
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")

    # 重点关注看板（focus_watchlist）
    by_case = {r.get("case_id"): r for r in results if r.get("case_id")}
    focus_lines = [
        f"# 重点关注跟踪  asof={day.date()}",
        "",
        "| 优先级 | 标的 | flag | close | rank/score | 闸门提示 |",
        "|--------|------|------|------:|------------|----------|",
    ]
    if FOCUS_WL.exists():
        wl = json.loads(FOCUS_WL.read_text(encoding="utf-8"))
        for item in sorted(wl.get("items") or [], key=lambda x: x.get("priority", "Z")):
            track_path = ROOT / item.get("track", "")
            case_id = None
            last = {}
            if track_path.exists():
                tr = json.loads(track_path.read_text(encoding="utf-8"))
                case_id = tr.get("case_id")
                last = (tr.get("logs") or [{}])[-1]
            rr = by_case.get(case_id) or {}
            close = rr.get("close") if rr.get("close") is not None else last.get("close")
            flag = rr.get("flag") or last.get("flag") or "—"
            sc = last.get("score_v3")
            rk = last.get("rank_today_v3")
            sc_s = f"r{int(rk)}/{sc:.3f}" if rk is not None and sc is not None else "—"
            tip = last.get("note") or ""
            if len(tip) > 40:
                tip = tip[:40] + "…"
            focus_lines.append(
                f"| {item.get('priority')} | {item.get('name')} | {flag} | {close} | {sc_s} | {tip} |"
            )
        focus_lines += [
            "",
            "名单：`data/focus_watchlist.json`｜江丰 P0：站上 MA60 再试仓，站上 MA20 再谈核心仓。",
            "",
        ]
    else:
        focus_lines += ["", "_无 focus_watchlist.json_", ""]
    OUT_FOCUS.write_text("\n".join(focus_lines), encoding="utf-8")
    return results


def main(argv: list[str] | None = None) -> None:
    argv = argv if argv is not None else sys.argv[1:]
    asof = argv[0] if argv else None
    rows = run_daily(asof)
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    print(f"status → {OUT_MD}")
    print(f"focus  → {OUT_FOCUS}")


if __name__ == "__main__":
    main()