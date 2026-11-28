# -*- coding: utf-8 -*-
"""首页 GitHub AI Trader 参考 · 本地 Agent 透镜面板。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data_helpers import github_ai_trader_lens_json_path, github_ai_trader_lens_md_path

REF_LINKS = [
    ("HKUDS/AI-Trader", "https://github.com/HKUDS/AI-Trader"),
    ("jason8745/llm-agent-trader", "https://github.com/jason8745/llm-agent-trader"),
    ("YoungCan-Wang/WyckoffTradingAgent", "https://github.com/YoungCan-Wang/WyckoffTradingAgent"),
]

CATEGORY_LABEL = {"action": "行动", "discuss": "讨论", "watch": "观察"}


def load_lens_json() -> dict[str, Any]:
    path = github_ai_trader_lens_json_path()
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _lens_table(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    out = []
    for r in rows:
        cat = r.get("category") or r.get("signal_category")
        out.append(
            {
                "代码": r.get("ts_code"),
                "名称": r.get("name"),
                "档位": CATEGORY_LABEL.get(str(cat), cat),
                "score_v3": r.get("score_v3"),
                "双榜共识": "✓" if r.get("in_dual_consensus") else "",
                "持仓": "✓" if r.get("held") else "",
                "理由": " · ".join(r.get("reasons") or []) or "—",
            }
        )
    return pd.DataFrame(out)


def render_ai_trader_section() -> None:
    st.subheader("GitHub AI Trader 参考 · 本地 Agent 透镜")
    st.caption(
        "对照 HKUDS/AI-Trader、llm-agent-trader 开源思路 · 只读 audit 层，不影响 Top10 / score_v3"
    )

    link_cols = st.columns(len(REF_LINKS))
    for col, (label, url) in zip(link_cols, REF_LINKS):
        col.markdown(f"[{label}]({url})")

    payload = load_lens_json()
    if not payload:
        st.info("尚未生成本地透镜。运行 `python feedback/github_ai_trader_lens.py` 或每日流程 [3c]。")
        st.code("python feedback/github_ai_trader_lens.py", language="bash")
        return

    counts = payload.get("counts") or payload.get("summary") or {}
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("行动", counts.get("action", 0))
    c2.metric("讨论", counts.get("discuss", 0))
    c3.metric("观察", counts.get("watch", 0))
    c4.metric("交易日", payload.get("trade_date") or "—")
    st.caption(f"快照 {payload.get('generated_at', '—')}")

    macro = payload.get("macro") or payload.get("macro_context") or {}
    if macro:
        bits = [f"{k}={v}" for k, v in macro.items() if k != "recap_file"]
        if bits:
            st.markdown("**宏观**：" + " · ".join(bits))

    for f in payload.get("portfolio_risk_flags") or []:
        st.warning(f)

    with st.expander("GitHub 参考仓库元数据", expanded=False):
        for ref in payload.get("github_refs") or []:
            if ref.get("status") == "ok":
                st.markdown(
                    f"**[{ref['full_name']}]({ref['html_url']})** ⭐{ref.get('stars', '—')}  \n"
                    f"{ref.get('description', '')}"
                )
            else:
                src = next(
                    (s for s in (payload.get("github_sources") or []) if s.get("repo") == ref.get("full_name")),
                    {},
                )
                st.markdown(f"**[{ref.get('full_name')}]({src.get('url', '#')})** — 元数据暂不可用")

    by_cat = payload.get("by_category") or {}
    held_rows = [r for r in (payload.get("lens_rows") or payload.get("stocks") or []) if r.get("held")]
    top_action = by_cat.get("action") or []
    top_discuss = by_cat.get("discuss") or []

    t1, t2, t3 = st.tabs(["行动候选", "讨论/复核", "持仓交叉"])
    with t1:
        df = _lens_table(top_action)
        st.dataframe(df, width="stretch", hide_index=True) if not df.empty else st.caption("暂无行动档")
    with t2:
        df = _lens_table(top_discuss)
        st.dataframe(df, width="stretch", hide_index=True) if not df.empty else st.caption("暂无讨论档")
    with t3:
        df = _lens_table(held_rows)
        st.dataframe(df, width="stretch", hide_index=True) if not df.empty else st.caption("无持仓或未纳入透镜")

    st.code("python feedback/github_ai_trader_lens.py", language="bash")
    md_path = github_ai_trader_lens_md_path()
    if md_path.is_file():
        with st.expander("完整透镜 Markdown"):
            st.markdown(md_path.read_text(encoding="utf-8"))
