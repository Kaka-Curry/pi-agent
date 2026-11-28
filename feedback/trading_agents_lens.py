# -*- coding: utf-8 -*-
"""
TradingAgents 风格侧车透镜（audit-only，不参与 score_v3 / Top10）。

默认 Ollama 多角色辩论；--mode full 走 A 股 fork 的 LangGraph 图（自带 a_stock vendor：
mootdx / 腾讯 / akshare，覆盖 K线、财报、新闻、资金流、龙虎榜、北向、概念块、解禁）。

根选择：`TRADINGAGENTS_ASTOCK_ROOT` > `TRADINGAGENTS_ROOT`（须自带 a_stock vendor）
> 本机 A 股 fork > 上游 `~/TradingAgents`。上游无 A 股数据源，full 模式若解析到上游
一律显式报 `vendor_guard_error`，不静默退回（该静默退回是历史上「A 股常失败」的真因：
上游与 fork 同名 editable 安装 `tradingagents`，上游 finder 先命中）。

调用方：run_v2_signal_daily.command [3g]；桌面中心。
用户指令：Phase 1 + TradingAgents 侧车。

输出：output/trading_agents_lens.json|.md
读：signal_demo_top10.csv (ts_code, score_v3, trade_date=YYYY-MM-DD)。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ollama_client import generate, is_up  # noqa: E402

HOME = Path.home()
UPSTREAM_ROOT = HOME / "TradingAgents"
ASTOCK_FORK_ROOT = HOME / "Documents/trae_projects/tradeagents astock"


def _has_astock_vendor(root: Path) -> bool:
    """A 股 fork 判据：自带 dataflows/a_stock.py。上游没有这个文件。"""
    return (root / "tradingagents" / "dataflows" / "a_stock.py").is_file()


def _resolve_ta_root() -> Path:
    """挑 full 模式的仓库根。

    顺序：TRADINGAGENTS_ASTOCK_ROOT → TRADINGAGENTS_ROOT（须自带 a_stock vendor）
    → 本机 A 股 fork → 上游 ~/TradingAgents（无 A 股数据源，仅兼容旧行为）。
    """
    explicit = os.environ.get("TRADINGAGENTS_ASTOCK_ROOT")
    if explicit:
        return Path(explicit).expanduser()
    legacy = os.environ.get("TRADINGAGENTS_ROOT")
    if legacy:
        legacy_path = Path(legacy).expanduser()
        if _has_astock_vendor(legacy_path):
            return legacy_path
    if _has_astock_vendor(ASTOCK_FORK_ROOT):
        return ASTOCK_FORK_ROOT
    return Path(legacy).expanduser() if legacy else UPSTREAM_ROOT


def _vendor_guard(pkg_file: str, data_vendors: dict[str, Any] | None) -> dict[str, Any] | None:
    """full 模式必须落在 A 股 vendor 上，否则显式失败（不静默退回上游）。"""
    core = (data_vendors or {}).get("core_stock_apis")
    if _has_astock_vendor(TA_ROOT) and core == "a_stock":
        return None
    return {
        "status": "vendor_guard_error",
        "message": (
            f"full 模式未落在 A 股 vendor：tradingagents 解析到 {pkg_file}，"
            f"TA_ROOT={TA_ROOT}，core_stock_apis={core!r}。"
            "上游 ~/TradingAgents 无 A 股数据源；请设 TRADINGAGENTS_ASTOCK_ROOT 指向 A 股 fork。"
        ),
    }


TA_ROOT = _resolve_ta_root()
OUTPUT = ROOT / "output"
TOP10_CSV = OUTPUT / "signal_demo_top10.csv"
OUT_JSON = OUTPUT / "trading_agents_lens.json"
OUT_MD = OUTPUT / "trading_agents_lens.md"

# ── 写入者自证（FIX-C13-B 同族约定；只**附加**字段，不改写出时机与语义）──────
LENS_WRITER = "feedback/trading_agents_lens.py"
WRITER_HISTORY_MAX = 10

ROLES = [
    ("technical", "技术分析师", "只谈趋势/波动/量价与 score_v3 分项，不下买卖指令。"),
    ("bull", "多头研究员", "列出支持继续观察/持有的论据，承认风险。"),
    ("bear", "空头研究员", "列出反对追高或需减仓的论据。"),
    ("risk", "风控官", "从拥挤度、惯性、回撤角度给风险等级 low/mid/high。"),
    ("manager", "组合经理", "综合四方，给出 watch/discuss/action 之一，并一句纪律。"),
]


def _load_prior() -> dict:
    """读回上一版产物以延续 writers 历史；读不动一律当空，绝不阻塞主链。"""
    if not OUT_JSON.is_file():
        return {}
    try:
        data = json.loads(OUT_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _provenance(*, source_asof: Any, prior: Any = None, extra: dict | None = None) -> dict:
    """写入者自证块（FIX-C13-B）。

    · `written_at` 是**写入时点**，不得用于新鲜度判定；
    · `source_asof` / `signal_date` 是**数据时点**，与写入时点严格分离；
    · `writers` 追加式历史，上限 10 条；同一次运行重复写不重复登记。
    """
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    run_id = str(
        os.environ.get("LENS_WRITER_RUN_ID")
        or f"trading_agents_lens_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    )
    asof = str(source_asof or "")
    rec = {
        "written_by": LENS_WRITER,
        "written_at": now,
        "writer_run_id": run_id,
        "source_asof": asof,
    }
    hist = [r for r in (prior or []) if isinstance(r, dict)]
    if not hist or hist[-1].get("writer_run_id") != run_id:
        hist.append(rec)
    out = {**rec, "signal_date": asof, "writers": hist[-WRITER_HISTORY_MAX:]}
    if extra:
        out.update({k: v for k, v in extra.items() if k not in out})
    return out


def _attach_provenance(payload: dict, *, source_asof: Any = "", extra: dict | None = None) -> dict:
    """在 payload 组装完成后注入 `provenance`（所有写入点共用，保证不漏写）。"""
    prev = _load_prior().get("provenance")
    payload["provenance"] = _provenance(
        source_asof=source_asof or payload.get("signal_date") or "",
        prior=prev.get("writers") if isinstance(prev, dict) else None,
        extra=extra,
    )
    return payload


def _ollama_base() -> str:
    """Ollama 的 OpenAI 兼容端点（必须带 /v1）；裸路径会返回纯文本 404。"""
    base = (os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").strip().rstrip("/")
    if not base.startswith("http"):
        base = f"http://{base}"
    if not base.endswith("/v1"):
        base = f"{base}/v1"
    return base


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_top(n: int) -> pd.DataFrame:
    if not TOP10_CSV.is_file():
        return pd.DataFrame()
    return pd.read_csv(TOP10_CSV, encoding="utf-8-sig").head(n)


def _row_brief(r: pd.Series) -> str:
    keys = [
        "ts_code",
        "name",
        "trade_date",
        "close",
        "score_v3",
        "rank_today_v3",
        "score_v2_core",
        "score_trend_60",
        "vol_factor",
        "theme_tags",
    ]
    d = {k: r.get(k) for k in keys if k in r.index}
    return json.dumps(d, ensure_ascii=False)


def _debate_local(row: pd.Series) -> dict[str, Any]:
    """Single-shot multi-role debate via /api/generate (faster than 5× chat)."""
    code = str(row.get("ts_code", ""))
    name = str(row.get("name", ""))
    brief = _row_brief(row)
    role_lines = "\n".join(f"- {k}（{title}）：{instr}" for k, title, instr in ROLES)
    prompt = f"""对以下 A 股截面做 TradingAgents 风格五方简评（非投资建议）。
