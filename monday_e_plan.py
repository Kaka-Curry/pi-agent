# -*- coding: utf-8 -*-
"""周一 EXECUTION_E 执行源（不写回主分 score_v4）。

把「生产发出 / 复盘 C 表 / 逐票诊断」收成一份计划：
  output/monday_e_plan.json  — r7 / 现场脚本 / 复盘 C 表共用
  data/monday_e_overrides.json — 本周逐票诊断（人手确认后才改）
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from execution_abc import abc_is_live, contract_payload
from monday_b_fill import apply_chase_veto, fill_b_opens
from candidate_score_table import _f, _pct, merge_scoreboard_cols, setup_flag
from phase_label import lens_signal_date, phase_zh
from scoring_config import PRIMARY_SCORE_COL, V3_SCORE_COL

ROOT = Path(__file__).resolve().parent
TOP10_PATH = ROOT / "output" / "signal_demo_top10.csv"
ALL_PATH = ROOT / "output" / "signal_demo_all.csv"
HOLD_PATH = ROOT / "data" / "dual_account_holdings.json"
OVERRIDES_PATH = ROOT / "data" / "monday_e_overrides.json"
OUT_JSON = ROOT / "output" / "monday_e_plan.json"
OUT_MD = ROOT / "output" / "monday_e_plan.md"


def _yyyymmdd(s: str | None) -> str:
    if not s:
        return datetime.now().strftime("%Y%m%d")
    return str(s).replace("-", "")[:8]


def _as_ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(_yyyymmdd(s))


def is_monday_e_window(asof: str) -> bool:
    """周五收盘计划、或周一当天，都算 E 窗。"""
    d = _as_ts(asof)
    return int(d.weekday()) in (0, 4)


def overtrade_blocks_monday_e(*, n_fill_days: int, asof: str) -> bool:
    """周中过密否决挡周中新开；不挡周一 E 弹性换。"""
    if n_fill_days < 2:
        return False
    return not is_monday_e_window(asof)


def cost_stop_hit(*, cost: float, last: float, threshold: float = -0.10) -> bool:
    if cost <= 0 or last <= 0:
        return False
    return (last / cost - 1.0) <= threshold


def is_limit_up(ts_code: str, pct_chg: float) -> bool:
    code = str(ts_code)
    cap = 0.20 if code.startswith(("300", "301", "688")) else 0.10
    return float(pct_chg) >= cap - 1e-6


def production_emit_codes(rows: list[dict[str, Any]] | pd.DataFrame) -> list[str]:
    if isinstance(rows, pd.DataFrame):
        if rows.empty or "ts_code" not in rows.columns:
            return []
        return [str(c) for c in rows["ts_code"].tolist()]
    return [str(r.get("ts_code") or "").strip() for r in rows if r.get("ts_code")]


def planned_new_open_codes(books: dict[str, Any]) -> list[str]:
    seen: list[str] = []
    for book in ("aggressive", "stable"):
        for row in (books.get(book) or {}).get("open") or []:
            code = str(row.get("ts_code") or "").strip()
            if code and code not in seen:
                seen.append(code)
    return seen


def load_production_emit(path: Path | None = None) -> pd.DataFrame:
    p = path or TOP10_PATH
    if not p.is_file():
        return pd.DataFrame()
    df = pd.read_csv(p)
    if df.empty or "ts_code" not in df.columns:
        return pd.DataFrame()
    df["ts_code"] = df["ts_code"].astype(str)
    return df


def load_overrides(path: Path | None = None) -> dict[str, Any]:
    p = path or OVERRIDES_PATH
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


# ============================================================ do_not_open 分来源
# 背景（2026-09-15）：`overrides.do_not_open` 是一份**扁平代码表**，但它其实混了
# **四种语义完全不同**的东西：
#   ① 永久禁令（note 明文「禁买回宏和/巨石」）
#   ② 账户规则（note「稳健禁 688」）—— 本意只作用于稳健账户
#   ③ 本周期卖出票（同份 overrides 的 `sell`）—— 只在本换仓周期内别买回
#   ④ 主动判断（note「摩尔 AVOID」）
# 下游 `feedback/prewave_setup_buys.py` 拿它做**买入否决**，但否决理由对消费方
# 是不可见的（只看到 "do_not_open" 一个字符串）。⇒ 把来源标出来，让人（和机器）
# 能分辨「永久不许」与「这周先别」，也才能发现扁平表表达不了的账户级规则。
#
# ★ 只加字段、**不改行为**：`do_not_open` 本身一字不动。
SCOPE_OVERRIDES_PATH = ROOT / "data" / "do_not_open_scope.json"


def _code_names() -> dict[str, str]:
    """代码 → 名称（取自全池榜）。取不到就返回空并出声，**不猜**。"""
    for p in (ALL_PATH, TOP10_PATH):
        if not p.is_file():
            continue
        try:
            df = pd.read_csv(p)
        except (OSError, pd.errors.ParserError) as exc:
            print(f"⚠️ [SILENT-FAIL] 读不动 {p.name}：{type(exc).__name__}: {exc}")
            continue
        if {"ts_code", "name"} <= set(df.columns):
            return {str(a): str(b) for a, b in zip(df["ts_code"], df["name"])}
    print("⚠️ [SILENT-FAIL] 找不到 code→name 来源（signal_demo_all/top10.csv）"
          " ⇒ note 里的简称无法匹配，相关条目会落入 unclassified")
    return {}


def _prev_overrides_codes(cur_asof: str) -> set[str]:
    """上一版 overrides 的 do_not_open（识别「跨周期残留」）。"""
    best_asof, best_codes = "", set()
    for p in sorted(ROOT.glob("data/monday_e_overrides_*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"⚠️ [SILENT-FAIL] 读不动 {p.name}：{type(exc).__name__}: {exc}")
            continue
        a = _yyyymmdd(str(d.get("asof") or ""))
        if a and a < cur_asof and a > best_asof:
            best_asof = a
            best_codes = {str(c) for c in (d.get("do_not_open") or [])}
    return best_codes


def _short_forms(name: str) -> set[str]:
    """从真实证券名派生简称。**不要按「和」拆分** —— 「宏和科技」的简称是「宏和」，
    按「和」切会把 token 切成 1 个字的「宏」而被长度下限丢掉（本模块首版即踩此坑）。"""
    import re

    n = re.sub(r"[-－].*$", "", str(name or "")).strip()
    forms = {n} if len(n) >= 2 else set()
    for suf in ("科技", "股份", "集团", "电子", "光电", "材料", "通信", "网络", "智能",
                "生物", "医药", "控股", "实业", "装备", "半导体", "微电子"):
        if n.endswith(suf) and len(n) - len(suf) >= 2:
            forms.add(n[: -len(suf)])
    for pre in ("中国",):
        if n.startswith(pre) and len(n) - len(pre) >= 2:
            forms.add(n[len(pre):])
    return {f for f in forms if len(f) >= 2}


def _match_short_names(tokens: list[str], names: dict[str, str]) -> dict[str, str]:
    """把 note 里的简称（宏和 / 巨石 / 摩尔）匹配到 ts_code。返回 {code: 命中的简称}。

    匹配方向是「**池内名称的简称落在 note 片段里**」，而非「把 note 片段切开逐个比对」——
    后者会在公司名含分隔字时失效（「宏和科技」会被「和」字切碎）。

    且必须**双向**：note 写「摩尔」而全名是「摩尔线程」，只看 `f in blob` 会漏
    （本模块第二版踩此坑）。
    """
    blob = "".join(str(t) for t in tokens).strip()
    if not blob:
        return {}
    hits: dict[str, str] = {}
    for code, name in names.items():
        for f in _short_forms(name):
            if f in blob or blob in f:
                hits[code] = f
                break
    return hits


def classify_do_not_open(
    codes: list[str],
    *,
    asof: str = "",
    note: str = "",
    sell_codes: set[str] | None = None,
    names: dict[str, str] | None = None,
    prev_codes: set[str] | None = None,
    chase_codes: set[str] | None = None,
) -> dict[str, dict]:
    """给每条禁开打 scope tag。返回 {code: {"scopes": [...], "reasons": [...], "source": ...}}。"""
    import re

    names = names if names is not None else _code_names()
    sell_codes = sell_codes or set()
    prev_codes = prev_codes or set()
    chase_codes = chase_codes or set()

    # note 片段整体交给简称匹配（不预先按标点切，避免切碎名称）
    never: dict[str, str] = {}
    for seg in re.findall(r"禁买回([^。；;]*)", note or ""):
        never.update(_match_short_names([seg], names))
    avoid: dict[str, str] = {}
    for seg in re.findall(r"([^\s。；;，,]{2,8})\s*(?:AVOID|避免)", note or ""):
        avoid.update(_match_short_names([seg], names))
    acct_rules: list[tuple[str, str]] = re.findall(r"(稳健|进取)\s*禁\s*(\d{3})", note or "")

    out: dict[str, dict] = {}
    for c in codes:
        c = str(c)
        scopes: list[str] = []
        reasons: list[str] = []
        if c in never:
            scopes.append("never_rebuy")
            reasons.append(f'note 明文「禁买回{never[c]}」⇒ 永久不许买回')
        if c in avoid:
            scopes.append("avoid")
            reasons.append(f'note 明文「{avoid[c]} AVOID」')
        if c in sell_codes:
            scopes.append("this_cycle")
            reasons.append("同份 overrides 的 sell 列表里 ⇒ 本换仓周期内不买回")
        for acct, pre in acct_rules:
            if c.startswith(pre):
                scopes.append("account_rule")
                reasons.append(f"note「{acct}禁 {pre}」⇒ 本意只禁{acct}账户，"
                               f"⚠️ 但本表无账户维度 ⇒ 现状是**全局禁**，与 note 意图不符")
        if c in prev_codes:
            scopes.append("carried_over")
            reasons.append("上一版 overrides 也有它 ⇒ 跨周期残留，需人工确认是否仍有效")
        if c in chase_codes:
            scopes.append("chase_veto")
            reasons.append("v3_lead_chase 命中 ⇒ 当前信号日追涨禁开（非人工永久禁令）")
        if not scopes:
            scopes.append("unclassified")
            reasons.append("无任何可追溯依据（note 未提、非同期卖出、非账户规则、非上一版残留）")
        out[c] = {"scopes": scopes, "reasons": reasons, "source": "auto"}
    return out


def apply_manual_scopes(detail: dict[str, dict], path: Path | None = None) -> dict[str, dict]:
    """人工例外覆盖（`data/do_not_open_scope.json`）。人工只写**分类不对的那几条**。"""
    p = path or SCOPE_OVERRIDES_PATH
    if not p.is_file():
        return detail
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"⚠️ [SILENT-FAIL] 读不动 {p.name}：{type(exc).__name__}: {exc} ⇒ 忽略人工例外")
        return detail
    manual = raw.get("scopes") or {}
    unknown = [c for c in manual if c not in detail]
    if unknown:
        print(f"⚠️ [SILENT-FAIL] {p.name} 里的 {unknown} 不在本次 do_not_open 名单中 ⇒ 已失效的例外，建议清理")
    for code, scopes in manual.items():
        if code in detail:
            detail[code] = {
                "scopes": list(scopes),
                "reasons": [f"人工指定（{p.name}）"] + detail[code]["reasons"],
                "source": "manual",
            }
    return detail


def load_held_codes(path: Path | None = None) -> set[str]:
    p = path or HOLD_PATH
    if not p.is_file():
        return set()
    raw = json.loads(p.read_text(encoding="utf-8"))
    codes: set[str] = set()
    for book in ("aggressive", "stable"):
        for row in (raw.get(book) or {}).get("holdings") or []:
            if row.get("ts_code") and int(row.get("shares") or 0) > 0:
                codes.add(str(row["ts_code"]))
    return codes


def load_setup_flags(
    asof: str,
    path: Path | None = None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """从 signal_demo_all 取追涨码与缩量/浪前候选。缺列或缺日则空。"""
    p = path or ALL_PATH
    want = _yyyymmdd(asof)
    if not p.is_file() or not want:
        return [], []
    df = pd.read_csv(p)
    if df.empty or "ts_code" not in df.columns or "trade_date" not in df.columns:
        return [], []
    df["ts_code"] = df["ts_code"].astype(str)
    df["_d"] = pd.to_datetime(df["trade_date"]).dt.strftime("%Y%m%d")
    d = df[df["_d"] == want].copy()
    if d.empty:
        return [], []
    chase: list[str] = []
    if "v3_lead_chase" in d.columns:
        chase = (
            d.loc[d["v3_lead_chase"].astype(bool), "ts_code"].astype(str).tolist()
        )
    cands: list[dict[str, Any]] = []
    for _, r in d.iterrows():
        hard = bool(r["v3_prewave_hard"]) if "v3_prewave_hard" in d.columns and pd.notna(r.get("v3_prewave_hard")) else False
        lead = bool(r["v3_lead_setup"]) if "v3_lead_setup" in d.columns and pd.notna(r.get("v3_lead_setup")) else False
        pre = bool(r["v3_prewave_setup"]) if "v3_prewave_setup" in d.columns and pd.notna(r.get("v3_prewave_setup")) else False
        if not (hard or lead or pre):
            continue
        kind = "hard" if hard else ("lead" if lead else "prewave")
        score = None
        if PRIMARY_SCORE_COL in d.columns and pd.notna(r.get(PRIMARY_SCORE_COL)):
            score = float(r[PRIMARY_SCORE_COL])
        cands.append({
            "ts_code": str(r["ts_code"]),
            "name": str(r.get("name") or ""),
            "kind": kind,
            "score": score or 0.0,
        })
    return chase, cands


def build_plan(
    *,
    asof: str | None = None,
    emit: pd.DataFrame | None = None,
    overrides: dict[str, Any] | None = None,
    chase_codes: list[str] | set[str] | None = None,
    b_candidates: list[dict[str, Any]] | None = None,
    held_codes: set[str] | None = None,
    selection_mode: str = "legacy",
    monthly_screen: dict[str, Any] | None = None,
) -> dict[str, Any]:
    emit_df = emit if emit is not None else load_production_emit()
    ov = overrides if overrides is not None else load_overrides()
    asof_s = _yyyymmdd(asof or ov.get("asof") or (
        str(emit_df["trade_date"].iloc[0]) if not emit_df.empty and "trade_date" in emit_df.columns else None
    ))
    emit_rows = []
    if not emit_df.empty:
        extra_src = pd.DataFrame()
        if ALL_PATH.is_file():
            all_df = pd.read_csv(ALL_PATH)
            if not all_df.empty and "trade_date" in all_df.columns:
                all_df["_d"] = pd.to_datetime(all_df["trade_date"]).dt.strftime("%Y%m%d")
                extra_src = all_df[all_df["_d"] == asof_s]
        merged_emit = merge_scoreboard_cols(emit_df, extra_src) if not extra_src.empty else emit_df
        for _, r in merged_emit.iterrows():
            emit_rows.append({
                "ts_code": str(r["ts_code"]),
                "name": str(r.get("name") or ""),
                "score_v4": float(r[PRIMARY_SCORE_COL]) if PRIMARY_SCORE_COL in merged_emit.columns and pd.notna(r.get(PRIMARY_SCORE_COL)) else None,
                "score_v3": float(r[V3_SCORE_COL]) if V3_SCORE_COL in merged_emit.columns and pd.notna(r.get(V3_SCORE_COL)) else None,
                "close": float(r["close"]) if "close" in merged_emit.columns and pd.notna(r.get("close")) else None,
                "ret_1d": float(r["ret_1d"]) if "ret_1d" in merged_emit.columns and pd.notna(r.get("ret_1d")) else None,
                "ml_rank": float(r["ml_rank"]) if "ml_rank" in merged_emit.columns and pd.notna(r.get("ml_rank")) else None,
                "final_score": float(r["final_score"]) if "final_score" in merged_emit.columns and pd.notna(r.get("final_score")) else None,
                "flag": setup_flag(r),
            })
    books = {
        "aggressive": json.loads(json.dumps(ov.get("aggressive") or {})),
        "stable": json.loads(json.dumps(ov.get("stable") or {})),
    }
    exec_s = _yyyymmdd(str(ov.get("exec_date") or asof_s))
    b_live = abc_is_live(exec_s)
    abc = contract_payload(asof_s)
    # ★★ 2026-09-15 修：过期计划回放**必须显式可见**。
    #   病：`data/monday_e_overrides.json` 是 9/11 写给 9/14 的（asof=20260911 / exec_date=20260914），
    #   9/14 已执行完毕；但本文件每天都把它的 `planned` / `do_not_open` 原样搬进新产物，
    #   再盖上**当天**的 `asof` ⇒ 产物看起来是新的、内容其实是旧的。
    #   实测：9/15 的 `monday_e_plan.json` asof=20260915，planned.open 仍是 9/14 那四只买单
    #   （三环/致尚/鹏鼎/巨石），do_not_open 也原样重放；`prewave_setup_buys.py` 当天
    #   正拿这份清单做「已在周一计划 / 禁开」的否决 ⇒ **否决依据是过期计划**。
    #   故意**不改行为**（周一流程照常），只把来源戳出来 + 出声告警，让消费方能分辨。
    ov_asof = _yyyymmdd(str(ov.get("asof") or ""))
    ov_stale = bool(ov_asof) and ov_asof != asof_s
    if ov_stale:
        print(f"⚠️ [STALE-OVERRIDES] data/monday_e_overrides.json 的 asof={ov_asof} ≠ 本次 {asof_s} "
              f"⇒ 下面的 planned / do_not_open / exec_date 全都是 **{ov_asof} 那版计划**，"
              f"不是为 {asof_s} 生成的。消费前必须人工确认是否仍适用。")
    plan = {
        "asof": asof_s,
        "override_asof": ov_asof or None,
        "override_is_stale": ov_stale,
        "exec_date": str(ov.get("exec_date") or ""),
        "window": "14:30-14:50",
        "writes_main_chain": False,
        "source": "EXECUTION_E + per-name overrides",
        "abc": abc,
        "production_emit": emit_rows,
        "planned": books,
        "planned_new_opens": planned_new_open_codes(books),
        "do_not_open": [str(c) for c in (ov.get("do_not_open") or [])],
        "do_not_open_from_stale_overrides": ov_stale,
        "live_gates": [
            "r7_at_1430",
            "limit_up_no_substitute",
            "changfei_cost_minus_10",
            "v3_lead_chase_veto",
        ],
        "note": (
            "生产发出是候选池。执行只认 planned.open。"
            "追涨旗硬否决。9/14 起缩量回踩/浪前未持有自动进 B（每本账最多 2），升势放量/全A不进。"
            "周中过密否决不挡周一 E。闸门新建暂停在 E 窗让位给现金地板内的一手换股。"
            + ("" if abc.get("abc_is_live") else " A/B/C 袖仓 9/14 才 live，本周买卖仍只认本计划。")
        ),
    }
    plan = apply_chase_veto(plan, chase_codes or [])
    plan = fill_b_opens(
        plan,
        b_candidates or [],
        live=b_live,
        held=held_codes or set(),
    )
    # ★ 2026-09-15：把「发出 ∩ 禁开」的重叠**显式标出来**。
    #   `production_emit` 是候选池、`do_not_open` 是人工 + 追涨禁开名单，两者语义本就不同；
    #   但同一只票同时出现在两边时读者极易误读（实测 9/15：Top10 里 **4 只**命中 do_not_open
    #   —— 宏和科技 / 东材科技 / 东威科技 / 摩尔线程-U）。
    #   下游 `feedback/prewave_setup_buys.py` 正是拿 `do_not_open` 做买入否决
    #   （`return False, "do_not_open"`）⇒ 标出来才能让「它为什么被否」一眼可见。
    #   ⚠️ 注意：`do_not_open` 当前**整份来自 `data/monday_e_overrides.json`**（见上，
    #   asof=20260911、9/14 已执行）⇒ 这些否决的理由可能早就不成立了。
    _dno = {str(c) for c in (plan.get("do_not_open") or [])}
    for _row in plan.get("production_emit") or []:
        _row["in_do_not_open"] = str(_row.get("ts_code")) in _dno
    plan["production_emit_in_do_not_open"] = [
        r["ts_code"] for r in (plan.get("production_emit") or []) if r.get("in_do_not_open")
    ]
    # ★ 2026-09-15：`do_not_open` 来源自动分类（见 classify_do_not_open 处的说明）。
    #   只加字段不改行为；分类不出结论的**不猜**，如实落 unclassified 并出声。
    _sell = {str(r.get("ts_code")) for b in ("aggressive", "stable")
             for r in (books.get(b) or {}).get("sell") or [] if r.get("ts_code")}
    _detail = classify_do_not_open(
        sorted(_dno),
        asof=asof_s,
        note=str(ov.get("note") or ""),
        sell_codes=_sell,
        prev_codes=_prev_overrides_codes(asof_s),
        chase_codes={str(c) for c in (plan.get("chase_veto") or [])},
    )
    _detail = apply_manual_scopes(_detail)
    plan["do_not_open_detail"] = _detail
    _uncls = [c for c, d in _detail.items() if d.get("scopes") == ["unclassified"]]
    plan["do_not_open_unclassified"] = sorted(_uncls)
    if _uncls:
        print(f"⚠️ [DNO-UNCLASSIFIED] do_not_open 里 {len(_uncls)}/{len(_detail)} 条没有任何可追溯依据"
              f"（{', '.join(sorted(_uncls))}）⇒ 无法判断「永久禁」还是「本周期禁」，"
              f"本次仍按禁开处理（保守）。建议在 data/do_not_open_scope.json 里人工指定。")
    # ★ 2026-09-15：陈旧计划自动默认开关（登记表 D003，默认 off = 现状行为）。
    #   开关从 **JSON 读**而非写死在代码里 ⇒ 授权后无需改码即可生效，且状态可见。
    _flags = {}
    _state_p = ROOT / "data" / "auto_defaults_state.json"
    if _state_p.is_file():
        try:
            _raw = json.loads(_state_p.read_text(encoding="utf-8"))
            _flags = _raw.get("flags") if isinstance(_raw, dict) and "flags" in _raw else _raw
            _flags = _flags if isinstance(_flags, dict) else {}
        except (OSError, json.JSONDecodeError) as exc:
            print(f"⚠️ [SILENT-FAIL] 读不动 {_state_p.name}：{type(exc).__name__}: {exc} ⇒ 按全 off 处理")
    else:
        print(f"[auto-defaults] {_state_p.name} 不存在 ⇒ 自动默认开关全 off（= 现状行为）")
    _blank_stale = bool(_flags.get("D003_blank_stale_planned")) and ov_stale
    plan["auto_defaults"] = {"D003_blank_stale_planned": bool(_flags.get("D003_blank_stale_planned"))}
    plan["stale_planned_blanked"] = _blank_stale
    if _blank_stale:
        plan["planned_original_new_opens"] = plan.get("planned_new_opens") or []
        plan["planned"] = {b: {**(_b or {}), "open": []} for b, _b in (plan.get("planned") or {}).items()}
        plan["planned_new_opens"] = []
        print(f"⚠️ [AUTO-DEFAULT:D003] overrides 已过期（asof={ov_asof}）⇒ 按已授权默认**置空 planned.open**"
              f"（原 {len(plan['planned_original_new_opens'])} 只买单不再执行）；do_not_open 保留（保守方向）")
    # ★ 2026-09-15：md 里的「阶段」列来自「文件名不带日期」的透镜
    #   `output/a_stock_ml_lens.json`（`phase_label.py` 认最新一份）。
    #   实测该文件**一天内被两个入口写过**（07:00 周更刷新器 + 20:08 独立调用）
    #   ⇒ 20:08 与 20:22 两次生成同一个 md，「阶段」列就已经不同
    #   （方邦 未标注→加速期、宏和 退潮期→未分类）。
    #   把**来源日**落进产物，事后才回答得出「这份阶段是哪天的透镜给的」。
    _ph = lens_signal_date()
    plan["phase_lens_signal_date"] = _ph or None
    plan["phase_is_stale"] = bool(_ph) and _ph != asof_s
    if selection_mode == "monthly_screen":
        from monthly_screen import apply_to_plan, build_screen

        screen = monthly_screen if monthly_screen is not None else build_screen()
        plan = apply_to_plan(plan, screen)
    elif selection_mode != "legacy":
        raise ValueError(f"未知 selection_mode: {selection_mode}")
    if plan.get("phase_is_stale"):
        print(f"⚠️ [STALE-PHASE] 「阶段」列来自 a_stock_ml_lens.json 的 signal_date={plan.get('phase_lens_signal_date')}，"
              f"本产物 asof={plan.get('asof')} ⇒ 阶段标签可能已过期（铁律 104）。")
    return plan


def render_markdown(plan: dict[str, Any]) -> str:
    emit = plan.get("production_emit") or []
    opens = plan.get("planned_new_opens") or []
    lines = [
        "## 周一 E 执行源（不写回主分 score_v4）",
        "",
        f"> 信号日 **{plan.get('asof')}** · 执行 **{plan.get('exec_date') or plan.get('exec_when') or '—'}** · "
        f"窗 {plan.get('window')} · 生产发出 {len(emit)} 只 · 计划新开 {', '.join(opens) or '无'}",
        "",
        str(plan.get("note") or ""),
        "",
    ]
    if plan.get("selection_mode") == "monthly_screen":
        ms = plan.get("monthly_screen") or {}
        lines += [
            "### 月度筛选（现行执行）",
            "",
            f"信号日 **{ms.get('signal_date')}** · 前一日 **{ms.get('prev_date')}** · "
            f"数据齐且收在 MA20 上 **{ms.get('pass_count')}** / {ms.get('universe_count')} 只 · "
            f"高分剔除分位 **未设定** · 计划新开 **无**",
            "",
            "已持有：",
            "",
        ]
        for row in ms.get("holdings") or []:
            tag = "卖" if row.get("action") == "sell" else "留"
            lines.append(
                f"- {tag} {row.get('name')} {row.get('ts_code')} {phase_zh(str(row.get('ts_code')))} "
                f"（{row.get('book')}）{'；'.join(row.get('reasons') or [])}"
            )
        lines.append("")
    lines += [
        "### 生产发出（候选，不是整榜买单）",
        "",
        "| # | 代码 | 名称 | 阶段 | 收 | 1d | 旗 | v4 | ml | final |",
        "|--:|------|------|------|---:|---:|----|---:|---:|------:|",
    ]
    for i, r in enumerate(emit, 1):
        code = r["ts_code"]
        flag_s = r.get("flag") or "—"
        if r.get("in_do_not_open"):
            flag_s += " · 🚫禁开"          # 发出候选 ∩ do_not_open（下游 prewave 会否决它）
        lines.append(
            f"| {i} | {code} | {r.get('name')} | {phase_zh(code)} | {_f(r.get('close'), 2)} | "
            f"{_pct(r.get('ret_1d'))} | {flag_s} | "
            f"{_f(r.get('score_v4'))} | {_f(r.get('ml_rank'))} | {_f(r.get('final_score'))} |"
        )
    _overlap = plan.get("production_emit_in_do_not_open") or []
    if _overlap:
        lines += [
            "",
            f"> 🚫 上表 **{len(_overlap)}** 只同时命中 `do_not_open`（{'、'.join(_overlap)}）"
            "—— 候选榜 ≠ 可买；下游 `prewave_setup_buys.py` 会据此否决。",
        ]
    lines += ["", "### 计划新开（r7 / 现场脚本认这一列）", ""]
    if opens:
        lines.append(", ".join(opens))
    else:
        lines.append("无。")
    abc = plan.get("abc") or {}
    chase = plan.get("chase_veto") or []
    b_fill = plan.get("b_fill") or {}
    added = b_fill.get("added") or []
    added_s = ", ".join(f"{r.get('ts_code')}({r.get('book')})" for r in added)
    b_line = (
        f"B fill live={'是' if b_fill.get('live') else '否'} · 写入 {len(added)} 条"
        + (f" · {added_s}" if added_s else "")
    )
    lines += [
        "",
        "### 追涨硬否决 / B 自动填",
        "",
        f"chase → do_not_open：{', '.join(chase) or '无'}。",
        b_line,
        "",
        "### do_not_open 来源（自动分类，只加标注不改行为）",
        "",
    ]
    _det = plan.get("do_not_open_detail") or {}
    if _det:
        _cnt: dict[str, int] = {}
        for _d in _det.values():
            for _s in _d.get("scopes") or []:
                _cnt[_s] = _cnt.get(_s, 0) + 1
        lines.append("| ts_code | 名称 | scopes | 依据 |")
        lines.append("|---|---|---|---|")
        _nm = _code_names()
        for _c in sorted(_det):
            _d = _det[_c]
            _mark = "⚠️ " if _d.get("scopes") == ["unclassified"] else ""
            lines.append(f"| {_c} | {_nm.get(_c, '—')} | {_mark}{'/'.join(_d.get('scopes') or [])} "
                         f"| {'；'.join(_d.get('reasons') or [])} |")
        lines += ["", f"小计：{' · '.join(f'{k} {v}' for k, v in sorted(_cnt.items()))}"]
        _u = plan.get("do_not_open_unclassified") or []
        if _u:
            lines += ["", f"> ⚠️ **{len(_u)} 条无依据**（{'、'.join(_u)}）⇒ 判不出「永久禁」还是「本周期禁」，"
                          f"本次仍按禁开处理（保守）。可在 `data/do_not_open_scope.json` 人工指定。"]
    if plan.get("stale_planned_blanked"):
        lines += ["", f"> 🤖 自动默认 D003 已生效：overrides 过期 ⇒ planned.open 已置空"
                      f"（原 {len(plan.get('planned_original_new_opens') or [])} 只买单不再执行）。"]
    lines += [
        "",
        "### A/B/C 袖仓",
        "",
        f"live_from **{abc.get('abc_live_from')}** · 信号日 live="
        f"{'是' if abc.get('abc_is_live') else '否'}。"
        "exec_date ≥ 20260914 才自动把缩量/浪前写入 planned.open。"
        f"{abc.get('note') or ''}",
        "",
        f"> 产出 `{OUT_JSON.relative_to(ROOT)}` / `{OUT_MD.relative_to(ROOT)}`。",
        "",
    ]
    return "\n".join(lines)


def write_plan(asof: str | None = None) -> dict[str, Any]:
    ov = load_overrides()
    asof_s = _yyyymmdd(asof or ov.get("asof"))
    chase, cands = load_setup_flags(asof_s)
    plan = build_plan(
        asof=asof_s,
        overrides=ov,
        chase_codes=chase,
        b_candidates=cands,
        held_codes=load_held_codes(),
        selection_mode="monthly_screen",
    )
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render_markdown(plan), encoding="utf-8")
    try:
        from analyst_ledger import seed_monday_e_plan

        n = seed_monday_e_plan()
        if n:
            print(f"[analyst_ledger] seeded monday_e {n}")
    except Exception as exc:
        print(f"⚠️ analyst_ledger seed skip: {exc}")
    return plan


if __name__ == "__main__":
    plan = write_plan()
    print(
        f"asof={plan.get('asof')} opens={plan.get('planned_new_opens')} "
        f"abc_live={plan.get('abc', {}).get('abc_is_live')}"
    )


def format_recap_section(as_of: str | None = None) -> str:
    if OUT_JSON.is_file():
        prev = json.loads(OUT_JSON.read_text(encoding="utf-8"))
        if not as_of or _yyyymmdd(str(prev.get("asof"))) == _yyyymmdd(as_of):
            return render_markdown(prev)
    return render_markdown(write_plan(asof=as_of))
