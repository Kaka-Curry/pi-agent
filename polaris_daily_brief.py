#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""北极星每日驾驶舱：把「今天做了什么 / 研究出了什么 / 卡在哪」收进一屏。

只读、确定性、单文件 HTML。每个结论都带来源、时间与哈希证据；研究产物冲突
并列披露；满仓偏好与市场风险提示分离，不产生交易指令。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent
RESEARCH_ROOT = Path("/Users/kaka/stock-selector")
OUT_DIR = ROOT / "output" / "daily_brief"
SCHEMA = "polaris.daily_brief/1"
STATUS_ORDER = {"BLOCKED": 0, "MISSING": 1, "STALE": 2, "FRESH": 3}


@dataclass(frozen=True)
class SourceSpec:
    key: str
    label: str
    path: Path
    role: str
    kind: str = "json"
    max_age_hours: float | None = 36.0
    required: bool = False
    daily: bool = True
    stale_if_flag: str | None = None


def _now(value: str | None = None) -> datetime:
    if value:
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.astimezone()
    return datetime.now().astimezone()


def _norm_asof(value: str) -> str:
    digits = re.sub(r"\D", "", str(value))
    if len(digits) != 8:
        raise ValueError(f"as-of 必须是 YYYYMMDD 或 YYYY-MM-DD：{value!r}")
    datetime.strptime(digits, "%Y%m%d")
    return digits


def _auto_asof(root: Path = ROOT) -> str:
    """未显式给 --as-of 时，以行情数据日为准，绝不用运行日冒充数据日。

    2026-11-05：18:00 链在旧行情上运行，但驾驶舱用 date +%Y%m%d 当数据日，
    于是 guardian/sanity/scores 全部被判定为 MISSING，整页 BLOCKED。
    数据日只能来自数据文件；运行日只作为最后兜底。
    """
    import csv

    path = root / "data" / "input_data.csv"
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            names = {str(n).lstrip("\ufeff"): n for n in (reader.fieldnames or [])}
            col = names.get("trade_date")
            if col:
                best = ""
                for row in reader:
                    digits = re.sub(r"\D", "", str(row.get(col) or ""))
                    if len(digits) >= 8 and digits[:8] > best:
                        best = digits[:8]
                if best:
                    return best
    except (OSError, csv.Error):
        pass
    tech_dir = root / "output" / "technicals"
    if tech_dir.is_dir():
        stamps = sorted(p.stem.rsplit("_", 1)[-1] for p in tech_dir.glob("technicals_????????.csv"))
        if stamps:
            return stamps[-1]
    return datetime.now().strftime("%Y%m%d")