标的：{code} {name}
截面 JSON：{brief}

请严格输出 JSON（不要 markdown），格式：
{{"technical":"...","bull":"...","bear":"...","risk":"...","manager":"...","decision":"watch|discuss|action"}}
各方 ≤80 字。decision 只能是 watch/discuss/action 之一。
角色说明：
{role_lines}
"""
    transcript: dict[str, str] = {}
    decision = "discuss"
    try:
        raw = generate(prompt, temperature=0.2, timeout=180)
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            obj = json.loads(raw[start : end + 1])
            for k, _, _ in ROLES:
                if k in obj:
                    transcript[k] = str(obj[k])
            d = str(obj.get("decision", "discuss")).lower().strip()
            if d in ("watch", "discuss", "action"):
                decision = d
        else:
            transcript["manager"] = raw[:400]
    except Exception as exc:
        transcript["manager"] = f"[error] {exc}"
    return {
        "ts_code": code,
        "name": name,
        "mode": "ollama_debate",
        "decision": decision,
        "transcript": transcript,
    }


def _try_full_graph(code: str, trade_date: str) -> dict[str, Any] | None:
    if not TA_ROOT.is_dir():
        return None
    # 顶层包名 `tradingagents` 被上游与 A 股 fork 同时 editable 安装，
    # 上游 finder 会先命中。必须①清掉已导入的 tradingagents* 模块缓存，
    # ②把目标根插到 sys.path[0]，③import 后校验 vendor —— 否则会拿 A 股代码
    # 去问上游的 yfinance/FinnHub，这正是历史上 full 模式「A 股常失败」的真因。
    for _mod in [m for m in list(sys.modules) if m == "tradingagents" or m.startswith("tradingagents.")]:
        del sys.modules[_mod]
    sys.path.insert(0, str(TA_ROOT))
    try:
        import tradingagents as _ta_pkg
        from tradingagents.default_config import DEFAULT_CONFIG
        from tradingagents.graph.trading_graph import TradingAgentsGraph
    except Exception as exc:
        return {"status": "import_error", "message": str(exc)}
    # macOS 的 python.org 构建没有系统 CA 链：fork 里用 urllib 直连的腾讯行情、
    # 百度股市通会报 CERTIFICATE_VERIFY_FAILED（实测把证书链指到 certifi 即恢复 200）。
    try:
        import certifi

        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
        os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
    except Exception:
        pass
    guard = _vendor_guard(str(_ta_pkg.__file__), DEFAULT_CONFIG.get("data_vendors"))
    if guard is not None:
        return guard
    # A 股 vendor 里有多处裸 urllib 读取没有超时：远端半关闭（CLOSE_WAIT）时线程会一直
    # 挂在 read 上，整张图**静默停住**——表现为「full 模式跑不完」而不是报错，这是
    # 「A 股常失败」最隐蔽的一类（实测：卡在无超时的 HTTPS 读取上，进程 0% CPU）。
    # 兜一个全局默认超时，把「挂住」变成可捕获异常，交给 vendor 自己的降级路径处理。
    import socket

    socket.setdefaulttimeout(float(os.environ.get("TA_SOCKET_TIMEOUT", "30")))
    cfg = DEFAULT_CONFIG.copy()
    cfg["llm_provider"] = "ollama"
    cfg["deep_think_llm"] = os.environ.get("OLLAMA_MODEL", "qwen3:14b")
    cfg["quick_think_llm"] = os.environ.get("OLLAMA_MODEL", "qwen3:14b")
    # Ollama 的 OpenAI 兼容端点挂在 /v1 下，而 langchain 只在 base 后面拼
    # /chat/completions。base 少了 /v1 就会打到 Ollama 的裸路径，返回纯文本
    # `404 page not found`（不是 401/连接失败，所以极易被误当成模型不存在）——
    # 这是 full 模式在 A 股环境下「静默回落本地辩论」的第二个失败点。
    cfg["backend_url"] = _ollama_base()
    cfg["max_debate_rounds"] = 1
    cfg["output_language"] = "Chinese"
    try:
        symbol = code.split(".")[0]
        ta = TradingAgentsGraph(debug=False, config=cfg)
        date_arg = trade_date.replace("-", "")[:8] if trade_date else datetime.now().strftime("%Y%m%d")
        _, decision = ta.propagate(symbol, date_arg)
        return {"status": "ok", "decision": str(decision)[:2000]}
    except Exception as exc:
        return {"status": "runtime_error", "message": str(exc)[:500]}


def _env_flag(name: str) -> bool:
    return str(os.environ.get(name, "")).strip().lower() in {"1", "true", "yes", "on"}


# ---------------------------------------------------------------------------
# gate 4 —— 机器判据（owner 裁定 · PPX 2026-09-28 回执 9甲）
# ---------------------------------------------------------------------------
# 判据只认**结构化字段**：顶层 `mode`、行内 `mode`、行内 `full_graph.status`。
# `_debate_local()` 的标签字面（见下方 `LOCAL_DEBATE_LABEL`）允许继续存在（非权威用途），
# 但**禁止**再以「grep 是否命中该字面」判定成功/失败：字面命中 ≠ 发生降级，
# 字面消失 ≠ full 图成功。消费者一律读本函数给出的结构化结论。
SUBSTITUTE_SCOPE_DEFAULT = "仅 Top10 输入（生产 Top10 因 DEFCON1 被清空）"

ROW_MODES_OK = {"full", "research_incomplete"}
LOCAL_DEBATE_LABEL = "ollama_debate"  # 非权威标签：字面保留，不作判据


def _substitute_scope() -> str:
    return str(os.environ.get("TA_SUBSTITUTE_SCOPE") or SUBSTITUTE_SCOPE_DEFAULT)


def gate4_verdict(payload: dict[str, Any]) -> dict[str, Any]:
    """gate 4 结构化判定（唯一权威口径）。

    `passed` 为真 ⇔ 行内 `mode` 全部落在 `ROW_MODES_OK`，且凡带本地辩论块的行
    都显式标 `authoritative: false`（不得把本地辩论当该票结论）。
    `literal_label_matches` 仅为**诊断计数**，不参与 `passed`。
    """
    rows = payload.get("rows") or []
    row_modes = [str(r.get("mode")) for r in rows]
    unauthorized = [
        str(r.get("ts_code"))
        for r in rows
        if r.get("local_debate_non_authoritative")
        and r["local_debate_non_authoritative"].get("authoritative") is not False
    ]
    return {
        "criterion": "structured_fields_only",
        "source_fields": [
            "mode",
            "rows[].mode",
            "rows[].decision",
            "rows[].full_graph.status",
        ],
        "top_level_mode": payload.get("mode"),
        "row_modes": sorted(set(row_modes)),
        "invalid_row_modes": sorted({m for m in row_modes if m not in ROW_MODES_OK}),
        "full_graph_status": {
            str(r.get("ts_code")): (r.get("full_graph") or {}).get("status")
            for r in rows
            if r.get("full_graph")
        },
        "rows_with_authoritative_local_debate": unauthorized,
        "literal_label_matches": sum(1 for m in row_modes if m == LOCAL_DEBATE_LABEL),
        "literal_grep_forbidden": True,
        "applicable": bool(rows),
        "passed": bool(not [m for m in row_modes if m not in ROW_MODES_OK] and not unauthorized),
    }


def _render_md(payload: dict[str, Any]) -> str:
    lines = [
        "# TradingAgents 侧车透镜（audit-only）",
        "",
        f"- 生成时间：{payload['generated_at']}",
        f"- 模式：{payload.get('mode')}",
        f"- Ollama：{'UP' if payload.get('ollama_up') else 'DOWN'}",
        f"- 入参替身：{'YES（substitute_input: true）' if payload.get('substitute_input') else 'NO'}",
        f"- 替身范围：{payload.get('substitute_scope', '')}" if payload.get("substitute_input") else "",
        (
            "- gate 4（结构化判据）："
            + (
                "N/A（本次无行，未进图）"
                if not (payload.get("gates") or {}).get("gate4", {}).get("applicable")
                else ("PASS" if payload["gates"]["gate4"]["passed"] else "FAIL")
            )
        ),
        "",
    ]
    for r in payload.get("rows") or []:
        lines.append(f"## {r.get('ts_code')} {r.get('name', '')} → `{r.get('decision')}`")
        tr = r.get("transcript") or {}
        for k, title, _ in ROLES:
            if k in tr:
                lines.append(f"- **{title}**：{tr[k]}")
        if r.get("full_graph"):
            lines.append(f"- **full graph**：{r['full_graph']}")
        lines.append("")
    lines.extend(
        [
            "## 纪律",
            "- 侧车辩论不改 score_v3；与主分冲突时以主分为准。",
            "- full 模式依赖 TradingAgents 数据源；未成功时行内 mode 记 `research_incomplete`，"
            "本地辩论降为非权威参考，不得当作该票结论。",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-symbols", type=int, default=3)
    ap.add_argument("--mode", choices=("local", "full"), default="local")
    args = ap.parse_args()
    t0 = time.time()

    # P1（owner 追认授权 2026-09-28 · control_plane/registry/
    # POLARIS_LANGGRAPH_SIDECAR_OWNER_AUTHORIZATION_20260928.md）：
    # full 模式只允许 Python 3.13。3.14+ 侧 langchain_core 依赖 Pydantic V1，实测
    # 不是报错而是整图**静默挂住**（0% CPU、日志无异常）⇒ 这里 fail-closed 直接拒绝：
    # 不写产出、也不回退本地辩论，杜绝「看起来成功」。
    if args.mode == "full" and sys.version_info >= (3, 14):
        print(
            f"拒绝执行：--mode full 仅允许 Python 3.13（当前 {sys.version.split()[0]}，"
            f"{sys.executable}）。3.14+ 下 langchain_core 与 Pydantic V1 不兼容，表现为整图"
            "静默挂住。请改用 3.13 解释器，例如 /Users/kaka/miniconda3/bin/python3。",
            file=sys.stderr,
        )
        return 2

    OUTPUT.mkdir(parents=True, exist_ok=True)
    top = _load_top(args.max_symbols)
    signal_date = ""
    if not top.empty and "trade_date" in top.columns:
        # 与 feedback/ml_rank_lens.py 同族归一：带横线 ISO（数据时点，非写入时点）
        signal_date = str(pd.Timestamp(pd.to_datetime(str(top["trade_date"].iloc[0]))).date())
    ollama_up = is_up()
    rows: list[dict[str, Any]] = []
    # 8甲（PPX 2026-09-28）：入参替身必须自证 —— JSON / MD / 日志 / 登记件四处同标。
    substitute_input = _env_flag("TA_SUBSTITUTE_INPUT")
    if substitute_input:
        print(
            f"⚠ 入参替身运行（substitute_input: true）｜范围：{_substitute_scope()}",
            file=sys.stderr,
        )

    if top.empty:
        payload = {
            "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "mode": args.mode,
            "substitute_input": substitute_input,
            "ollama_up": ollama_up,
            "rows": [],
            "audit_only": True,
            "primary_score": "score_v3",
        }
        _attach_provenance(payload)
        payload["gates"] = {"gate4": gate4_verdict(payload)}
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        OUT_MD.write_text("# TradingAgents 透镜\n\n无 Top10。\n", encoding="utf-8")
        print("no top10")
        return 0

    if not ollama_up and args.mode == "local":
        print("Ollama down; skip local debate", file=sys.stderr)
        payload = {
            "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "mode": args.mode,
            "substitute_input": substitute_input,
            "ollama_up": False,
            "signal_date": signal_date,
            "rows": [],
            "audit_only": True,
            "primary_score": "score_v3",
            "message": "ollama_down",
        }
        _attach_provenance(payload, source_asof=signal_date)
        payload["gates"] = {"gate4": gate4_verdict(payload)}
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        OUT_MD.write_text(_render_md(payload), encoding="utf-8")
        return 0

    for _, r in top.iterrows():
        if args.mode == "local":
            item = _debate_local(r)
        else:
            item = {
                "ts_code": str(r.get("ts_code")),
                "name": str(r.get("name", "")),
                "mode": "full",
                "decision": "discuss",
                "transcript": {},
            }
            fg = _try_full_graph(str(r.get("ts_code")), str(r.get("trade_date", "")))
            item["full_graph"] = fg
            if fg and fg.get("status") == "ok":
                item["decision"] = (
                    "action" if "buy" in str(fg.get("decision", "")).lower() else "discuss"
                )
            else:
                # P2（owner 追认授权 2026-09-28）：full 未成功时**显式失败**。旧行为把
                # item 整体换成 _debate_local 结果（行内 mode=ollama_debate，而 JSON 顶层
                # mode=full），于是「exit 0 + 写出产出 + 看似成功」实为辩论兜底。现在辩论
                # 降级为明确非权威字段，行内 mode 记 research_incomplete。
                item["mode"] = "research_incomplete"
                item["decision"] = "research_incomplete"
                if ollama_up:
                    item["local_debate_non_authoritative"] = {
                        **_debate_local(r),
                        "authoritative": False,
                        "note": "full 图未成功；本段仅供阅读，不构成该票结论。",
                    }
        rows.append(item)
        print(f"  {item['ts_code']} → {item.get('decision')}")

    payload = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "mode": args.mode,
        "signal_date": signal_date,
        "ollama_up": ollama_up,
        "tradingagents_root": str(TA_ROOT),
        "audit_only": True,
        "primary_score": "score_v3",
        "n_rows": len(rows),
        "rows": rows,
        "substitute_input": substitute_input,
        "substitute_scope": _substitute_scope() if substitute_input else None,
        "production_top10_empty_reason": (
            str(
                os.environ.get("TA_PRODUCTION_TOP10_EMPTY_REASON")
                or "DEFCON1（生产 Top10 被清空）"
            )
            if substitute_input
            else None
        ),
    }
    # 9甲（PPX 2026-09-28 回执）：gate 4 判据结构化 —— 消费者读 gates.gate4，
    # 禁止再以「grep 是否命中 ollama_debate 字面」判成败。
    payload["gates"] = {"gate4": gate4_verdict(payload)}
    # P2（owner 追认授权 2026-09-28）：可追溯证明随产物落盘——解释器 / 端点 / 模型 /
    # 路由 / 耗时 / 降级节点。按 FIX-C13-B 同族约定写进 payload["provenance"]，
    # 不另起文件、不改既有两件字段语义。
    fg_status = {
        str(r.get("ts_code")): (r.get("full_graph") or {}).get("status")
        for r in rows
        if r.get("full_graph")
    }
    degradations = [
        {
            "ts_code": str(r.get("ts_code")),
            "status": (r.get("full_graph") or {}).get("status"),
            "message": str((r.get("full_graph") or {}).get("message"))[:300],
        }
        for r in rows
        if (r.get("full_graph") or {}).get("status") not in (None, "ok")
    ]
    _attach_provenance(
        payload,
        source_asof=signal_date,
        extra={
            "interpreter": {
                "version": sys.version.split()[0],
                "executable": sys.executable,
                "full_mode_allowed": "3.13.x（3.14+ fail-closed）",
            },
            "llm": {
                "endpoint": _ollama_base(),
                "model": os.environ.get("OLLAMA_MODEL", "qwen3:14b"),
                "ollama_up": ollama_up,
            },
            "tradingagents_root": str(TA_ROOT),
            "socket_timeout_s": float(os.environ.get("TA_SOCKET_TIMEOUT", "30")),
            # 8甲（PPX 2026-09-28）：替身自证随 provenance 落盘，日志/登记件同标。
            "substitute_input": substitute_input,
            "substitute_scope": _substitute_scope() if substitute_input else None,
            "production_top10_empty_reason": (
                str(
                    os.environ.get("TA_PRODUCTION_TOP10_EMPTY_REASON")
                    or "DEFCON1（生产 Top10 被清空）"
                )
                if substitute_input
                else None
            ),
            "elapsed_s": round(time.time() - t0, 1),
            "full_graph_status": fg_status,
            "data_route_degradations": degradations,
        },
    )
    OUT_MD.write_text(_render_md(payload), encoding="utf-8")
    # md 先写、json 后写：把 md 的哈希放进 json（md 内不含哈希 ⇒ 非循环可复核）。
    payload["provenance"]["artifacts"] = {OUT_MD.name: _sha256(OUT_MD)}
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {OUT_MD}")
    if degradations:
        print(f"降级 {len(degradations)} 项（详见 {OUT_JSON.name} 的 provenance）", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
