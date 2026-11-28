"""
板后雷达 · 审计规则自进化（audit-only）。

Caller: banhou_radar_daily.run / CLI
Reads: journal/settlements.csv
Writes: output/audit_rules.json, journal/evolve_log.md

硬约束：只收紧外挂展示/过滤；禁止写 SELECTION_ENGINE / score_v3。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from .config import OUT
from .journal import JOURNAL

RULES_JSON = OUT / "audit_rules.json"
EVOLVE_LOG = JOURNAL / "evolve_log.md"

# 默认基线（无结算或样本不足时）
DEFAULT_RULES: dict[str, Any] = {
    "version": 1,
    "audit_only": True,
    "writes_main_chain": False,
    "filters": {
        "score_pass_continuation": 60.0,
        "prelimit_min_score": 22.0,
        "exclude_harvest_risk": False,
        "allowed_primary_tags": None,  # None = 不限制
        "pause_prelimit": False,
        "pause_continuation": False,
        "max_continuation_show": 8,
        "max_prelimit_show": 15,
    },
    "promotion_gate": {
        "min_samples": 40,
        "min_hit_rate": 0.15,
        "status": "blocked",
        "note": "未达标前禁止提案进主链",
        "by_kind": {},
    },
}

ELIGIBLE_STATUS = "eligible_for_human_review"
BLOCKED_STATUS = "blocked"


class PromotionBlockedError(RuntimeError):
    """晋升门未开：禁止提案 SELECTION_ENGINE。"""


def _kind_gate(n: int, hit: float, min_n: int, min_hit: float) -> dict:
    if n >= min_n and hit == hit and hit >= min_hit:
        return {
            "status": ELIGIBLE_STATUS,
            "n": int(n),
            "hit_rate": round(float(hit), 4),
            "note": "命中门槛触达：可人工评估是否提案（系统不自动写入）。",
        }
    why = f"样本 {n}/{min_n}" if n < min_n else f"命中 {hit:.1%} < {min_hit:.0%}"
    return {
        "status": BLOCKED_STATUS,
        "n": int(n),
        "hit_rate": None if hit != hit else round(float(hit), 4),
        "note": f"未达标（{why}）禁止提案进主链",
    }


def can_propose_selection_engine(
    kind: str | None = None,
    rules: dict[str, Any] | None = None,
) -> tuple[bool, str]:
    """
    仅当晋升门为 eligible_for_human_review 时返回 True。
    kind=continuation|prelimit 查分项；kind=None 查总体门。
    系统永不写 SELECTION_ENGINE / score_v3。
    """
    rules = rules or load_rules()
    if rules.get("writes_main_chain"):
        return False, "writes_main_chain 必须为 False；拒绝提案。"
    gate = rules.get("promotion_gate") or {}
    if kind:
        kg = (gate.get("by_kind") or {}).get(kind) or {}
        st = kg.get("status") or BLOCKED_STATUS
        note = kg.get("note") or "分项晋升门未开"
        return st == ELIGIBLE_STATUS, f"{kind}: {st} — {note}"
    st = gate.get("status") or BLOCKED_STATUS
    note = gate.get("note") or "晋升门未开"
    return st == ELIGIBLE_STATUS, f"overall: {st} — {note}"


def require_human_review_gate(
    kind: str | None = None,
    rules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """硬闸：未 eligible 则抛 PromotionBlockedError。通过也不写主链。"""
    ok, msg = can_propose_selection_engine(kind, rules)
    if not ok:
        raise PromotionBlockedError(
            f"禁止提案 SELECTION_ENGINE：{msg}。"
            f"须 {ELIGIBLE_STATUS} 后由人工编辑，系统不写入。"
        )
    return {
        "allowed": True,
        "writes_main_chain": False,
        "message": msg + "；仅允许人工提案，本函数不写 SELECTION_ENGINE。",
    }


def load_rules() -> dict[str, Any]:
    if not RULES_JSON.exists():
        return json.loads(json.dumps(DEFAULT_RULES))
    try:
        data = json.loads(RULES_JSON.read_text(encoding="utf-8"))
    except Exception:
        return json.loads(json.dumps(DEFAULT_RULES))
    out = json.loads(json.dumps(DEFAULT_RULES))
    out.update({k: v for k, v in data.items() if k not in ("filters", "promotion_gate")})
    if isinstance(data.get("filters"), dict):
        out["filters"].update(data["filters"])
    if isinstance(data.get("promotion_gate"), dict):
        out["promotion_gate"].update(data["promotion_gate"])
    out["audit_only"] = True
    out["writes_main_chain"] = False
    return out


def _hit_rate(df: pd.DataFrame) -> float:
    if df is None or df.empty or "hit_limit_next" not in df.columns:
        return float("nan")
    return float(df["hit_limit_next"].mean())


def evolve_from_settlements(min_n: int = 10) -> dict[str, Any]:
    """根据 settlements 收紧审计规则；样本不足则保持/写默认。"""
    JOURNAL.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    rules = load_rules()
    rationale: list[str] = []
    path = JOURNAL / "settlements.csv"
    if not path.exists():
        rules["updated"] = datetime.now().isoformat(timespec="seconds")
        rules["stats"] = {"n": 0}
        rules["rationale"] = ["尚无结算，使用默认审计规则。"]
        _persist(rules, changed=True)
        return rules

    df = pd.read_csv(path, dtype={"ts_code": str})
    n = len(df)
    overall = _hit_rate(df)
    by_kind = {k: _hit_rate(g) for k, g in df.groupby("kind")} if n else {}
    cont = df[df["kind"] == "continuation"] if "kind" in df.columns else df.iloc[0:0]
    pre = df[df["kind"] == "prelimit"] if "kind" in df.columns else df.iloc[0:0]
    hr = (
        df[df["harvest_risk"] == 1]
        if "harvest_risk" in df.columns
        else df.iloc[0:0]
    )

    f = dict(rules["filters"])
    prev_snap = json.dumps(f, sort_keys=True, ensure_ascii=False)

    # --- 按 kind 收紧展示（只往严；不写主链）---
    # 总体命中不再一刀切暂停嗅探/抬延续阈值，避免嗅探 0% 拖死延续展示。
    if n >= min_n and overall == overall and overall < 0.12:
        f["exclude_harvest_risk"] = True
        rationale.append(
            f"总命中 {overall:.1%}（n={n}）<12%：默认剔 harvest_risk=1（展示层）。"
        )

    if len(cont) >= 5 and _hit_rate(cont) < 0.08:
        f["score_pass_continuation"] = max(float(f["score_pass_continuation"]), 68.0)
        rationale.append(f"延续命中 {_hit_rate(cont):.1%}（n={len(cont)}）：延续阈值≥68。")
    elif len(cont) >= 5 and _hit_rate(cont) < 0.12:
        f["score_pass_continuation"] = max(float(f["score_pass_continuation"]), 65.0)
        rationale.append(f"延续命中 {_hit_rate(cont):.1%}（n={len(cont)}）：延续阈值≥65。")

    if len(pre) >= 8 and _hit_rate(pre) < 0.05:
        f["pause_prelimit"] = True
        f["prelimit_min_score"] = max(float(f["prelimit_min_score"]), 35.0)
        rationale.append(
            f"嗅探命中 {_hit_rate(pre):.1%}（n={len(pre)}）：暂停嗅探 Top 展示（仍记账）。"
        )

    if len(hr) >= 8 and _hit_rate(hr) <= overall:
        f["exclude_harvest_risk"] = True
        rationale.append(
            f"收割标签命中 {_hit_rate(hr):.1%}（n={len(hr)}）不优于整体：强制剔 harvest_risk=1。"
        )

    if "smart_money_tags" in df.columns and n >= min_n:
        tmp = df.copy()
        tmp["tag0"] = tmp["smart_money_tags"].astype(str).str.split("|").str[0]
        bad = []
        for tag, g in tmp.groupby("tag0"):
            if tag in ("healthy_thrust", "theme_resonance"):
                continue
            if len(g) >= 5 and _hit_rate(g) < 0.05:
                bad.append(str(tag))
        if bad and overall < 0.12:
            f["allowed_primary_tags"] = ["healthy_thrust", "theme_resonance"]
            rationale.append(f"危险标签低兑现 {bad[:4]}：仅保留良性/主线共振展示。")

    gate = dict(rules["promotion_gate"])
    min_n_gate = int(gate.get("min_samples", 40))
    min_hit = float(gate.get("min_hit_rate", 0.15))
    overall_g = _kind_gate(n, overall, min_n_gate, min_hit)
    cont_g = _kind_gate(len(cont), _hit_rate(cont), min_n_gate, min_hit)
    pre_g = _kind_gate(len(pre), _hit_rate(pre), min_n_gate, min_hit)
    gate["status"] = overall_g["status"]
    gate["note"] = overall_g["note"]
    gate["by_kind"] = {"continuation": cont_g, "prelimit": pre_g}
    if overall_g["status"] == ELIGIBLE_STATUS:
        rationale.append("晋升门：eligible_for_human_review（仍须人工；系统不写 SELECTION_ENGINE）。")
    else:
        rationale.append(f"晋升门 blocked：{overall_g['note']}")
    rationale.append(f"分项门 continuation={cont_g['status']} prelimit={pre_g['status']}。")

    if not rationale:
        rationale.append("规则无新增收紧；维持当前审计过滤。")

    rules["filters"] = f
    rules["promotion_gate"] = gate
    rules["stats"] = {
        "n": n,
        "overall_hit_rate": None if overall != overall else round(overall, 4),
        "by_kind": {k: (None if v != v else round(v, 4)) for k, v in by_kind.items()},
        "continuation_n": int(len(cont)),
        "prelimit_n": int(len(pre)),
        "harvest_n": int(len(hr)),
    }
    rules["rationale"] = rationale
    rules["updated"] = datetime.now().isoformat(timespec="seconds")
    rules["audit_only"] = True
    rules["writes_main_chain"] = False

    changed = json.dumps(f, sort_keys=True, ensure_ascii=False) != prev_snap
    _persist(rules, changed=changed)
    return rules


def _persist(rules: dict[str, Any], changed: bool) -> None:
    RULES_JSON.write_text(json.dumps(rules, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    JOURNAL.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().isoformat(timespec="seconds")
    lines = [
        f"## {stamp}{' · 规则已收紧' if changed else ' · 无变更'}",
        "",
        f"- 样本 n={rules.get('stats', {}).get('n')}",
        f"- 总命中={rules.get('stats', {}).get('overall_hit_rate')}",
        f"- 晋升门={rules.get('promotion_gate', {}).get('status')}",
        f"- filters={json.dumps(rules.get('filters'), ensure_ascii=False)}",
        "",
    ]
    for r in rules.get("rationale") or []:
        lines.append(f"- {r}")
    lines.append("")
    lines.append("> audit-only：不写 score_v3 / SELECTION_ENGINE")
    lines.append("")
    prev = EVOLVE_LOG.read_text(encoding="utf-8") if EVOLVE_LOG.exists() else "# 板后雷达 · 规则进化日志\n\n"
    if prev.startswith("#"):
        parts = prev.split("\n", 2)
        head = parts[0] + "\n\n"
        rest = parts[2] if len(parts) > 2 else ""
        EVOLVE_LOG.write_text(head + "\n".join(lines) + rest, encoding="utf-8")
    else:
        EVOLVE_LOG.write_text("\n".join(lines) + prev, encoding="utf-8")


def apply_audit_filters(
    df: pd.DataFrame,
    kind: str,
    rules: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """对外挂候选表施加审计过滤。pause 时返回空表。"""
    if df is None or df.empty:
        return df if df is not None else pd.DataFrame()
    rules = rules or load_rules()
    f = rules.get("filters") or {}
    out = df.copy()

    if kind == "continuation":
        if f.get("pause_continuation"):
            return out.iloc[0:0]
        thr = float(f.get("score_pass_continuation") or 60)
        if "score_total" in out.columns:
            out = out[out["score_total"].astype(float) >= thr]
        if f.get("exclude_harvest_risk") and "harvest_risk" in out.columns:
            out = out[out["harvest_risk"].fillna(0).astype(int) == 0]
        allowed = f.get("allowed_primary_tags")
        if allowed and "smart_money_tags" in out.columns:
            primary = out["smart_money_tags"].astype(str).str.split("|").str[0]
            out = out[primary.isin(list(allowed))]
        n = int(f.get("max_continuation_show") or 8)
        return out.head(n)

    if kind == "prelimit":
        if f.get("pause_prelimit"):
            return out.iloc[0:0]
        thr = float(f.get("prelimit_min_score") or 0)
        col = "prelimit_score" if "prelimit_score" in out.columns else "score_total"
        if col in out.columns:
            out = out[out[col].astype(float) >= thr]
        if f.get("exclude_harvest_risk") and "harvest_risk" in out.columns:
            out = out[out["harvest_risk"].fillna(0).astype(int) == 0]
        allowed = f.get("allowed_primary_tags")
        if allowed and "smart_money_tags" in out.columns:
            primary = out["smart_money_tags"].astype(str).str.split("|").str[0]
            out = out[primary.isin(list(allowed))]
        n = int(f.get("max_prelimit_show") or 15)
        return out.head(n)

    return out


def format_evolve_section(rules: dict[str, Any] | None = None) -> str:
    rules = rules or load_rules()
    f = rules.get("filters") or {}
    st = rules.get("stats") or {}
    gate = rules.get("promotion_gate") or {}
    lines = [
        "### 自我进化（审计规则）",
        f"- 更新：{rules.get('updated', '—')} · **audit-only** · 主链写入={rules.get('writes_main_chain')}",
        f"- 累计结算 n={st.get('n')} · 总命中={st.get('overall_hit_rate')}",
        f"- 延续阈值≥{f.get('score_pass_continuation')} · 剔收割={f.get('exclude_harvest_risk')} · "
        f"嗅探暂停={f.get('pause_prelimit')}",
        f"- 晋升门：`{gate.get('status')}` — {gate.get('note')}",
        f"- 分项门 continuation=`{(gate.get('by_kind') or {}).get('continuation', {}).get('status', '—')}`"
        f" · prelimit=`{(gate.get('by_kind') or {}).get('prelimit', {}).get('status', '—')}`"
        "（须 eligible_for_human_review 才允许人工提案）",
    ]
    for r in (rules.get("rationale") or [])[:4]:
        lines.append(f"- {r}")
    lines.append("- 规则文件：`limitup_continuation/output/audit_rules.json`")
    return "\n".join(lines)


def main(argv=None) -> None:
    import argparse

    ap = argparse.ArgumentParser(description="板后雷达审计规则自进化")
    ap.add_argument("--min-n", type=int, default=10)
    args = ap.parse_args(argv)
    rules = evolve_from_settlements(min_n=args.min_n)
    print(json.dumps(rules, ensure_ascii=False, indent=2))
    print(f"wrote {RULES_JSON}")
    print(f"wrote {EVOLVE_LOG}")


if __name__ == "__main__":
    main()