def _parse_dt(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    s = str(value).strip().replace("Z", "+00:00")
    if not s:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt if dt.tzinfo else dt.astimezone()
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.astimezone()
    except ValueError:
        return None


def _age_hours(ts: datetime | None, now: datetime) -> float | None:
    if ts is None:
        return None
    return round((now - ts.astimezone()).total_seconds() / 3600.0, 2)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_json(path: Path) -> tuple[Any | None, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                rows.append(obj)
    except OSError:
        pass
    return rows


def _csv_rows(path: Path) -> int | None:
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            return max(0, sum(1 for _ in csv.reader(f)) - 1)
    except OSError:
        return None


def _declared_asof(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    for key in ("as_of", "asof", "trade_date", "as_of_date", "updated"):
        value = data.get(key)
        if value in (None, ""):
            continue
        digits = re.sub(r"\D", "", str(value))
        if len(digits) >= 8:
            return digits[:8]
    return ""


def _declared_time(data: Any, path: Path) -> datetime | None:
    if isinstance(data, dict):
        for key in ("generated_at", "published_at", "updated_at", "confirmed_at", "at"):
            dt = _parse_dt(data.get(key))
            if dt is not None:
                return dt
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    except OSError:
        return None


def _display_path(path: Path) -> str:
    for base in (ROOT, RESEARCH_ROOT):
        try:
            return str(path.relative_to(base))
        except ValueError:
            continue
    return str(path)


def _source_specs(
    asof: str, *, root: Path = ROOT, research_root: Path = RESEARCH_ROOT
) -> list[SourceSpec]:
    rr = research_root / "output" / "orca_research"
    return [
        # 持仓账本 asof = 最后成交回写日，不是行情日；无交易时不应因日期差判 STALE。
        # 价格新鲜度由 refresh_prices / holdings.sync 与 sanity C1/C10 管。
        SourceSpec("dual", "权威持仓账本", root / "data" / "dual_account_holdings.json", "账本", required=True, daily=False),
        SourceSpec("sync", "三边持仓对账", root / "data" / "holdings_sync_state.json", "账本", required=True),
        SourceSpec("posture", "组合仓位与主题暴露", root / "data" / "pm_posture.json", "组合", required=True),
        SourceSpec("sanity", "每日自检", root / "output" / "sanity_check" / f"sanity_{asof}.json", "自检", required=True),
        SourceSpec("manifest", "最新评分发布指针", root / "output" / "latest" / "latest_score_manifest.json", "发布", required=True),
        SourceSpec("publish_audit", "发布审计", root / "output" / "audit" / f"daily_publish_{asof}.json", "发布", max_age_hours=48.0),
        SourceSpec("guardian", "持仓 Guardian", root / "output" / "guardian" / f"guardian_{asof}.json", "风控", required=True),
        SourceSpec("crisis", "市场危机预警", root / "output" / "market_crisis_alert.json", "风控", required=True),
        SourceSpec("l1", "大盘择时", root / "output" / "l1_market_timing.json", "风控", required=True),
        SourceSpec("env", "换仓环境", root / "output" / "market_env_signal.json", "风控", max_age_hours=48.0),
        SourceSpec("recap", "持仓日报", root / "output" / "recap" / "daily_recap_latest.md", "研究/复盘", "text"),
        SourceSpec("plan", "下一交易日动作计划", root / "output" / "tomorrow_position_action_plan.md", "计划", "text"),
        SourceSpec("scores", "全市场评分", root / "output" / "recap" / f"scores_all_{asof}.csv", "数据", "csv"),
        SourceSpec("technicals", "技术面", root / "output" / "technicals" / f"technicals_{asof}.csv", "数据", "csv"),
        SourceSpec("top10", "Top10 候选", root / "output" / "signal_demo_top10.csv", "候选", "csv", max_age_hours=48.0, daily=False),
        SourceSpec("r7", "尾盘新开闸", root / "output" / "r7_new_open_gate.json", "候选", max_age_hours=48.0),
        # 研究/人工输入按周更节奏判定（8 天），否则每周中段都会误报 STALE。
        # 真正的状态仍由 stale_if_flag 与内容日期决定，不是靠放宽阈值掩盖。
        SourceSpec("monday_overrides", "人工周一计划源", root / "data" / "monday_e_overrides.json", "人工输入", max_age_hours=192.0, daily=False),
        SourceSpec("monday_plan", "周一计划产物", root / "output" / "monday_e_plan.json", "计划", max_age_hours=48.0, stale_if_flag="override_is_stale"),
        SourceSpec("v4_weights", "v4.0 生产权重", root / "output" / "v4_research" / "v4_active_weights.json", "评分", max_age_hours=2400.0, daily=False),
        SourceSpec("pmt_digest", "PMT 研究摘要", research_root / "output" / "pmt_digest_latest.json", "研究", max_age_hours=192.0),
        SourceSpec("orca_status", "Orca 研究状态", rr / "STATUS.json", "研究", max_age_hours=192.0),
        SourceSpec("orca_cycle", "Orca 最新循环", rr / "cycle_latest.json", "研究", max_age_hours=36.0),
        SourceSpec("orca_coverage_task", "池漏斗任务产物", rr / "TASK-coverage-funnel.json", "研究", max_age_hours=192.0),
        SourceSpec("orca_ic_head", "IC/头部口径诊断", rr / "TASK-ic-vs-head.json", "研究", max_age_hours=192.0),
        SourceSpec("orca_submitted", "研究提交日志", rr / "submitted.jsonl", "研究", "jsonl", max_age_hours=192.0),
        SourceSpec("orca_attempts", "研究执行日志", rr / "attempts.jsonl", "研究", "jsonl", max_age_hours=192.0),
    ]


def inspect_source(spec: SourceSpec, *, asof: str, now: datetime) -> dict[str, Any]:
    path = spec.path
    record: dict[str, Any] = {
        "key": spec.key, "label": spec.label, "path": _display_path(path), "role": spec.role,
        "exists": path.is_file(), "mtime": None, "age_hours": None, "declared_at": None,
        "content_age_hours": None, "declared_asof": "", "sha256": None,
        "status": "MISSING", "reason": "文件不存在", "data": None,
    }
    if not path.is_file():
        return record
    try:
        stat = path.stat()
    except OSError as exc:
        record.update(status="BLOCKED", reason=f"无法读取文件元数据：{type(exc).__name__}: {exc}")
        return record
    mtime = datetime.fromtimestamp(stat.st_mtime).astimezone()
    record["mtime"] = mtime.isoformat(timespec="seconds")
    record["age_hours"] = _age_hours(mtime, now)
    try:
        record["sha256"] = _sha256(path)
    except OSError as exc:
        record.update(status="BLOCKED", reason=f"无法计算 SHA256：{type(exc).__name__}: {exc}")
        return record
    data: Any = None
    parse_error: str | None = None
    if spec.kind == "json":
        data, parse_error = _load_json(path)
    elif spec.kind == "jsonl":
        data = _load_jsonl(path)
    if parse_error:
        record.update(status="BLOCKED", reason=f"解析失败：{parse_error}")
        return record
    record["data"] = data
    declared_at = _declared_time(data, path)
    record["declared_at"] = declared_at.isoformat(timespec="seconds") if declared_at else None
    if declared_at is not None:
        record["content_age_hours"] = _age_hours(declared_at, now)
    record["declared_asof"] = _declared_asof(data)
    reasons: list[str] = []
    if spec.daily and record["declared_asof"] and record["declared_asof"] != asof:
        reasons.append(f"内容日期 {record['declared_asof']} ≠ 驾驶舱数据日 {asof}")
    if spec.max_age_hours is not None:
        if record["age_hours"] is not None and record["age_hours"] > spec.max_age_hours:
            reasons.append(f"文件年龄 {record['age_hours']:.1f}h > {spec.max_age_hours:.0f}h")
        if record["content_age_hours"] is not None and record["content_age_hours"] > spec.max_age_hours:
            reasons.append(f"内容时间年龄 {record['content_age_hours']:.1f}h > {spec.max_age_hours:.0f}h")
    if spec.stale_if_flag and isinstance(data, dict) and bool(data.get(spec.stale_if_flag)):
        reasons.append(f"{spec.stale_if_flag}=true（产物新但内容来源陈旧）")
    if reasons:
        record["status"] = "STALE"
        record["reason"] = "；".join(reasons)
    else:
        record["status"] = "FRESH"
        record["reason"] = "文件与内容时间均在阈值内"
    return record


def _latest_glob(root: Path, pattern: str) -> Path | None:
    files = sorted(root.glob(pattern), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def _append_latest_chain_sources(
    specs: list[SourceSpec], asof: str, *, research_root: Path = RESEARCH_ROOT
) -> None:
    rr = research_root / "output" / "orca_research"
    patterns = [
        ("orca_conditional", "条件增量链", "CHAIN-conditional-increment_*.json"),
        ("orca_spread", "组合价差链", "CHAIN-portfolio-spread_*.json"),
        ("orca_power", "持有期功效链", "CHAIN-metric-horizon-power_*.json"),
        ("orca_forward", "前瞻结算链", "CHAIN-forward-settlement-progress_*.json"),
        ("orca_coverage_chain", "池漏斗链产物", "CHAIN-coverage-funnel-*.json"),
        ("orca_ic_chain", "IC/头部诊断链", "CHAIN-ic-vs-head-*.json"),
    ]
    for key, label, pattern in patterns:
        newest = _latest_glob(rr, pattern)
        if newest is not None:
            specs.append(SourceSpec(key, label, newest, "研究", max_age_hours=192.0, daily=False))


def _find_by_key(sources: dict[str, dict[str, Any]], key: str) -> dict[str, Any]:
    return sources.get(key) or {}


def _source_data(sources: dict[str, dict[str, Any]], key: str) -> Any:
    return _find_by_key(sources, key).get("data")


def _parse_sync_counts(sanity: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {"dual": None, "pmt": None, "tickflow": None, "detail": ""}
    for item in (sanity or {}).get("items", []):
        if item.get("id") != "C17":
            continue
        detail = str(item.get("detail") or "")
        out["detail"] = detail
        m = re.search(r"dual=(\d+)\s*/\s*pmt=(\d+)\s*/\s*tickflow=(\d+)", detail)
        if m:
            out.update(dual=int(m.group(1)), pmt=int(m.group(2)), tickflow=int(m.group(3)))
        break
    return out


def _flatten_dual(dual: dict[str, Any] | None) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    holdings: list[dict[str, Any]] = []
    by_account: dict[str, list[dict[str, Any]]] = {}
    if not isinstance(dual, dict):
        return holdings, by_account
    for account in ("aggressive", "stable"):
        block = dual.get(account) or {}
        rows = block.get("holdings") if isinstance(block, dict) else None
        if not isinstance(rows, list):
            continue
        account_mv = sum(float(r.get("market_value") or 0) for r in rows if isinstance(r, dict))
        by_account[account] = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            mv = float(r.get("market_value") or 0)
            row = {
                "code": str(r.get("ts_code") or ""), "name": str(r.get("name") or r.get("ts_code") or ""),
                "account": account, "market_value": mv, "weight": mv / account_mv if account_mv > 0 else 0.0,
            }
            holdings.append(row)
            by_account[account].append(row)
    return holdings, by_account


def _holdings_metrics(sources: dict[str, dict[str, Any]], asof: str) -> dict[str, Any]:
    dual = _source_data(sources, "dual")
    posture = _source_data(sources, "posture") or {}
    sanity = _source_data(sources, "sanity") or {}
    rows, by_account = _flatten_dual(dual if isinstance(dual, dict) else None)
    total_mv = sum(r["market_value"] for r in rows)
    total_capital = 0.0
    if isinstance(dual, dict):
        for account in ("aggressive", "stable"):
            block = dual.get(account) or {}
            if isinstance(block, dict):
                total_capital += float(block.get("capital") or 0)
    for r in rows:
        r["portfolio_weight"] = r["market_value"] / total_mv if total_mv > 0 else 0.0
    top = sorted(rows, key=lambda r: r["portfolio_weight"], reverse=True)
    max_account = None
    for account, arows in by_account.items():
        for r in arows:
            if max_account is None or r["weight"] > max_account["weight"]:
                max_account = {**r, "account_label": "进取" if account == "aggressive" else "稳健"}
    last_run = ((_source_data(sources, "sync") or {}).get("last_run") or {})
    sector = posture.get("current_sector_exposure") if isinstance(posture, dict) else {}
    if not isinstance(sector, dict):
        sector = {}
    posture_gross_pct = (
        float(posture.get("current_gross") or 0) * 100 if isinstance(posture, dict) else None
    )
    # 权威口径：dual 资本 + 市值。pm_posture 仅作交叉核对，避免两个页面各说各话。
    gross_pct = round(total_mv / total_capital * 100, 2) if total_capital > 0 else posture_gross_pct
    cash_pct = (
        round(100 - gross_pct, 2)
        if total_capital > 0 and gross_pct is not None
        else (float(posture.get("current_cash_pct") or 0) * 100 if isinstance(posture, dict) else None)
    )
    gross_gap_pp = (
        round(abs(gross_pct - posture_gross_pct), 2)
        if gross_pct is not None and posture_gross_pct is not None else None
    )
    return {
        "as_of": (dual or {}).get("asof") if isinstance(dual, dict) else None,
        "sync_status": last_run.get("status") or "UNKNOWN",
        "sync_counts": _parse_sync_counts(sanity),
        "n_holdings": len(rows),
        "gross_pct": gross_pct,
        "cash_pct": cash_pct,
        "posture_gross_pct": posture_gross_pct,
        "gross_gap_pp": gross_gap_pp,
        "gross_source": "dual_account_holdings" if total_capital > 0 else "pm_posture",
        "total_market_value": round(total_mv, 2),
        "total_capital": round(total_capital, 2) if total_capital > 0 else None,
        "target_gross_pct": float(posture.get("target_gross") or 0) * 100 if isinstance(posture, dict) else None,
        "max_name": top[0] if top else None,
        "max_account_name": max_account,
        "top_names": top[:10],
        "sector_exposure": sorted(
            [{"sector": k, "weight_pct": round(float(v) * 100, 2)} for k, v in sector.items() if isinstance(v, (int, float))],
            key=lambda x: -x["weight_pct"],
        ),
        "discipline_breaches": posture.get("discipline_breaches") or [],
        "price_source": posture.get("price_source") if isinstance(posture, dict) else None,
        "price_fresh": posture.get("price_fresh") if isinstance(posture, dict) else None,
        "price_n_stale": posture.get("price_n_stale") if isinstance(posture, dict) else None,
    }


def _sanity_metrics(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    s = _source_data(sources, "sanity") or {}
    items = s.get("items") if isinstance(s, dict) else []
    items = items if isinstance(items, list) else []
    warnings = [i for i in items if i.get("status") == "WARN"]
    failures = [i for i in items if i.get("status") == "FAIL"]
    return {
        "n_fail": int(s.get("n_fail") or len(failures)) if isinstance(s, dict) else None,
        "n_warn": int(s.get("n_warn") or len(warnings)) if isinstance(s, dict) else None,
        "warnings": warnings, "failures": failures,
        "generated_at": s.get("generated_at") if isinstance(s, dict) else None,
    }


def _publish_metrics(sources: dict[str, dict[str, Any]], asof: str) -> dict[str, Any]:
    m = _source_data(sources, "manifest") or {}
    if not isinstance(m, dict):
        m = {}
    detail = m.get("run_audit_fail_detail") or {}
    summary = m.get("run_audit_summary") or {}
    return {
        "status": m.get("status") or "MISSING", "as_of": m.get("as_of_date"),
        "published_at": m.get("published_at"), "is_current_asof": str(m.get("as_of_date") or "") == asof,
        "n_fail": summary.get("n_fail") if isinstance(summary, dict) else None,
        "fail_ids": detail.get("fail_ids") or [], "non_allowlisted_ids": detail.get("non_allowlisted_ids") or [],
        "caveats": [c.get("code") for c in m.get("caveats", []) if isinstance(c, dict)],
        "row_counts": m.get("row_counts") or {},
    }


def _risk_metrics(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    crisis = _source_data(sources, "crisis") or {}
    l1 = _source_data(sources, "l1") or {}
    env = _source_data(sources, "env") or {}
    guardian = _source_data(sources, "guardian") or {}
    return {
        "level": crisis.get("level") if isinstance(crisis, dict) else None,
        "ops_stance": crisis.get("ops_stance") if isinstance(crisis, dict) else None,
        "risk_reference_cap_pct": round(float(crisis.get("exposure_cap") or 0) * 100, 1) if isinstance(crisis, dict) else None,
        "up_ratio_pct": round(float(crisis.get("up_ratio") or 0) * 100, 1) if isinstance(crisis, dict) else None,
        "near_limit_down": crisis.get("n_near_limit_down") if isinstance(crisis, dict) else None,
        "reasons": (crisis.get("reasons") or []) if isinstance(crisis, dict) else [],
        "crisis_advice": crisis.get("position_advice") if isinstance(crisis, dict) else None,
        "l1_state": l1.get("state") if isinstance(l1, dict) else None,
        "l1_score": l1.get("composite_score") if isinstance(l1, dict) else None,
        "l1_advice": l1.get("position_advice") if isinstance(l1, dict) else None,
        "bottom_reversal": l1.get("bottom_reversal_alert") if isinstance(l1, dict) else None,
        "env": env.get("env") if isinstance(env, dict) else None,
        "env_advice": env.get("advice") if isinstance(env, dict) else None,
        "guardian_traffic": guardian.get("traffic") if isinstance(guardian, dict) else None,
        "guardian_decision": guardian.get("decision") if isinstance(guardian, dict) else None,
        "forced_trade": "无（系统只提示风险，不自动下单）",
    }


def _research_metrics(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    status = _source_data(sources, "orca_status") or {}
    if not isinstance(status, dict):
        status = {}
    layers = status.get("layers") or {}
    conclusion = layers.get("3_research_conclusion") or {}
    execution = layers.get("2_task_execution") or {}
    blockers = (layers.get("4_blockers") or {}).get("blockers") or []
    findings: list[dict[str, Any]] = []
    for key, category in (("orca_conditional", "未检出"), ("orca_spread", "探索性"), ("orca_power", "被否定"), ("orca_forward", "等依赖"), ("orca_ic_chain", "探索性")):
        rec = _find_by_key(sources, key)
        data = rec.get("data") or {}
        if not isinstance(data, dict):
            continue
        line = data.get("line") or data.get("verdict") or data.get("one_line")
        if line:
            findings.append({"category": category, "title": rec.get("label"), "detail": str(line), "source": rec.get("path"), "source_status": rec.get("status")})
    task_cov = _source_data(sources, "orca_coverage_task") or {}
    chain_cov = _source_data(sources, "orca_coverage_chain") or {}
    task_exec = ((task_cov.get("summary") or {}).get("executable") or {}).get("min") if isinstance(task_cov, dict) else None
    chain_exec = ((chain_cov.get("summary") or {}).get("executable") or {}).get("min") if isinstance(chain_cov, dict) else None
    conflicts: list[dict[str, Any]] = []
    if task_exec is not None and chain_exec is not None and task_exec != chain_exec:
        conflicts.append({"topic": "池漏斗可执行池最小值", "values": [
            {"label": "TASK 产物", "value": task_exec, "source": _find_by_key(sources, "orca_coverage_task").get("path")},
            {"label": "CHAIN 产物", "value": chain_exec, "source": _find_by_key(sources, "orca_coverage_chain").get("path")},
        ], "note": "两份产物口径冲突，必须并列披露；不得静默选一版。"})
    digest = _source_data(sources, "pmt_digest") or {}
    digest_rec = _find_by_key(sources, "pmt_digest")
    submitted = _source_data(sources, "orca_submitted") or []
    attempts = _source_data(sources, "orca_attempts") or []
    latest_submit = submitted[-1] if isinstance(submitted, list) and submitted else {}
    latest_attempt = attempts[-1] if isinstance(attempts, list) and attempts else {}
    latest_spec = latest_submit.get("spec") if isinstance(latest_submit, dict) else {}
    return {
        "status_label": status.get("overall_label"), "generated_at": status.get("generated_at"),
        "answered_open": conclusion.get("status"), "chains_ran": execution.get("chains_ran"),
        "active_tasks": execution.get("active_task") or [], "verified_conclusions": conclusion.get("verified_conclusions") or [],
        "answers": conclusion.get("answers") or [], "corrections": conclusion.get("corrections") or [],
        "findings": findings, "conflicts": conflicts, "blockers": blockers,
        "stale_digest": {
            "generated_at": digest.get("generated_at") if isinstance(digest, dict) else None,
            "status": digest_rec.get("status"),
            "reason": digest_rec.get("reason"),
            "usable_as_today": digest_rec.get("status") == "FRESH",
        },
        "submitted_count": len(submitted) if isinstance(submitted, list) else 0,
        "attempts_count": len(attempts) if isinstance(attempts, list) else 0,
        "latest_submit": {"at": latest_submit.get("at"), "action": latest_submit.get("action"), "task_id": latest_spec.get("task_id") if isinstance(latest_spec, dict) else None},
        "latest_attempt": {"at": latest_attempt.get("at"), "what": latest_attempt.get("what"), "result": latest_attempt.get("result"), "reason": latest_attempt.get("reason")},
    }


def _candidate_metrics(root: Path, sources: dict[str, dict[str, Any]], risk: dict[str, Any]) -> dict[str, Any]:
    rec = _find_by_key(sources, "top10")
    rows = _csv_rows(root / "output" / "signal_demo_top10.csv") if rec.get("exists") else None
    try:
        recap_text = (root / "output" / "recap" / "daily_recap_latest.md").read_text(encoding="utf-8")
    except OSError:
        recap_text = ""
    active_risk_block = ("TopN=0" in recap_text) or ("软风控禁止新开" in recap_text)
    if rows is None:
        state, reason = "MISSING", "候选文件缺失，不能判断是主动关闭还是链路故障"
    elif rows > 0:
        state, reason = "OPEN", f"当前有 {rows} 个候选；仍需过硬闸门"
    elif active_risk_block:
        state, reason = "ACTIVE_RISK_CLOSED", "0 条候选是 DEFCON1 主动关闭新开，不是空文件或链路故障"
    else:
        state, reason = "UNEXPECTED_EMPTY", "候选文件为空，且未找到主动风控关闭标记，需检查链路"
    return {"rows": rows, "state": state, "reason": reason, "active_risk_block": active_risk_block, "risk_level": risk.get("level")}


def _paper_arm_progress(
    root: Path = ROOT,
    *,
    arm: str,
    score_column: str,
    required: int = 20,
    owner_approval_required: bool = True,
) -> dict[str, Any]:
    """Count unique recommendation days for one paper arm."""
    path = root / "output" / "paper_ab_picks.csv"
    dates: set[str] = set()
    rows = 0
    if path.is_file():
        try:
            with path.open(encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    if row.get("arm") != arm:
                        continue
                    score = str(row.get(score_column, "")).strip().lower()
                    if score in ("", "nan", "none"):
                        continue
                    day = str(row.get("reco_date", "")).strip()[:10]
                    if day:
                        dates.add(day)
                        rows += 1
        except OSError:
            pass
    days = len(dates)
    return {
        "days": days,
        "required": int(required),
        "remaining": max(0, int(required) - days),
        "rows": rows,
        "last_date": max(dates) if dates else None,
        "status": "ready_for_owner_review" if days >= int(required) else "collecting",
        "arm": arm,
        "score_column": score_column,
        "owner_approval_required": bool(owner_approval_required),
    }


def _v4_paper_progress(root: Path = ROOT, required: int = 20) -> dict[str, Any]:
    """v4 production validation window; it no longer waits for promotion approval."""
    return _paper_arm_progress(
        root,
        arm="experiment_v4_dynamic",
        score_column="score_v4",
        required=required,
        owner_approval_required=False,
    )


def _v38_paper_progress(root: Path = ROOT, required: int = 20) -> dict[str, Any]:
    return _paper_arm_progress(
        root,
        arm="experiment_v3_8_contrarian",
        score_column="score_v3_8_contrarian",
        required=required,
        owner_approval_required=True,
    )




def _panel_freshness_metrics(asof: str, root: Path = ROOT) -> dict[str, Any]:
    """控制面健康：panel_long vs 上一交易日（只读）。失败时诚实降级，不阻断 brief。"""
    try:
        import sys
        cp = str(root / "control_plane")
        if cp not in sys.path:
            sys.path.insert(0, cp)
        from panel_freshness_check import check_panel_long_freshness  # type: ignore

        result = check_panel_long_freshness(asof=asof)
        status = str(result.get("status") or "missing")
        if status == "ok":
            label = "PASS"
        elif status == "ahead":
            label = "ATTENTION"
        else:
            label = "ATTENTION"
        detail = (
            f"panel_max={result.get('panel_max_date') or '—'} · "
            f"expected_prev={result.get('expected_prev_trade_day') or '—'} · "
            f"status={status} · cal={result.get('calendar_source') or '—'}"
        )
        if result.get("lag_calendar_days") is not None:
            detail += f" · lag_days={result.get('lag_calendar_days')}"
        return {
            "check_id": result.get("check_id") or "panel_long_vs_prev_trade_day",
            "status": status,
            "activity_status": label,
            "detail": detail,
            "panel_max_date": result.get("panel_max_date"),
            "expected_prev_trade_day": result.get("expected_prev_trade_day"),
            "calendar_source": result.get("calendar_source"),
            "lag_calendar_days": result.get("lag_calendar_days"),
            "read_only": True,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "check_id": "panel_long_vs_prev_trade_day",
            "status": "error",
            "activity_status": "ATTENTION",
            "detail": f"panel_freshness_check 不可用：{type(exc).__name__}: {exc}",
            "read_only": True,
        }


def _factor_promotion_metrics(root: Path = ROOT) -> dict[str, Any]:
    """只读汇总 research/candidates 与 output/factor_promotion；缺失时诚实说明。"""
    cand_dir = root / "research" / "candidates"
    out_dir = root / "output" / "factor_promotion"
    candidates: list[dict[str, Any]] = []
    if cand_dir.is_dir():
        for path in sorted(cand_dir.glob("*.json")):
            if path.name.startswith("_") or ".suggestion." in path.name:
                continue
            data, err = _load_json(path)
            if not isinstance(data, dict):
                candidates.append({
                    "file": path.name,
                    "factor_id": path.stem,
                    "status": "UNREADABLE",
                    "error": err or "not a JSON object",
                })
                continue
            paper = data.get("paper") if isinstance(data.get("paper"), dict) else {}
            approval = data.get("owner_approval") if isinstance(data.get("owner_approval"), dict) else {}
            candidates.append({
                "file": path.name,
                "factor_id": data.get("factor_id") or data.get("model_id") or path.stem,
                "candidate_type": data.get("candidate_type") or "single_factor",
                "name": data.get("name"),
                "status": data.get("status") or "REGISTERED",
                "paper_days": paper.get("days"),
                "owner_approved": approval.get("approved") is True,
                "source_receipt": data.get("source_receipt"),
            })
    else:
        candidates = []

    results: list[dict[str, Any]] = []
    if out_dir.is_dir():
        # 每个候选取最新 stage 优先：production > paper > research
        rank = {"production": 3, "paper": 2, "research": 1}
        best: dict[str, dict[str, Any]] = {}
        for path in sorted(out_dir.glob("*.json")):
            if path.name.startswith("_") or ".suggestion." in path.name:
                continue
            data, err = _load_json(path)
            if not isinstance(data, dict):
                continue
            fid = str(data.get("factor_id") or path.stem.split(".")[0])
            stage = str(data.get("stage") or "")
            prev = best.get(fid)
            if prev is None or rank.get(stage, 0) >= rank.get(str(prev.get("stage")), 0):
                best[fid] = {
                    "file": path.name,
                    "factor_id": fid,
                    "candidate_type": data.get("candidate_type"),
                    "stage": stage,
                    "decision": data.get("decision"),
                    "section7_complete": data.get("section7_complete"),
                    "failed_count": len(data.get("failed") or []),
                    "note": data.get("note"),
                }
        results = [best[k] for k in sorted(best)]
    missing = []
    if not cand_dir.is_dir():
        missing.append("research/candidates/ 目录不存在")
    elif not candidates:
        missing.append("research/candidates/ 无 JSON 候选")
    if not out_dir.is_dir():
        missing.append("output/factor_promotion/ 目录不存在")
    elif not results:
        missing.append("output/factor_promotion/ 尚无闸门结果")
    return {
        "candidates_dir": str(cand_dir.relative_to(root)) if cand_dir.is_dir() else "research/candidates",
        "results_dir": str(out_dir.relative_to(root)) if out_dir.is_dir() else "output/factor_promotion",
        "candidate_count": len(candidates),
        "result_count": len(results),
        "candidates": candidates,
        "latest_results": results,
        "missing": missing,
        "status": "READY" if candidates and results else ("PARTIAL" if candidates or results else "MISSING"),
    }


def _discovery_loop_metrics(root: Path = ROOT) -> dict[str, Any]:
    """只读汇总发现环 8f/8fv/8g；缺失时诚实标 MISSING/PARTIAL，不编造。"""

    def _rel(path: Path | None) -> str | None:
        if path is None:
            return None
        try:
            return str(path.relative_to(root))
        except ValueError:
            return str(path)

    def _latest(paths: Iterable[Path], *, exclude: tuple[str, ...] = ()) -> Path | None:
        found: list[tuple[float, Path]] = []
        for path in paths:
            if any(token in path.name for token in exclude):
                continue
            try:
                found.append((path.stat().st_mtime, path))
            except OSError:
                continue
        return max(found, key=lambda pair: pair[0])[1] if found else None

    def _parse_disc_md(path: Path) -> dict[str, Any]:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return {}
        parsed: dict[str, Any] = {}
        m = re.search(r"^- status:\s*\*\*([^*]+)\*\*", text, re.MULTILINE)
        if m:
            parsed["status"] = m.group(1).strip()
        m = re.search(r"^- cells:\s*ok=(\d+)\s+fail/skip=(\d+)\s+registered=(\d+)", text, re.MULTILINE)
        if m:
            parsed["ok_count"] = int(m.group(1))
            parsed["fail_count"] = int(m.group(2))
            parsed["registered_count"] = int(m.group(3))
        m = re.search(r"^- budget:\s*consumed\s+\+?(\d+)\s+\(total\s+(\d+)/(\d+)\)", text, re.MULTILINE)
        if m:
            parsed["tests_consumed"] = int(m.group(1))
            parsed["tests_consumed_total"] = int(m.group(2))
            parsed["max_tests"] = int(m.group(3))
        return parsed

    def _parse_verify_md(path: Path) -> dict[str, Any]:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return {}
        counts = {"promote": 0, "hold_small_pool": 0, "reject": 0, "other": 0}
        for line in text.splitlines():
            if not line.startswith("| DISC-"):
                continue
            parts = [part.strip() for part in line.strip().strip("|").split("|")]
            if len(parts) < 2:
                continue
            decision = parts[1]
            if decision == "PROMOTE_PAPER_OBS":
                counts["promote"] += 1
            elif decision == "HOLD_SMALL_POOL":
                counts["hold_small_pool"] += 1
            elif decision.startswith("REJECT"):
                counts["reject"] += 1
            else:
                counts["other"] += 1
        m = re.search(r"^- candidates_in:\s*(\d+)", text, re.MULTILINE)
        run_at = None
        m_run = re.search(r"^# 发现验证/WF\s+(.+)$", text, re.MULTILINE)
        if m_run:
            run_at = m_run.group(1).strip()
        return {
            "n_in": int(m.group(1)) if m else None,
            "run_at": run_at,
            "n_promote": counts["promote"],
            "n_hold_small_pool": counts["hold_small_pool"],
            "n_reject": counts["reject"],
            "n_other": counts["other"],
            "counted_from": "md_table",
        }

    missing: list[str] = []
    approved_values: list[bool] = []
    disc_dir = root / "output" / "daily_discovery"
    ledger_dir = root / "research" / "discovery" / "ledger"
    shadow_path = root / "output" / "disc_paper_shadow_last.json"
    budget_path = root / "research" / "discovery" / "budget.json"

    # 8f：优先最新 DISC JSON，其次最新 DISC MD，最后 ledger。
    disc_json = _latest(disc_dir.glob("DISC-*.json"), exclude=(".dryrun",)) if disc_dir.is_dir() else None
    disc_md = _latest(disc_dir.glob("DISC-*.md"), exclude=(".dryrun",)) if disc_dir.is_dir() else None
    disc_payload: dict[str, Any] = {}
    disc_source: Path | None = None
    disc_candidates = [p for p in (disc_json, disc_md) if p is not None and p.is_file()]
    disc_candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for picked in disc_candidates:
        if picked.suffix == ".md":
            parsed = _parse_disc_md(picked)
            if parsed:
                disc_payload = parsed
                disc_source = picked
                break
        else:
            data, _err = _load_json(picked)
            if isinstance(data, dict):
                disc_payload = data
                disc_source = picked
                break
    if not disc_payload and ledger_dir.is_dir():
        ledger_json = _latest(ledger_dir.glob("DISC-*.json"))
        if ledger_json is not None:
            data, _err = _load_json(ledger_json)
            if isinstance(data, dict):
                disc_payload = data
                disc_source = ledger_json

    cells = disc_payload.get("cells") or []
    ok_count = disc_payload.get("ok_count")
    if ok_count is None and cells:
        ok_count = sum(1 for cell in cells if (cell.get("metrics") or {}).get("ok"))
    registered_count = disc_payload.get("registered_count")
    if registered_count is None and cells:
        registered_count = sum(1 for cell in cells if cell.get("candidate_path"))
    fail_count = disc_payload.get("fail_count")
    if fail_count is None and cells:
        fail_count = sum(1 for cell in cells if not (cell.get("metrics") or {}).get("ok"))
    disc = {
        "source": _rel(disc_source),
        "md_source": _rel(disc_md),
        "run_date": disc_payload.get("run_date"),
        "status": disc_payload.get("status"),
        "ok": ok_count,
        "fail": fail_count,
        "registered": registered_count,
        "tests_consumed": disc_payload.get("tests_consumed_this_run", disc_payload.get("tests_consumed")),
        "tests_consumed_total": disc_payload.get("tests_consumed_total"),
        "max_tests": disc_payload.get("max_tests"),
        "finished_at": disc_payload.get("finished_at") or disc_payload.get("started_at"),
    }
    if not disc_payload:
        missing.append("output/daily_discovery/DISC-*.json|md 与 research/discovery/ledger/DISC-*.json 均缺失")

    # 8fv：优先 VERIFY JSON，其次 VERIFY MD（output/daily_discovery 下的表格）。
    verify_json = _latest(disc_dir.glob("VERIFY-*.json")) if disc_dir.is_dir() else None
    verify_latest_json = root / "output" / "discovery_verify" / "VERIFY-latest.json"
    verify_md = _latest(disc_dir.glob("VERIFY-*.md")) if disc_dir.is_dir() else None
    verify_candidates = [
        p for p in (verify_json, verify_latest_json, verify_md) if p is not None and p.is_file()
    ]
    verify_candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    verify_payload: dict[str, Any] = {}
    verify_source: Path | None = None
    for picked in verify_candidates:
        if picked.suffix == ".md":
            parsed = _parse_verify_md(picked)
            if parsed:
                verify_payload = parsed
                verify_source = picked
                break
        else:
            data, _err = _load_json(picked)
            if isinstance(data, dict):
                verify_payload = data
                verify_source = picked
                break
    if verify_payload and "n_promote" not in verify_payload:
        results = verify_payload.get("results") or []
        verify_payload = dict(verify_payload)
        verify_payload["n_promote"] = sum(1 for r in results if r.get("decision") == "PROMOTE_PAPER_OBS")
        verify_payload["n_hold_small_pool"] = sum(1 for r in results if r.get("decision") == "HOLD_SMALL_POOL")
        verify_payload["n_reject"] = sum(1 for r in results if str(r.get("decision") or "").startswith("REJECT"))
    verify = {
        "source": _rel(verify_source),
        "run_at": verify_payload.get("run_at") or verify_payload.get("finished_at"),
        "n_in": verify_payload.get("n_in"),
        "n_promote": verify_payload.get("n_promote"),
        "n_hold_small_pool": verify_payload.get("n_hold_small_pool"),
        "n_reject": verify_payload.get("n_reject"),
        "n_other": verify_payload.get("n_other"),
        "counted_from": verify_payload.get("counted_from") or ("json" if verify_payload else None),
    }
    if not verify_payload:
        missing.append("output/daily_discovery/VERIFY-*.md 与 output/discovery_verify/VERIFY-latest.json 均缺失")

    # 8g：影子旁路日账摘要。
    shadow_payload: dict[str, Any] = {}
    if shadow_path.is_file():
        data, _err = _load_json(shadow_path)
        if isinstance(data, dict):
            shadow_payload = data
    update = shadow_payload.get("update") if isinstance(shadow_payload.get("update"), dict) else {}
    append = shadow_payload.get("append") if isinstance(shadow_payload.get("append"), dict) else {}
    refresh = shadow_payload.get("refresh") if isinstance(shadow_payload.get("refresh"), dict) else {}
    arms = []
    for item in update.get("items") or []:
        if not isinstance(item, dict):
            continue
        approved = item.get("approved")
        if isinstance(approved, bool):
            approved_values.append(approved)
        arms.append({
            "factor_id": item.get("factor_id") or item.get("arm"),
            "days": item.get("days"),
            "approved": approved,
        })
    arm_days = [arm["days"] for arm in arms if isinstance(arm.get("days"), int)]
    shadow = {
        "source": _rel(shadow_path) if shadow_path.is_file() else None,
        "at": shadow_payload.get("at"),
        "arm_count": len(arms) if arms else append.get("n_candidates"),
        "arms": arms,
        "max_days": max(arm_days) if arm_days else None,
        "min_days": min(arm_days) if arm_days else None,
        "daily_rows": refresh.get("daily_rows"),
        "picks_added": append.get("picks_added"),
        "production_score_untouched": shadow_payload.get("production_score_untouched"),
    }
    if not shadow_payload:
        missing.append("output/disc_paper_shadow_last.json 缺失")

    # 预算消耗。
    budget_payload: dict[str, Any] = {}
    if budget_path.is_file():
        data, _err = _load_json(budget_path)
        if isinstance(data, dict):
            budget_payload = data
    consumed = budget_payload.get("tests_consumed")
    max_tests = budget_payload.get("max_tests")
    remaining = None
    pct_used = None
    if isinstance(consumed, int) and isinstance(max_tests, int) and max_tests > 0:
        remaining = max(0, max_tests - consumed)
        pct_used = round(consumed / max_tests * 100.0, 1)
    budget = {
        "source": _rel(budget_path) if budget_path.is_file() else None,
        "account": budget_payload.get("account"),
        "grid_id": budget_payload.get("grid_id"),
        "status": budget_payload.get("status"),
        "tests_consumed": consumed,
        "max_tests": max_tests,
        "remaining": remaining,
        "pct_used": pct_used,
        "nights_run": budget_payload.get("nights_run"),
        "updated_at": budget_payload.get("updated_at"),
    }
    if not budget_payload:
        missing.append("research/discovery/budget.json 缺失")

    present = sum(1 for ok in (bool(disc_payload), bool(verify_payload), bool(shadow_payload), bool(budget_payload)) if ok)
    status = "MISSING" if present == 0 else ("PARTIAL" if missing else "READY")
    approved_all_false = False if any(approved_values) else (True if approved_values else None)
    return {
        "status": status,
        "missing": missing,
        "disc": disc,
        "verify": verify,
        "shadow": shadow,
        "budget": budget,
        "approved_all_false": approved_all_false,
        "owner_approval_reminder": "发现环只到 PAPER_ONLY 观察池；owner_approval.approved 仍为 false，未进生产主分/权重/持仓。",
    }


def _score_version_metrics(
    sources: dict[str, dict[str, Any]], *, root: Path = ROOT
) -> dict[str, Any]:
    payload = _source_data(sources, "v4_weights") or {}
    metrics = payload.get("reference_metrics_2023_2026") or {}
    try:
        from scoring_config import SCORE_PIPELINE_VERSION
    except Exception:
        SCORE_PIPELINE_VERSION = "v4.0"
    v4_progress = _v4_paper_progress(root=root)
    v38_progress = _v38_paper_progress(root=root)
    validation_status = (
        "VALIDATION_COMPLETE"
        if v4_progress["days"] >= v4_progress["required"]
        else "VALIDATION_WINDOW"
    )
    paper = {
            "version": "v4.0",
            "status": validation_status,
            "role": "生产验证窗",
            "top_n": (payload.get("portfolio") or {}).get("top_n"),
            "rebalance_days": (payload.get("portfolio") or {}).get("rebalance_days"),
            "refit_date": payload.get("refit_date"),
            "valid_until": payload.get("valid_until"),
            "train_end": payload.get("train_end"),
            "purge_days": payload.get("purge_days"),
            "weights": payload.get("weights") or {},
            "net_excess_return": metrics.get("net_excess_return"),
            "net_sharpe": metrics.get("net_sharpe"),
            "net_max_drawdown": metrics.get("net_max_drawdown"),
            "year_excess": metrics.get("year_excess") or {},
            "all_years_positive": metrics.get("all_years_positive"),
            "promotion": payload.get("promotion") or "owner_authorized_cutover_20261101",
            "paper_progress": v4_progress,
        }
    return {
        "production": {
            "version": SCORE_PIPELINE_VERSION,
            "status": "PRODUCTION_PRIMARY",
            "changed": False,
            "deployment_since": payload.get("deployment_since") or "2026-11-01",
            "primary_column": "score_v4",
            "value_source": "score_v4",
            "rollback_env": "POLARIS_PRIMARY_V4=0",
        },
        "paper": {
            **paper,
        },
        "legacy": {
            "version": "v3.7",
            "status": "LEGACY_FALLBACK",
            "score_column": "score_v3",
            "use_when": "POLARIS_PRIMARY_V4=0 或 v4 日内闸门失败",
        },
        "v38": {
            "version": "v3.8",
            "status": "PAPER_ONLY",
            "score_column": "score_v3_8_contrarian",
            "arm": "experiment_v3_8_contrarian",
            "paper_progress": v38_progress,
            "source_receipt": "control_plane/receipts/SCORE-V3-8-CANDIDATE-20261031.md",
        },
    }


def _activity(holdings: dict[str, Any], sanity: dict[str, Any], publish: dict[str, Any], research: dict[str, Any], risk: dict[str, Any]) -> list[dict[str, str]]:
    counts = holdings.get("sync_counts") or {}
    sync_detail = f"dual={counts.get('dual')} / PMT={counts.get('pmt')} / TickFlow={counts.get('tickflow')}" if counts.get("dual") is not None else "对账计数不可用"
    return [
        {"label": "三边持仓对账", "status": "PASS" if holdings.get("sync_status") == "IN_SYNC" else "ATTENTION", "detail": f"{holdings.get('sync_status')} · {sync_detail}"},
        {"label": "价格与组合口径", "status": "PASS" if holdings.get("price_fresh") else "ATTENTION", "detail": f"价格源 {holdings.get('price_source') or '缺失'} · stale={holdings.get('price_n_stale')}"},
        {"label": "每日自检", "status": "BLOCKED" if (sanity.get("n_fail") or 0) > 0 else ("ATTENTION" if (sanity.get("n_warn") or 0) > 0 else "PASS"), "detail": f"FAIL={sanity.get('n_fail')} · WARN={sanity.get('n_warn')}"},
        {"label": "评分发布", "status": "PASS" if publish.get("status") in ("SUCCESS", "DEGRADED") and publish.get("is_current_asof") else "ATTENTION", "detail": f"{publish.get('status')} · as_of={publish.get('as_of')} · published={publish.get('published_at')}"},
        {"label": "风险层", "status": "ATTENTION" if risk.get("level") not in (None, "OK") else "PASS", "detail": f"{risk.get('level') or '缺失'} · 上涨占比 {risk.get('up_ratio_pct')}% · 风险参考上限 {risk.get('risk_reference_cap_pct')}%"},
        {"label": "研究侧", "status": "ATTENTION" if research.get("blockers") or research.get("conflicts") else "PASS", "detail": f"{research.get('answered_open') or '状态缺失'} · 已验证结论 {len(research.get('verified_conclusions') or [])} 条"},
    ]


def _next_steps(*, holdings: dict[str, Any], sanity: dict[str, Any], publish: dict[str, Any], research: dict[str, Any], candidates: dict[str, Any], sources: dict[str, dict[str, Any]], asof: str) -> list[str]:
    steps: list[str] = []
    if holdings.get("sync_status") != "IN_SYNC":
        steps.append("先跑 `holdings_reconciler.py --check`，确认 TickFlow / PMT / dual 哪一边分叉；未一致前不要继续堆叠下游判断。")
    warn_ids = {str(i.get("id")) for i in sanity.get("warnings") or []}
    fail_ids = {str(i.get("id")) for i in sanity.get("failures") or []}
    if fail_ids:
        steps.append(f"先处理自检 FAIL：{', '.join(sorted(fail_ids))}；FAIL 未清零前不应把当日结果视为可用。")
    if "C1" in warn_ids:
        c1 = next((item for item in sanity.get("warnings") or [] if item.get("id") == "C1"), {})
        if holdings.get("price_fresh"):
            steps.append(
                f"C1 已回落为价格兜底告警：{c1.get('detail') or '有效价已对齐'}；"
                f"只有再次出现 stale 持仓时才重跑 `refresh_prices.py --asof {asof} --sync-guardian`。"
            )
        else:
            steps.append(f"跑 `refresh_prices.py --asof {asof} --sync-guardian`，让缺 technicals 的持仓走全 A 日线兜底，再重跑自检。")
    if "C4" in warn_ids:
        c4 = next((item for item in sanity.get("warnings") or [] if item.get("id") == "C4"), {})
        max_acct = holdings.get("max_account_name") or {}
        if max_acct:
            concentration = (
                f"{max_acct.get('name')} 在{max_acct.get('account_label') or max_acct.get('account')}账户内"
                f"市值占比 {float(max_acct.get('weight') or 0):.1%}"
                f"（自检 C4 按账户资本分母：{c4.get('evidence') or c4.get('detail') or '超限'}）"
            )
        else:
            concentration = c4.get("evidence") or c4.get("detail") or "存在单票超限"
        steps.append(
            f"复核单票集中度：{concentration}；"
            "按账户口径与全局组合口径分别判断，这是提示项，不自动减仓。"
        )
    if (holdings.get("gross_gap_pp") or 0) > 0.1:
        steps.append(
            f"gross 口径分叉 {holdings.get('gross_gap_pp'):.2f}pp：驾驶舱按 dual 重算 "
            f"{holdings.get('gross_pct'):.2f}%，pm_posture 为 {holdings.get('posture_gross_pct'):.2f}%；"
            "先重跑 `pm_decision_engine.py`，不得用旧 posture 覆盖权威账本。"
        )
    if "C12" in warn_ids:
        steps.append("人工确认 `data/monday_e_overrides.json` 是否仍适用；陈旧 planned 已隔离，`do_not_open` 保留，不要把它当成当日新买单。")
    if "C13" in warn_ids:
        steps.append("重跑两个审计透镜并核对写入者 provenance；同一天读到不同版本时，以带自证且在册写入者的文件为准。")
    if not publish.get("is_current_asof") or publish.get("status") in (None, "MISSING", "FAILED") or _find_by_key(sources, "manifest").get("status") != "FRESH":
        steps.append("先跑发布 dry-run，确认审计通过后再正式发布 `output/latest`；不得用旧 manifest 冒充今日结果。")
    if research.get("conflicts"):
        steps.append("研究侧池漏斗两份产物数值冲突，必须并列展示；先核对 cohort 与可执行定义，不能静默选一版。")
    if (research.get("stale_digest") or {}).get("status") == "STALE":
        digest_at = research["stale_digest"].get("generated_at") or "未知时间"
        steps.append(
            f"`pmt_digest_latest.json` 已陈旧（内容时间 {digest_at}），"
            "禁止把该摘要当今日结论；以 `STATUS.json` 与带时间戳 CHAIN 产物为准。"
        )
    plan = _source_data(sources, "monday_plan") or {}
    sleeves_health = ((plan.get("abc") or {}).get("sleeves_health") or {}) if isinstance(plan, dict) else {}
    if sleeves_health.get("blocking"):
        steps.append(
            "A/B/C 袖仓已自动 fail-closed："
            f"{sleeves_health.get('reason')}；先由 Owner 按当前持仓重填 core/elastic/setup，"
            "在此之前不生成新的 B/C 开仓。"
        )
    if not research.get("verified_conclusions"):
        steps.append("研究侧当前 0 条已验证结论；探索性/未检出结果不得升级为因子权重或选股规则。")
    if candidates.get("state") == "ACTIVE_RISK_CLOSED":
        steps.append("0 候选标记为“主动风控关闭”，不是链路故障；恢复新开前先等广度与跌停潮指标修复。")
    elif candidates.get("state") == "UNEXPECTED_EMPTY":
        steps.append("候选为空但没有主动风控标记，按链路故障排查评分、候选导出与软风控闸门。")
    if len(steps) < 3:
        steps.append("当前没有强制交易动作；维持满仓偏好时，重点检查单票/主题集中度与风险提示，不把低现金本身判为违规。")
    return steps[:8]


def build_brief(*, asof: str, now: datetime, root: Path = ROOT, research_root: Path = RESEARCH_ROOT) -> dict[str, Any]:
    asof = _norm_asof(asof)
    specs = _source_specs(asof, root=root, research_root=research_root)
    _append_latest_chain_sources(specs, asof, research_root=research_root)
    sources: dict[str, dict[str, Any]] = {}
    for spec in specs:
        record = inspect_source(spec, asof=asof, now=now)
        record["required"] = spec.required
        sources[spec.key] = record
    holdings = _holdings_metrics(sources, asof)
    sanity = _sanity_metrics(sources)
    publish = _publish_metrics(sources, asof)
    risk = _risk_metrics(sources)
    research = _research_metrics(sources)
    candidates = _candidate_metrics(root, sources, risk)
    score_versions = _score_version_metrics(sources, root=root)
    factor_promotion = _factor_promotion_metrics(root)
    discovery_loop = _discovery_loop_metrics(root)
    panel_freshness = _panel_freshness_metrics(asof, root=root)
    activity = _activity(holdings, sanity, publish, research, risk)
    activity.append({
        "label": "面板新鲜度",
        "status": panel_freshness.get("activity_status") or "ATTENTION",
        "detail": panel_freshness.get("detail") or "panel_freshness_check 无结果",
    })
    required_bad = [s for s in sources.values() if s.get("required") and s.get("status") in ("MISSING", "BLOCKED")]
    blocking = bool(required_bad) or holdings.get("sync_status") != "IN_SYNC" or (sanity.get("n_fail") or 0) > 0
    attention = bool((sanity.get("n_warn") or 0) > 0 or any(s.get("status") in ("STALE", "MISSING", "BLOCKED") for s in sources.values()) or research.get("blockers") or research.get("conflicts") or candidates.get("state") == "UNEXPECTED_EMPTY" or publish.get("status") not in ("SUCCESS", "DEGRADED"))
    if blocking:
        status, status_label = "BLOCKED", "有阻断项，今日结论不可直接使用"
    elif attention:
        status, status_label = "ATTENTION", "可运行，但有关注项"
    else:
        status, status_label = "OK", "正常"
    headline = "；".join([
        f"三边持仓 {holdings.get('sync_status')}",
        f"{risk.get('level') or '风险级别缺失'} 下候选状态为 {candidates.get('state')}",
        f"自检 {sanity.get('n_fail')} FAIL / {sanity.get('n_warn')} WARN",
        f"研究已验证结论 {len(research.get('verified_conclusions') or [])} 条",
    ]) + "。"
    return {
        "schema": SCHEMA, "as_of": asof, "generated_at": now.isoformat(timespec="seconds"),
        "status": status, "status_label": status_label, "headline": headline,
        "execution_profile": {"full_position_preference": True, "forced_trade": "无", "market_risk_action": "alert_only_no_forced_sell", "note": "满仓是用户主动偏好；风险上限只作为新增仓/集中度参考，系统不自动卖出。"},
        "holdings": holdings, "sanity": sanity, "publish": publish, "risk": risk, "research": research, "candidates": candidates,
        "score_versions": score_versions,
        "factor_promotion": factor_promotion,
        "discovery_loop": discovery_loop,
        "panel_freshness": panel_freshness,
        "system_activity": activity,
        "source_summary": {"total": len(sources), "fresh": sum(1 for s in sources.values() if s.get("status") == "FRESH"), "stale": sum(1 for s in sources.values() if s.get("status") == "STALE"), "missing": sum(1 for s in sources.values() if s.get("status") == "MISSING"), "blocked": sum(1 for s in sources.values() if s.get("status") == "BLOCKED")},
        "sources": sorted(sources.values(), key=lambda s: (STATUS_ORDER.get(s.get("status"), 9), s.get("key", ""))),
        "conflicts": research.get("conflicts") or [],
        "next_steps": _next_steps(holdings=holdings, sanity=sanity, publish=publish, research=research, candidates=candidates, sources=sources, asof=asof),
    }


def _pct(value: Any, digits: int = 1) -> str:
    try:
        return f"{float(value):.{digits}f}%"
    except (TypeError, ValueError):
        return "—"


def _dash(value: Any) -> Any:
    return "—" if value is None else value


def _md_source_table(sources: Iterable[dict[str, Any]]) -> list[str]:
    lines = [
        "| 来源 | 角色 | 状态 | 文件年龄 | 内容时间 | SHA256 | 说明 |",
        "|---|---|---|---:|---|---|---|",
    ]
    for s in sources:
        age = "—" if s.get("age_hours") is None else f"{s['age_hours']:.1f}h"
        declared = s.get("declared_at") or "—"
        sha = (s.get("sha256") or "—")[:12]
        lines.append(
            f"| `{s.get('path')}` | {s.get('role')} | **{s.get('status')}** | {age} | "
            f"{declared} | `{sha}` | {s.get('reason', '')} |"
        )
    return lines


def render_markdown(brief: dict[str, Any]) -> str:
    h = brief["holdings"]
    r = brief["risk"]
    p = brief["publish"]
    research = brief["research"]
    cand = brief["candidates"]
    score_versions = brief.get("score_versions") or {}
    prod = score_versions.get("production") or {}
    paper = score_versions.get("paper") or {}
    legacy = score_versions.get("legacy") or {}
    v38 = score_versions.get("v38") or {}
    paper_years = paper.get("year_excess") or {}
    pp = paper.get("paper_progress") or {}
    paper_year_text = " · ".join(
        f"{year} {_pct(float(value) * 100, 1)}"
        for year, value in sorted(paper_years.items())
        if value is not None
    ) or "逐年数据缺失"
    max_name = h.get("max_name") or {}
    max_acct = h.get("max_account_name") or {}
    counts = h.get("sync_counts") or {}
    lines = [
        f"# 北极星每日驾驶舱 · {brief['as_of']}",
        "",
        f"> **{brief['status']}** · {brief['status_label']}  ",
        f"> 生成 {brief['generated_at']} ｜ 强制交易：**无**",
        "",
        f"**一句话**：{brief['headline']}",
        "",
        "## 先看结论",
        "",
        f"- 三边持仓：**{h.get('sync_status')}**（dual={counts.get('dual')} / PMT={counts.get('pmt')} / TickFlow={counts.get('tickflow')}）",
        f"- 组合：gross **{_pct(h.get('gross_pct'))}** / 现金 **{_pct(h.get('cash_pct'))}**"
        f"（{h.get('gross_source')} 权威口径）；"
        f"最大全局单票 **{max_name.get('name', '—')} {_pct((max_name.get('portfolio_weight') or 0) * 100)}**，"
        f"最大账户内市值占比 **{max_acct.get('name', '—')} {_pct((max_acct.get('weight') or 0) * 100)}**",
        f"- 风险：**{r.get('level') or '缺失'}**；上涨占比 {r.get('up_ratio_pct')}%；"
        f"风险参考上限 {r.get('risk_reference_cap_pct')}%（仅新增仓约束，不强制降仓）",
        f"- 发布：**{p.get('status')}** · as_of={p.get('as_of')} · 当日={p.get('is_current_asof')}",
        f"- 候选：**{cand.get('state')}** · {cand.get('reason')}",
        f"- 研究：{research.get('answered_open') or '状态缺失'}；已验证结论 **{len(research.get('verified_conclusions') or [])}** 条",
        f"- 评分：生产 **{prod.get('version') or 'v4.0'} · {prod.get('status') or 'PRODUCTION_PRIMARY'}**；"
        f"验证窗 {(paper.get('paper_progress') or {}).get('days', 0)}/{(paper.get('paper_progress') or {}).get('required', 20)} 日；"
        f"v3.7 `{legacy.get('status') or 'LEGACY_FALLBACK'}`；v3.8 `{v38.get('status') or 'PAPER_ONLY'}`",
        "",
        "## 今日系统做了什么",
        "",
        "| 环节 | 状态 | 证据 |",
        "|---|---|---|",
    ]
    for a in brief["system_activity"]:
        lines.append(f"| {a['label']} | **{a['status']}** | {a['detail']} |")

    lines += ["", "## 评分版本与生产状态", ""]
    lines.append(
        f"- **生产**：`{prod.get('version') or 'v4.0'}` · `{prod.get('status') or 'PRODUCTION_PRIMARY'}`；"
        f"主分列 `{prod.get('primary_column') or 'score_v4'}`；"
        f"v3.7 legacy 保留在 `score_v3` / `score_v3_legacy`。切主日 {prod.get('deployment_since') or '2026-11-01'}。"
    )
    lines.append(
        f"- **生产验证窗**：v4.0 `{paper.get('status') or 'VALIDATION_WINDOW'}`；"
        f"{pp.get('days', 0)}/{pp.get('required', 20)} 个推荐日；"
        f"这只是回滚监测，不代表“尚未上线”。"
    )
    lines.append(
        f"- **证据**：Top{paper.get('top_n') or '—'} / {paper.get('rebalance_days') or '—'} 日 / 20bp；"
        f"2023–2026 净超额 {_pct((paper.get('net_excess_return') or 0) * 100)}，"
        f"Sharpe {paper.get('net_sharpe') if paper.get('net_sharpe') is not None else '—'}，"
        f"最大回撤 {_pct((paper.get('net_max_drawdown') or 0) * 100)}；{paper_year_text}。"
    )
    lines.append(
        f"- **判断**：四年全正 `{paper.get('all_years_positive')}`；"
        f"生产授权 `{paper.get('promotion') or 'owner_authorized_cutover_20261101'}`；"
        f"回滚 `{prod.get('rollback_env') or 'POLARIS_PRIMARY_V4=0'}`。"
    )
    lines.append(
        f"- **Legacy 回退**：v3.7 `{legacy.get('status') or 'LEGACY_FALLBACK'}`；"
        f"列 `{legacy.get('score_column') or 'score_v3'}`；"
        f"仅在 `{legacy.get('use_when') or 'POLARIS_PRIMARY_V4=0 或 v4 闸门失败'}` 时成为主分。"
    )
    v38pp = v38.get("paper_progress") or {}
    lines.append(
        f"- **Paper only**：v3.8 `{v38.get('status') or 'PAPER_ONLY'}`；"
        f"列 `{v38.get('score_column') or 'score_v3_8_contrarian'}`；"
        f"paper {v38pp.get('days', 0)}/{v38pp.get('required', 20)} 日、{v38pp.get('rows', 0)} 条 picks；不改 PRIMARY。"
    )

    promo = brief.get("factor_promotion") or {}
    lines += ["", "## 晋级闸门", ""]
    if promo.get("missing") and promo.get("status") == "MISSING":
        lines.append("- **状态**：缺失 — " + "；".join(promo.get("missing") or ["无候选/无闸门产物"]))
    else:
        lines.append(
            f"- **状态**：`{promo.get('status') or 'MISSING'}` · "
            f"候选 {promo.get('candidate_count', 0)} · 闸门结果 {promo.get('result_count', 0)}"
        )
        if promo.get("missing"):
            lines.append("- **缺口**：" + "；".join(promo["missing"]))
        for c in promo.get("candidates") or []:
            lines.append(
                f"- 候选 `{c.get('factor_id')}`（{c.get('candidate_type')}）"
                f" · paper.days={c.get('paper_days')} · owner_approved={c.get('owner_approved')}"
                f" · {c.get('name') or ''}"
            )
        for r in promo.get("latest_results") or []:
            lines.append(
                f"- 闸门 `{r.get('factor_id')}` @ `{r.get('stage')}` → **{r.get('decision')}**"
                f"（§7={r.get('section7_complete')} · failed={r.get('failed_count')}）"
            )
        if not (promo.get("candidates") or promo.get("latest_results")):
            lines.append("- 尚无候选 JSON 或闸门结果可汇总。")

    dl = brief.get("discovery_loop") or {}
    disc = dl.get("disc") or {}
    verify = dl.get("verify") or {}
    shadow = dl.get("shadow") or {}
    budget = dl.get("budget") or {}
    lines += ["", "## 发现环 8f/8fv/8g", ""]
    lines.append(
        f"- **状态**：`{dl.get('status') or 'MISSING'}` · 顺序 8f → 8fv → 8g → 8e → 8c；"
        "影子步骤 fail-open，不阻断主链。"
    )
    lines.append(
        f"- **8f 发现**：run_date={_dash(disc.get('run_date'))} · status=`{_dash(disc.get('status'))}` · "
        f"cells ok/fail/registered={_dash(disc.get('ok'))}/{_dash(disc.get('fail'))}/{_dash(disc.get('registered'))} · "
        f"源 `{_dash(disc.get('source'))}`"
    )
    lines.append(
        f"- **8fv 验证**：PROMOTE={_dash(verify.get('n_promote'))} · "
        f"HOLD_SMALL_POOL={_dash(verify.get('n_hold_small_pool'))} · REJECT={_dash(verify.get('n_reject'))} · "
        f"输入={_dash(verify.get('n_in'))} · run_at={_dash(verify.get('run_at'))} · 源 `{_dash(verify.get('source'))}`"
    )
    lines.append(
        f"- **8g 影子**：arms={_dash(shadow.get('arm_count'))} · "
        f"days(min/max)={_dash(shadow.get('min_days'))}/{_dash(shadow.get('max_days'))} · "
        f"daily_rows={_dash(shadow.get('daily_rows'))} · 源 `{_dash(shadow.get('source'))}`"
    )
    lines.append(
        f"- **预算**：{_dash(budget.get('tests_consumed'))}/{_dash(budget.get('max_tests'))} · "
        f"剩余 {_dash(budget.get('remaining'))} · 使用率 {_pct(budget.get('pct_used'))} · "
        f"nights={_dash(budget.get('nights_run'))} · 源 `{_dash(budget.get('source'))}`"
    )
    lines.append(f"- **边界**：{dl.get('owner_approval_reminder') or 'owner_approval.approved 仍为 false。'}")
    if dl.get("missing"):
        lines.append("- **缺口**：" + "；".join(dl["missing"]))

    panel = brief.get("panel_freshness") or {}
    lines += ["", "## 控制面健康", ""]
    lines.append(
        f"- **panel_freshness_check**：`{panel.get('status') or 'missing'}` · "
        f"{panel.get('detail') or '无结果'}"
    )

    lines += ["", "## 研究出了什么", ""]
    findings = research.get("findings") or []
    if findings:
        for f in findings:
            lines.append(f"- **[{f.get('category')}] {f.get('title')}**：{f.get('detail')}")
    else:
        lines.append("- 没有可读取的研究结论产物。")
    if not research.get("verified_conclusions"):
        lines.append("- **已验证结论为 0**：上述结果均不得升级为因子权重或实盘规则。")
    digest = research.get("stale_digest") or {}
    if digest.get("status") == "STALE":
        lines.append(f"- **陈旧摘要隔离**：`pmt_digest_latest.json` 生成于 {digest.get('generated_at')}，仅作历史材料。")

    lines += ["", "## 卡在哪", ""]
    if research.get("blockers"):
        for b in research["blockers"]:
            lines.append(f"- **{b.get('id')}**：{b.get('effect')}；解除：{b.get('unblock')}")
    else:
        lines.append("- 研究侧未登记阻塞项。")
    for c in brief.get("conflicts") or []:
        values = " vs ".join(f"{v.get('label')}={v.get('value')}" for v in c.get("values", []))
        lines.append(f"- **产物冲突**：{c.get('topic')} — {values}。{c.get('note')}")

    lines += ["", "## 持仓结构", "", "### 板块暴露", "", "| 板块 | 权重 |", "|---|---:|"]
    for s in h.get("sector_exposure") or []:
        lines.append(f"| {s['sector']} | {_pct(s['weight_pct'])} |")
    lines += ["", "### 全局前 10 单票", "", "| 代码 | 名称 | 账户 | 全局权重 |", "|---|---|---|---:|"]
    for t in h.get("top_names") or []:
        lines.append(
            f"| {t.get('code')} | {t.get('name')} | {t.get('account')} | "
            f"{_pct((t.get('portfolio_weight') or 0) * 100)} |"
        )

    lines += ["", "## 数据证据", ""] + _md_source_table(brief["sources"])
    lines += ["", "## 下一步", ""]
    for i, step in enumerate(brief.get("next_steps") or [], start=1):
        lines.append(f"{i}. {step}")
    lines += ["", "---", "只读驾驶舱，不构成投资建议，不产生交易指令。"]
    return "\n".join(lines) + "\n"


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _status_chip(status: str) -> str:
    cls = {
        "FRESH": "ok", "STALE": "warn", "MISSING": "bad", "BLOCKED": "bad",
        "OK": "ok", "ATTENTION": "warn", "PASS": "ok", "FAIL": "bad",
        "SUCCESS": "ok", "DEGRADED": "warn", "FAILED": "bad",
        "ACTIVE_RISK_CLOSED": "warn", "UNEXPECTED_EMPTY": "bad", "OPEN": "ok",
    }.get(str(status), "neutral")
    return f'<span class="chip {cls}">{_e(status)}</span>'


def _bar_rows(items: list[dict[str, Any]], label_key: str, value_key: str, suffix: str = "%") -> str:
    if not items:
        return '<p class="muted">无数据</p>'
    max_v = max(float(x.get(value_key) or 0) for x in items) or 1.0
    out = ['<div class="bars">']
    for x in items:
        value = float(x.get(value_key) or 0)
        width = max(1.0, value / max_v * 100.0)
        out.append(
            '<div class="bar-row">'
            f'<div class="bar-label">{_e(x.get(label_key))}</div>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{width:.2f}%"></div></div>'
            f'<div class="bar-value">{value:.1f}{suffix}</div>'
            "</div>"
        )
    out.append("</div>")
    return "".join(out)


def _source_rows_html(sources: Iterable[dict[str, Any]]) -> str:
    rows: list[str] = []
    for s in sources:
        age = "—" if s.get("age_hours") is None else f"{float(s['age_hours']):.1f}h"
        rows.append(
            "<tr>"
            f'<td><code>{_e(s.get("path"))}</code><div class="sub">{_e(s.get("role"))}</div></td>'
            f'<td>{_status_chip(str(s.get("status")))}</td>'
            f'<td>{age}</td>'
            f'<td>{_e(s.get("declared_at") or "—")}</td>'
            f'<td><code>{_e((s.get("sha256") or "—")[:12])}</code></td>'
            f'<td>{_e(s.get("reason"))}</td>'
            "</tr>"
        )
    return "".join(rows)


CSS = """
:root{--bg:#07111f;--panel:#0d1b2e;--line:#203a58;--text:#e9f1fb;--muted:#91a6bd;--cyan:#56d6ff;--green:#53e3a6;--amber:#ffc65c;--red:#ff6b7a;--violet:#b89bff}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:radial-gradient(circle at 15% -10%,#15355a 0,transparent 34%),radial-gradient(circle at 95% 0,#1d2b4d 0,transparent 30%),var(--bg);color:var(--text);font:15px/1.62 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}
a{color:var(--cyan)}code{font:12px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;color:#c6e8ff;background:#081629;padding:2px 5px;border-radius:5px;word-break:break-all}
.topbar{position:sticky;top:0;z-index:20;display:flex;gap:16px;align-items:center;justify-content:space-between;padding:12px max(20px,4vw);background:rgba(5,13,25,.9);backdrop-filter:blur(16px);border-bottom:1px solid var(--line)}
.brand{font-weight:750;letter-spacing:.04em}.brand span{color:var(--cyan)}.top-status{display:flex;gap:10px;align-items:center;flex-wrap:wrap;font-size:13px}.dot{width:10px;height:10px;border-radius:50%;background:var(--amber);box-shadow:0 0 14px currentColor}.dot.blocked{background:var(--red)}.dot.ok{background:var(--green)}
.wrap{max-width:1440px;margin:0 auto;padding:34px max(20px,4vw) 80px}h1{font-size:clamp(30px,4.5vw,58px);line-height:1.05;margin:0 0 10px;letter-spacing:-.04em}h2{font-size:24px;margin:0 0 16px;letter-spacing:-.01em}h3{font-size:18px;margin:0 0 10px}h4{margin:0;font-size:16px}p{margin:0 0 10px}
.hero{padding:24px 0 30px}.eyebrow{color:var(--cyan);text-transform:uppercase;letter-spacing:.16em;font-size:12px;font-weight:700}.headline{font-size:clamp(17px,2.1vw,24px);max-width:1050px;color:#c7d9ec;margin-top:14px}.meta{display:flex;gap:10px 22px;flex-wrap:wrap;color:var(--muted);font-size:13px;margin-top:18px}
.chip{display:inline-flex;align-items:center;padding:3px 8px;border:1px solid var(--line);border-radius:999px;font-size:11px;font-weight:750;letter-spacing:.04em;white-space:nowrap}.chip.ok{color:var(--green);border-color:#1e6e54;background:#0c2a22}.chip.warn{color:var(--amber);border-color:#725b29;background:#2a2412}.chip.bad{color:var(--red);border-color:#78333d;background:#2b1117}.chip.neutral{color:var(--muted)}
.grid{display:grid;gap:16px}.cards{grid-template-columns:repeat(6,minmax(0,1fr))}.card,.panel{background:linear-gradient(160deg,rgba(19,39,64,.96),rgba(10,24,42,.96));border:1px solid var(--line);border-radius:16px;box-shadow:0 18px 44px rgba(0,0,0,.18)}.card{padding:17px;min-height:132px;display:flex;flex-direction:column;justify-content:space-between}.card .label{color:var(--muted);font-size:12px;font-weight:700;letter-spacing:.05em}.metric{font-size:clamp(22px,2.3vw,34px);font-weight:780;letter-spacing:-.04em;margin:7px 0}.metric.small{font-size:23px}.card .sub{color:var(--muted);font-size:12px;line-height:1.45}.panel{padding:22px;margin-top:18px}.section-head{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:16px}.section-head p{color:var(--muted);margin:0;font-size:13px}
.activities{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.activity{border:1px solid var(--line);background:#09182a;border-radius:12px;padding:13px}.activity-top{display:flex;gap:8px;justify-content:space-between;align-items:center;font-weight:700}.activity p{color:#b9cadc;font-size:12.5px;margin:8px 0 0}
.two-col{display:grid;grid-template-columns:1.08fr .92fr;gap:18px}.findings{display:grid;gap:10px}.finding{border-left:3px solid var(--cyan);padding:12px 14px;background:#09182a;border-radius:0 10px 10px 0}.finding-head{display:flex;gap:10px;align-items:center}.tag{font-size:11px;font-weight:800;color:var(--violet);border:1px solid #55418b;background:#1c1533;border-radius:999px;padding:2px 7px}.finding p{color:#becfe0;font-size:13px;margin:8px 0}.evidence{font-size:11px;color:var(--muted);display:flex;gap:8px;align-items:center}
.callout{border:1px solid var(--line);border-radius:12px;padding:13px 15px;margin:12px 0;background:#09182a}.callout.warn{border-color:#6d5529;background:#201b0d}.callout p{margin:5px 0 0;color:#d8c58f;font-size:13px}
.blocker{border-bottom:1px solid var(--line);padding:10px 0}.blocker:last-child{border-bottom:0}.blocker-id{color:var(--amber);font-weight:800;font-size:13px}.blocker p{font-size:12.5px;color:#bacddc;margin:4px 0}
.conflict{border:1px solid #743642;background:#211117;border-radius:12px;padding:14px;margin-bottom:10px}.conflict-value{display:grid;grid-template-columns:1fr auto;gap:4px 12px;padding:8px 0;border-bottom:1px solid #49232b}.conflict-value b{color:var(--red)}.conflict-value small{grid-column:1/-1;color:var(--muted)}.conflict p{color:#e0b5bd;font-size:12.5px;margin:10px 0 0}
.chart-grid{display:grid;grid-template-columns:1fr 1fr;gap:20px}.bars{display:grid;gap:10px}.bar-row{display:grid;grid-template-columns:minmax(100px,1.1fr) 3fr 58px;gap:10px;align-items:center}.bar-label{font-size:12.5px;color:#c7d8e9;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.bar-track{height:9px;background:#081426;border-radius:999px;overflow:hidden}.bar-fill{height:100%;background:linear-gradient(90deg,var(--cyan),var(--violet));border-radius:999px}.bar-value{text-align:right;font:12px ui-monospace,monospace;color:var(--muted)}
.table-wrap{overflow:auto;border:1px solid var(--line);border-radius:12px}table{width:100%;border-collapse:collapse;min-width:880px}th,td{padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top;text-align:left;font-size:12.5px}th{position:sticky;top:60px;background:#0b1a2d;color:#9fb5cb;font-size:11px;letter-spacing:.05em;text-transform:uppercase}tr:last-child td{border-bottom:0}.sub{color:var(--muted);font-size:11px;margin-top:3px}
.steps{list-style:none;padding:0;margin:0;display:grid;gap:10px}.steps li{display:flex;gap:12px;align-items:flex-start;border:1px solid var(--line);background:#09182a;border-radius:11px;padding:13px}.step-num{color:var(--cyan);font:800 13px ui-monospace,monospace;min-width:26px}.muted{color:var(--muted)}ul.plain{margin:0;padding-left:20px;color:#bed0e0;font-size:13px}ul.plain li{margin:6px 0}
.footer{margin-top:30px;padding-top:18px;border-top:1px solid var(--line);color:var(--muted);font-size:12px}
@media(max-width:1100px){.cards{grid-template-columns:repeat(3,1fr)}.activities{grid-template-columns:repeat(2,1fr)}.two-col,.chart-grid{grid-template-columns:1fr}}
@media(max-width:650px){.cards,.activities{grid-template-columns:1fr}.topbar{align-items:flex-start;flex-direction:column}.wrap{padding-top:22px}.bar-row{grid-template-columns:88px 1fr 50px}}
@media print{body{background:#fff;color:#111}.topbar{position:static;background:#fff;color:#111;border-color:#ccc}.panel,.card,.activity{background:#fff;border-color:#ccc;box-shadow:none}.chip{border-color:#999}}
"""


def render_html(brief: dict[str, Any]) -> str:
    h = brief["holdings"]
    r = brief["risk"]
    p = brief["publish"]
    research = brief["research"]
    cand = brief["candidates"]
    max_name = h.get("max_name") or {}
    max_acct = h.get("max_account_name") or {}
    counts = h.get("sync_counts") or {}
    score_versions = brief.get("score_versions") or {}
    prod = score_versions.get("production") or {}
    paper = score_versions.get("paper") or {}
    legacy = score_versions.get("legacy") or {}
    v38 = score_versions.get("v38") or {}
    paper_weights = paper.get("weights") or {}
    paper_weight_text = " · ".join(
        f"{_e(name)} {_pct(float(value) * 100, 1)}" for name, value in paper_weights.items()
    ) or "权重缺失"
    paper_years = paper.get("year_excess") or {}
    paper_year_text = " · ".join(
        f"{_e(year)} {_pct(float(value) * 100, 1)}"
        for year, value in sorted(paper_years.items())
        if value is not None
    ) or "逐年数据缺失"
    status_cls = str(brief.get("status", "ATTENTION")).lower()
    cap = r.get("risk_reference_cap_pct")
    cap_text = f"{cap:.0f}%" if isinstance(cap, (int, float)) else "—"
    sectors = [{"label": x["sector"], "weight": x["weight_pct"]} for x in (h.get("sector_exposure") or [])]
    names = [{"label": f"{x.get('name')} · {x.get('code')}", "weight": round((x.get("portfolio_weight") or 0) * 100, 2)} for x in (h.get("top_names") or [])[:10]]
    promo = brief.get("factor_promotion") or {}
    promo_rows = "".join(
        (
            f'<div class="callout{" warn" if (r.get("decision") not in (None, "PASS", "ACTIVE_PRODUCTION")) else ""}">'
            f'<strong>{_e(r.get("factor_id"))} · {_e(r.get("stage"))} → {_e(r.get("decision"))}</strong>'
            f'<p>类型 {_e(r.get("candidate_type"))} · §7={_e(r.get("section7_complete"))} · '
            f'failed={_e(r.get("failed_count"))}</p></div>'
        )
        for r in (promo.get("latest_results") or [])
    )
    promo_cands = "".join(
        (
            f'<li><code>{_e(c.get("factor_id"))}</code>（{_e(c.get("candidate_type"))}）'
            f' · paper.days={_e(c.get("paper_days"))} · owner_approved={_e(c.get("owner_approved"))}'
            f' · {_e(c.get("name"))}</li>'
        )
        for c in (promo.get("candidates") or [])
    )
    if promo.get("status") == "MISSING":
        promo_body = (
            f'<div class="callout warn"><strong>晋级闸门缺失</strong>'
            f'<p>{_e("；".join(promo.get("missing") or ["无候选/无闸门产物"]))}</p></div>'
        )
    else:
        missing_line = (
            f'<p class="muted">缺口：{_e("；".join(promo.get("missing") or []))}</p>'
            if promo.get("missing") else ""
        )
        promo_body = (
            f'<div class="callout"><strong>状态 {_e(promo.get("status"))}</strong>'
            f'<p>候选 {_e(promo.get("candidate_count"))} · 闸门结果 {_e(promo.get("result_count"))}</p>'
            f'{missing_line}</div>'
            f'<ul class="plain">{promo_cands or "<li class=\"muted\">无候选 JSON</li>"}</ul>'
            f'{promo_rows or "<p class=\"muted\">尚无闸门结果。</p>"}'
        )

    dl = brief.get("discovery_loop") or {}
    disc = dl.get("disc") or {}
    verify = dl.get("verify") or {}
    shadow = dl.get("shadow") or {}
    budget = dl.get("budget") or {}
    disc_missing_line = (
        f'<p class="muted">缺口：{_e("；".join(dl.get("missing") or []))}</p>'
        if dl.get("missing") else ""
    )
    disc_loop_html = (
        f'<div class="callout{" warn" if dl.get("status") != "READY" else ""}">'
        f'<strong>状态 {_e(dl.get("status") or "MISSING")}</strong>'
        f'<p>8f → 8fv → 8g → 8e → 8c；影子步骤 fail-open，不阻断主链。</p></div>'
        '<ul class="plain">'
        f'<li><b>8f 发现</b>：run_date {_e(_dash(disc.get("run_date")))} · status {_e(_dash(disc.get("status")))} · '
        f'cells ok/fail/registered {_e(_dash(disc.get("ok")))}/{_e(_dash(disc.get("fail")))}/{_e(_dash(disc.get("registered")))} · '
        f'源 <code>{_e(_dash(disc.get("source")))}</code></li>'
        f'<li><b>8fv 验证</b>：PROMOTE {_e(_dash(verify.get("n_promote")))} · '
        f'HOLD_SMALL_POOL {_e(_dash(verify.get("n_hold_small_pool")))} · REJECT {_e(_dash(verify.get("n_reject")))} · '
        f'输入 {_e(_dash(verify.get("n_in")))} · run_at {_e(_dash(verify.get("run_at")))} · '
        f'源 <code>{_e(_dash(verify.get("source")))}</code></li>'
        f'<li><b>8g 影子</b>：arms {_e(_dash(shadow.get("arm_count")))} · '
        f'days(min/max) {_e(_dash(shadow.get("min_days")))}/{_e(_dash(shadow.get("max_days")))} · '
        f'daily_rows {_e(_dash(shadow.get("daily_rows")))} · '
        f'源 <code>{_e(_dash(shadow.get("source")))}</code></li>'
        f'<li><b>预算</b>：{_e(_dash(budget.get("tests_consumed")))}/{_e(_dash(budget.get("max_tests")))} · '
        f'剩余 {_e(_dash(budget.get("remaining")))} · 使用率 {_e(_pct(budget.get("pct_used")))} · '
        f'nights {_e(_dash(budget.get("nights_run")))} · '
        f'源 <code>{_e(_dash(budget.get("source")))}</code></li>'
        f'<li><b>边界</b>：{_e(dl.get("owner_approval_reminder") or "owner_approval.approved 仍为 false。")}</li>'
        '</ul>'
        f'{disc_missing_line}'
    )

    activity_html = "".join(
        f'<div class="activity"><div class="activity-top"><span>{_e(a["label"])}</span>{_status_chip(a["status"])}</div>'
        f'<p>{_e(a["detail"])}</p></div>' for a in brief["system_activity"]
    )
    findings_html = "".join(
        f'<article class="finding"><div class="finding-head"><span class="tag">{_e(f.get("category"))}</span>'
        f'<h4>{_e(f.get("title"))}</h4></div><p>{_e(f.get("detail"))}</p>'
        f'<div class="evidence">{_e(f.get("source"))} · {_status_chip(f.get("source_status"))}</div></article>'
        for f in (research.get("findings") or [])
    ) or '<p class="muted">没有可读取的研究结论产物。</p>'
    blockers_html = "".join(
        f'<div class="blocker"><div class="blocker-id">{_e(b.get("id"))}</div>'
        f'<p><strong>影响：</strong>{_e(b.get("effect"))}</p>'
        f'<p><strong>解除：</strong>{_e(b.get("unblock"))}</p></div>' for b in (research.get("blockers") or [])
    ) or '<p class="muted">研究侧未登记阻塞项。</p>'
    conflicts_html = "".join(
        f'<div class="conflict"><strong>{_e(c.get("topic"))}</strong>'
        + "".join(
            f'<div class="conflict-value"><span>{_e(v.get("label"))}</span><b>{_e(v.get("value"))}</b>'
            f'<small>{_e(v.get("source"))}</small></div>' for v in (c.get("values") or [])
        )
        + f'<p>{_e(c.get("note"))}</p></div>' for c in (brief.get("conflicts") or [])
    ) or '<p class="muted">未检出研究产物冲突。</p>'
    steps_html = "".join(
        f'<li><span class="step-num">{i:02d}</span><span>{_e(step)}</span></li>'
        for i, step in enumerate(brief.get("next_steps") or [], start=1)
    )
    sources_html = _source_rows_html(brief["sources"])
    stale_digest_notice = ""
    if (research.get("stale_digest") or {}).get("status") == "STALE":
        stale_digest_notice = (
            '<div class="callout warn"><strong>陈旧摘要已隔离</strong>'
            f'<p><code>pmt_digest_latest.json</code> 生成于 {_e(research["stale_digest"].get("generated_at"))}，'
            "不得当作今日研究结论。</p></div>"
        )
    sanity_warn = "".join(
        f'<li><b>{_e(i.get("id"))}</b> {_e(i.get("title"))}：{_e(i.get("detail"))}</li>'
        for i in (brief["sanity"].get("warnings") or [])
    ) or "<li>无 WARN。</li>"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>北极星 PMT · 每日驾驶舱 · {_e(brief['as_of'])}</title>
<style>{CSS}</style>
</head>
<body>
<header class="topbar">
  <div class="brand">北极星 <span>PMT</span> · DAILY BRIEF</div>
  <div class="top-status">
    <span class="dot {status_cls}"></span><strong>{_e(brief['status'])}</strong>
    <span>数据日 {_e(brief['as_of'])}</span><span>生成 {_e(brief['generated_at'])}</span>
    <span>强制交易：<b>无</b></span>
  </div>
</header>
<main class="wrap">
  <section class="hero">
    <div class="eyebrow">Independent audit · daily command view</div>
    <h1>今天系统做了什么，<br>研究出了什么？</h1>
    <p class="headline">{_e(brief['headline'])}</p>
    <div class="meta"><span>状态：<b>{_e(brief['status_label'])}</b></span><span>满仓偏好：<b>是</b></span><span>自动下单：<b>否</b></span><span>来源：{brief['source_summary']['fresh']} FRESH / {brief['source_summary']['stale']} STALE / {brief['source_summary']['missing']} MISSING</span></div>
  </section>
  <section class="grid cards" aria-label="关键指标">
    <div class="card"><div class="label">三边持仓</div><div class="metric small">{_e(h.get('sync_status'))}</div><div class="sub">dual {counts.get('dual')} · PMT {counts.get('pmt')} · TickFlow {counts.get('tickflow')}</div></div>
    <div class="card"><div class="label">组合 gross</div><div class="metric">{_pct(h.get('gross_pct'))}</div><div class="sub">{_e(h.get('gross_source'))} 权威 · 现金 {_pct(h.get('cash_pct'))} · 目标 {_pct(h.get('target_gross_pct'))}</div></div>
    <div class="card"><div class="label">最大单票 · 全局</div><div class="metric small">{_pct((max_name.get('portfolio_weight') or 0)*100)}</div><div class="sub">{_e(max_name.get('name'))} · 账户内市值占比 {_pct((max_acct.get('weight') or 0)*100)}（{_e(max_acct.get('name'))}）</div></div>
    <div class="card"><div class="label">市场风险</div><div class="metric small">{_e(r.get('level') or '—')}</div><div class="sub">上涨占比 {_pct(r.get('up_ratio_pct'))} · 参考上限 {cap_text}（仅新增仓）</div></div>
    <div class="card"><div class="label">最新发布</div><div class="metric small">{_e(p.get('status'))}</div><div class="sub">as_of {_e(p.get('as_of'))} · 当日匹配：{_e(p.get('is_current_asof'))}</div></div>
    <div class="card"><div class="label">研究已验证结论</div><div class="metric">{len(research.get('verified_conclusions') or [])}</div><div class="sub">{_e(research.get('answered_open'))} · 探索性 ≠ 可上线</div></div>
  </section>
  <section class="panel">
    <div class="section-head"><div><h2>评分版本与生产状态</h2><p>生产、验证窗、legacy 回退和 paper 候选分开显示；v4.0 已上线，不等于验证窗已经跑满。</p></div></div>
    <div class="two-col">
      <div class="callout"><strong>生产：{_e(prod.get('version') or 'v4.0')} · {_e(prod.get('status') or 'PRODUCTION_PRIMARY')}</strong><p>主分列 <code>{_e(prod.get('primary_column') or 'score_v4')}</code>；v3.7 legacy 保留在 <code>score_v3</code> / <code>score_v3_legacy</code>。回滚 <code>{_e(prod.get('rollback_env') or 'POLARIS_PRIMARY_V4=0')}</code>。</p></div>
      <div class="callout warn"><strong>生产验证窗：v4.0 · {_e(paper.get('status') or 'VALIDATION_WINDOW')}</strong><p>{_e((paper.get('paper_progress') or {}).get('days', 0))}/{_e((paper.get('paper_progress') or {}).get('required', 20))} 个推荐日 · 季度重估 · purge {_e(paper.get('purge_days') or '—')} 天 · 权重有效期至 {_e(paper.get('valid_until') or '—')}</p></div>
    </div>
    <div class="callout">
      <strong>v4.0 当前证据</strong>
      <p>Top{_e(paper.get('top_n') or '—')} / {_e(paper.get('rebalance_days') or '—')} 日 / 20bp · 净超额 {_pct((paper.get('net_excess_return') or 0) * 100)} · Sharpe {_e(paper.get('net_sharpe') if paper.get('net_sharpe') is not None else '—')} · 最大回撤 {_pct((paper.get('net_max_drawdown') or 0) * 100)}</p>
      <p>{paper_year_text}</p>
      <p>四年全正：<b>{_e(paper.get('all_years_positive'))}</b> · 生产授权：<b>{_e(paper.get('promotion') or 'owner_authorized_cutover_20261101')}</b></p>
      <p>验证窗：<b>{_e((paper.get('paper_progress') or {}).get('days', 0))}/{_e((paper.get('paper_progress') or {}).get('required', 20))}</b> 日 · 状态 {_e((paper.get('paper_progress') or {}).get('status') or 'collecting')} · 回滚监测中</p>
      <p style="font-size:12px;color:var(--muted)">{paper_weight_text}</p>
      <p><b>Legacy</b> v3.7 · <code>{_e(legacy.get('status') or 'LEGACY_FALLBACK')}</code> · <code>{_e(legacy.get('score_column') or 'score_v3')}</code>　<b>Paper only</b> v3.8 · <code>{_e(v38.get('status') or 'PAPER_ONLY')}</code> · {_e((v38.get('paper_progress') or {}).get('days', 0))}/{_e((v38.get('paper_progress') or {}).get('required', 20))} 日</p>
    </div>
  </section>
  <section class="panel">
    
    <div class="callout" id="panel-freshness"><strong>控制面 · panel_freshness_check</strong>
      {(brief.get("panel_freshness") or {}).get("detail") or "无结果"} · status={(brief.get("panel_freshness") or {}).get("status")}
    </div>

    <div class="section-head"><div><h2>晋级闸门</h2><p>只读汇总 research/candidates 与 output/factor_promotion；组合候选未过 §7 不得 production PASS。</p></div></div>
    {promo_body}
  </section>
  <section class="panel">
    <div class="section-head"><div><h2>发现环 8f/8fv/8g</h2><p>发现 → 验证晋级观察池 → 影子累 paper.days；approved 仍为 false。</p></div></div>
    {disc_loop_html}
  </section>
  <section class="panel">
    <div class="section-head"><div><h2>今日系统做了什么</h2><p>每一步都对应可检查的产物；不是“应该跑了”，而是“文件与内容时间都支持它跑过”。</p></div></div>
    <div class="activities">{activity_html}</div>
  </section>
  <div class="two-col">
    <section class="panel">
      <div class="section-head"><div><h2>研究出了什么</h2><p>按证据等级分层；没有 verified 结论就不进入权重。</p></div></div>
      <div class="findings">{findings_html}</div>
      {stale_digest_notice}
    </section>
    <section class="panel">
      <div class="section-head"><div><h2>卡在哪</h2><p>研究阻塞、产物冲突与自检告警并列，不做静默合并。</p></div></div>
      {blockers_html}
      <h3 style="margin-top:18px">研究产物冲突</h3>
      {conflicts_html}
      <h3 style="margin-top:18px">自检告警</h3>
      <ul class="plain">{sanity_warn}</ul>
    </section>
  </div>
  <section class="panel">
    <div class="section-head"><div><h2>持仓结构</h2><p>全局权重用于组合判断；账户内权重用于识别单一账户的集中风险，两者不可混用。</p></div></div>
    <div class="chart-grid">
      <div><h3>板块暴露</h3>{_bar_rows(sectors, 'label', 'weight')}</div>
      <div><h3>全局前 10 单票</h3>{_bar_rows(names, 'label', 'weight')}</div>
    </div>
  </section>
  <section class="panel">
    <div class="section-head"><div><h2>候选与风控口径</h2><p>“0 候选”必须回答是主动关闸还是链路坏了。</p></div></div>
    <div class="callout {'warn' if cand.get('state') != 'OPEN' else ''}">
      <strong>候选状态：{_e(cand.get('state'))}</strong>
      <p>{_e(cand.get('reason'))} ｜ 风险级别 {_e(cand.get('risk_level'))} ｜ Top10 行数 {_e(cand.get('rows'))}</p>
    </div>
    <div class="callout warn"><strong>执行偏好：满仓 ≠ 违规</strong><p>市场风险上限只约束新增仓与集中度复核；系统不自动降仓、不自动卖出、不修改股数/成本/账户。卖出仍需逐笔确认并经过手数闸门。</p></div>
  </section>
  <section class="panel">
    <div class="section-head"><div><h2>数据证据</h2><p>文件年龄与内容时间同时检查；mtime 新但内容旧，仍判 STALE。</p></div></div>
    <div class="table-wrap"><table><thead><tr><th>来源</th><th>状态</th><th>文件年龄</th><th>内容时间</th><th>SHA256</th><th>判定说明</th></tr></thead><tbody>{sources_html}</tbody></table></div>
  </section>
  <section class="panel">
    <div class="section-head"><div><h2>下一步</h2><p>由确定性规则生成；只列检查/修复动作，不写买卖指令。</p></div></div>
    <ol class="steps">{steps_html}</ol>
  </section>
  <div class="footer">只读驾驶舱 · 不构成投资建议 · 不产生交易指令 · 数据源冲突与陈旧状态必须人工复核</div>
</main>
</body>
</html>
"""


def write_outputs(brief: dict[str, Any], out_dir: Path = OUT_DIR) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    asof = brief["as_of"]
    html_text = render_html(brief)
    paths = {
        "json": out_dir / f"{asof}.json",
        "md": out_dir / f"{asof}.md",
        "html": out_dir / "latest.html",
        "dated_html": out_dir / f"{asof}.html",
    }
    payloads = {
        "json": json.dumps(brief, ensure_ascii=False, indent=2) + "\n",
        "md": render_markdown(brief),
        "html": html_text,
        "dated_html": html_text,
    }
    for key, path in paths.items():
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(payloads[key], encoding="utf-8")
        tmp.replace(path)
    return paths


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="北极星每日驾驶舱（只读）")
    ap.add_argument("--as-of", default=None, help="数据日 YYYYMMDD / YYYY-MM-DD（默认取 input_data 最新日）")
    ap.add_argument("--now", default=None, help="测试用：固定生成时刻（ISO8601）")
    ap.add_argument("--out-dir", default=str(OUT_DIR), help="输出目录")
    args = ap.parse_args(argv)
    try:
        asof = _norm_asof(args.as_of or _auto_asof())
        brief = build_brief(asof=asof, now=_now(args.now))
        paths = write_outputs(brief, Path(args.out_dir))
    except Exception as exc:
        print(f"✗ 驾驶舱生成失败：{type(exc).__name__}: {exc}")
        return 1
    print(f"✓ {brief['status']} · {brief['status_label']}")
    print(f"  {brief['headline']}")
    for label, path in paths.items():
        print(f"  {label}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
