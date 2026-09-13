#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
涨停板延续信号外接透镜（audit-only，不改 score_v3 / 下单）。

目的：
  读取涨停板延续系统的每日预测（journal/predictions_*.csv），
  与当前 signal_demo_all.csv 交叉比对，标注 Top10 候选中是否有涨停延续标的。
  同时输出 prelimit 预筛标的列表，供人工参考。

  本透镜仅做旁注标记，不影响 score_v3 排名和持仓建议。

用法：
  python3 feedback/limitup_continuation_lens.py
  python3 feedback/limitup_continuation_lens.py --asof 2026-08-07

输出：
  output/limitup_continuation_lens.json
  output/limitup_continuation_lens.md

Called by: CLI / 收盘后复盘；可被 pipeline 收尾 best-effort 调用。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT = ROOT / "output"
JOURNAL = ROOT / "limitup_continuation" / "output" / "journal"
SIGNAL_ALL = OUT / "signal_demo_all.csv"
SIGNAL_TOP10 = OUT / "signal_demo_top10.csv"

OUT_JSON = OUT / "limitup_continuation_lens.json"
OUT_MD = OUT / "limitup_continuation_lens.md"


def _load_latest_predictions() -> pd.DataFrame:
    """加载最新的 predictions CSV。"""
    if not JOURNAL.exists():
        return pd.DataFrame()
    files = sorted(JOURNAL.glob("predictions_*.csv"), reverse=True)
    if not files:
        return pd.DataFrame()
    df = pd.read_csv(files[0], dtype={"ts_code": str})
    df["predict_date"] = df["predict_date"].astype(str)
    return df


def _load_signal_all() -> pd.DataFrame:
    """加载当前 signal_demo_all.csv。"""
    if not SIGNAL_ALL.exists():
        return pd.DataFrame()
    return pd.read_csv(SIGNAL_ALL, dtype={"ts_code": str})


def _load_signal_top10() -> pd.DataFrame:
    """加载当前 signal_demo_top10.csv。"""
    if not SIGNAL_TOP10.exists():
        return pd.DataFrame()
    return pd.read_csv(SIGNAL_TOP10, dtype={"ts_code": str})


def _board_of(code: str) -> str:
    if code.endswith(".BJ"):
        return "北交"
    if code.startswith("688"):
        return "科创"
    if code.startswith("300") or code.startswith("301"):
        return "创业"
    return "主板"


def run(asof: str | None = None) -> dict:
    """生成涨停板延续透镜报告。

    Args:
        asof: 指定日期 YYYYMMDD，默认取最新 predictions 文件。

    Returns:
        透镜报告 dict。
    """
    OUT.mkdir(parents=True, exist_ok=True)

    # 1. 加载涨停板延续预测
    preds = _load_latest_predictions()
    if preds.empty:
        payload = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "audit_only": True,
            "primary_score_untouched": True,
            "status": "no_data",
            "message": "无涨停板延续预测数据（journal/predictions_*.csv 不存在）",
        }
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        OUT_MD.write_text("# 涨停板延续信号透镜\n\n> ⚠️ 无预测数据\n")
        return payload

    if asof:
        preds = preds[preds["predict_date"] == asof]
        if preds.empty:
            payload = {
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "audit_only": True,
                "primary_score_untouched": True,
                "status": "no_data_for_date",
                "message": f"无 {asof} 的涨停板延续预测数据",
            }
            OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            OUT_MD.write_text(f"# 涨停板延续信号透镜\n\n> ⚠️ 无 {asof} 预测数据\n")
            return payload

    predict_date = preds["predict_date"].iloc[0]

    # 分离 continuation 和 prelimit
    cont = preds[preds["kind"] == "continuation"].copy()
    prel = preds[preds["kind"] == "prelimit"].copy()

    # 2. 加载当前信号
    sig_all = _load_signal_all()
    sig_top10 = _load_signal_top10()

    # 3. 交叉比对
    top10_codes = set(sig_top10["ts_code"]) if not sig_top10.empty else set()
    all_codes = set(sig_all["ts_code"]) if not sig_all.empty else set()

    # Top10 中命中涨停延续的标的
    cont_in_top10 = []
    if not cont.empty and top10_codes:
        for _, row in cont.iterrows():
            if row["ts_code"] in top10_codes:
                cont_in_top10.append({
                    "ts_code": row["ts_code"],
                    "name": row.get("name", ""),
                    "industry": row.get("industry", ""),
                    "score_total": float(row.get("score_total", 0)),
                    "is_tech": int(row.get("is_tech", 0)),
                    "in_top10": True,
                })

    # signal_demo_all 中命中涨停延续的标的
    cont_in_all = []
    if not cont.empty and all_codes:
        for _, row in cont.iterrows():
            if row["ts_code"] in all_codes:
                cont_in_all.append({
                    "ts_code": row["ts_code"],
                    "name": row.get("name", ""),
                    "industry": row.get("industry", ""),
                    "score_total": float(row.get("score_total", 0)),
                    "is_tech": int(row.get("is_tech", 0)),
                    "in_top10": row["ts_code"] in top10_codes,
                })

    # prelimit 预筛标的（仅供人工参考）
    prelimit_list = []
    if not prel.empty:
        for _, row in prel.iterrows():
            prelimit_list.append({
                "ts_code": row["ts_code"],
                "name": row.get("name", ""),
                "industry": row.get("industry", ""),
                "prelimit_score": float(row.get("prelimit_score", 0)),
                "smart_money_tags": row.get("smart_money_tags", ""),
                "harvest_risk": float(row.get("harvest_risk", 0)) if pd.notna(row.get("harvest_risk")) else None,
                "in_signal_all": row["ts_code"] in all_codes,
                "in_top10": row["ts_code"] in top10_codes,
                "board": _board_of(row["ts_code"]),
            })

    # smart_money_tags 统计
    tag_counts = {}
    if not prel.empty and "smart_money_tags" in prel.columns:
        for tags in prel["smart_money_tags"].dropna():
            for t in str(tags).split(","):
                t = t.strip()
                if t:
                    tag_counts[t] = tag_counts.get(t, 0) + 1

    # 4. 生成报告
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "predict_date": predict_date,
        "audit_only": True,
        "primary_score_untouched": True,
        "lens_id": "limitup_continuation",
        "lens_name": "涨停板延续信号透镜",
        "summary": {
            "n_continuation": len(cont),
            "n_prelimit": len(prel),
            "n_cont_in_top10": len(cont_in_top10),
            "n_cont_in_all": len(cont_in_all),
            "n_prelimit_in_signal": sum(1 for p in prelimit_list if p["in_signal_all"]),
            "n_prelimit_in_top10": sum(1 for p in prelimit_list if p["in_top10"]),
        },
        "continuation_in_top10": cont_in_top10,
        "continuation_in_signal_all": cont_in_all,
        "prelimit_candidates": prelimit_list,
        "smart_money_tag_counts": tag_counts,
        "takeaways": _build_takeaways(
            len(cont), len(prel), len(cont_in_top10), len(cont_in_all), tag_counts
        ),
        "files": {
            "json": str(OUT_JSON.relative_to(ROOT)),
            "md": str(OUT_MD.relative_to(ROOT)),
            "source": f"limitup_continuation/output/journal/predictions_{predict_date}.csv",
        },
    }

    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(_to_md(payload), encoding="utf-8")
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_MD}")
    return payload


def _build_takeaways(
    n_cont: int, n_prel: int, n_top10: int, n_all: int, tags: dict
) -> list[str]:
    lines = []
    lines.append(f"涨停延续候选 {n_cont} 个，预筛 {n_prel} 个。")
    if n_top10 > 0:
        lines.append(f"⚠️ Top10 中有 {n_top10} 个标的同时出现在涨停延续列表——关注次日溢价风险。")
    else:
        lines.append("Top10 中无涨停延续标的。")
    if n_all > 0:
        lines.append(f"signal_demo_all 中有 {n_all} 个标的与涨停延续重叠。")
    if tags:
        top_tags = sorted(tags.items(), key=lambda x: -x[1])[:3]
        tag_str = "；".join(f"{t}({c})" for t, c in top_tags)
        lines.append(f"预筛 smart_money 标签 TOP3：{tag_str}。")
    lines.append("结论仅作旁注，禁止直接改 score_v3 / 自动下单。")
    return lines


def _to_md(p: dict) -> str:
    lines = [
        "# 涨停板延续信号透镜",
        "",
        f"> 生成：{p['generated_at']} ｜ 预测日期 {p['predict_date']}",
        f"> **audit-only**：不修改 score_v3 / 持仓计划 / 下单。",
        "",
        "## 概要",
        "",
        f"- 涨停延续候选：{p['summary']['n_continuation']}",
        f"- 预筛标的：{p['summary']['n_prelimit']}",
        f"- Top10 重叠：{p['summary']['n_cont_in_top10']}",
        f"- signal_all 重叠：{p['summary']['n_cont_in_all']}",
        f"- 预筛在 signal_all 中：{p['summary']['n_prelimit_in_signal']}",
        f"- 预筛在 Top10 中：{p['summary']['n_prelimit_in_top10']}",
        "",
        "## 结论要点",
        "",
    ]
    for t in p.get("takeaways") or []:
        lines.append(f"- {t}")

    # Top10 重叠标的
    lines += ["", "## Top10 中涨停延续标的", ""]
    if p.get("continuation_in_top10"):
        lines += ["| 代码 | 名称 | 行业 | 延续分 | 技术面 |", "|------|------|------|-------:|:------:|"]
        for r in p["continuation_in_top10"]:
            lines.append(f"| {r['ts_code']} | {r['name']} | {r['industry']} | {r['score_total']:.1f} | {'是' if r['is_tech'] else '否'} |")
    else:
        lines.append("_无_")

    # signal_all 重叠
    lines += ["", "## signal_all 中涨停延续标的", ""]
    if p.get("continuation_in_signal_all"):
        lines += ["| 代码 | 名称 | 行业 | 延续分 | 在Top10 |", "|------|------|------|-------:|:-------:|"]
        for r in p["continuation_in_signal_all"]:
            mark = "✅" if r["in_top10"] else ""
            lines.append(f"| {r['ts_code']} | {r['name']} | {r['industry']} | {r['score_total']:.1f} | {mark} |")
    else:
        lines.append("_无_")

    # prelimit 预筛
    lines += ["", "## 预筛标的（人工参考）", ""]
    if p.get("prelimit_candidates"):
        lines += ["| 代码 | 名称 | 行业 | 预筛分 | smart_money | 在signal | 板块 |", "|------|------|------|------:|:----------:|:--------:|:----:|"]
        for r in p["prelimit_candidates"][:20]:
            sig = "✅" if r["in_signal_all"] else ""
            lines.append(
                f"| {r['ts_code']} | {r['name']} | {r['industry']} | {r['prelimit_score']:.1f} | "
                f"{r.get('smart_money_tags', '')} | {sig} | {r['board']} |"
            )
        if len(p["prelimit_candidates"]) > 20:
            lines.append(f"\n_…共 {len(p['prelimit_candidates'])} 个预筛标的_")
    else:
        lines.append("_无_")

    # smart_money 标签统计
    if p.get("smart_money_tag_counts"):
        lines += ["", "## Smart Money 标签统计", ""]
        lines += ["| 标签 | 计数 |", "|------|-----:|"]
        for tag, cnt in sorted(p["smart_money_tag_counts"].items(), key=lambda x: -x[1]):
            lines.append(f"| {tag} | {cnt} |")

    lines += [
        "",
        "## 文件",
        "",
        f"- `{p['files']['json']}`",
        f"- `{p['files']['source']}`",
        "",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="涨停板延续信号透镜（audit-only）")
    ap.add_argument("--asof", default=None, help="指定日期 YYYYMMDD，默认取最新")
    args = ap.parse_args(argv)
    run(asof=args.asof)


if __name__ == "__main__":
    main()
