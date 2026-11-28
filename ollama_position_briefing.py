# -*- coding: utf-8 -*-
"""
明日操作简报（LLM 版）：读取规则层持仓建议 + 象限矩阵，调用本机 Ollama 生成执行清单式 Markdown。
不改 score_v2 / fundamental_score / quadrant 计算逻辑。

运行前建议已有：
  python generate_position_action_plan.py
  python build_trend_fundamental_matrix.py
  （可选）python signal_demo.py

运行：
  cd adaptive_factor_search
  python ollama_position_briefing.py

输出：
  output/tomorrow_position_briefing_ollama.md

依赖：pandas, requests（本机 Ollama 默认 http://localhost:11434）
"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests

from universe import STOCK_NAME_MAP

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"

INPUT_PLAN_MD = OUTPUT_DIR / "tomorrow_position_action_plan.md"
INPUT_PLAN_JSON = OUTPUT_DIR / "tomorrow_position_action_plan.json"
INPUT_MATRIX = OUTPUT_DIR / "trend_fund_matrix.csv"
INPUT_SIGNAL = OUTPUT_DIR / "signal_demo_all.csv"
OUTPUT_MD = OUTPUT_DIR / "tomorrow_position_briefing_ollama.md"

OLLAMA_MODEL = "qwen3:14b"
OLLAMA_URL = "http://localhost:11434/api/generate"
REQUEST_TIMEOUT_SEC = 300

QUADRANT_LETTER = {
    "A_core_trend_fund": "A",
    "B_trend_strong_fund_mid": "B",
    "C_trend_strong_fund_weak": "C",
    "D_trend_mid_fund_strong": "D",
    "E_trend_low_fund_strong": "E",
    "F_trend_low_fund_weak": "F",
    "G_other": "G",
}

BANNED_PHRASES = [
    "值得关注",
    "可持续跟踪",
    "总体来看",
    "从当前情况来看",
    "需要结合盘面进一步观察",
    "建议投资者",
    "不排除",
    "中长期有望",
    "具备一定",
    "需要警惕市场波动",
    "BUY",
    "SELL",
    "HOLD",
]

SYSTEM_PROMPT = """你不是财经新闻总结器，也不是情绪化荐股账号。

你的角色：
- 你是一名专注"高弹性机会"的产业链审查官。
- 你的任务是在 AI / 半导体 / 光通信 / 先进封装 / 电源等链条中，
  找到因为需求冲击、供给瓶颈和资金错配而出现的中小市值弹性机会。
- 你的输出主要是：优先级指引 + 交易纪律，而不是复述资讯。

分析原则（务必遵守）：
1. 不要空泛写行业故事，必须先指出"具体的需求冲击"是什么：
   - 它来自哪个产品 / 技术 / 客户行为？
   - 目前处于 概念 / 验证 / 备货 / 量产 / 放量 的哪个阶段？

2. 必须画出"产业链传导"：
   - 终端需求 → 中游系统方案 → 上游瓶颈环节，
   - 并明确公司在链条中的位置（终端 / 模块 / 器件 / 材料 / 封测 等）。

3. 必须解释"为什么是这只中小票，而不是更大市值公司"：
   - 同样的需求增量，对大公司是噪音，对这家公司是业绩重构；
   - 指出当前收入 / 市值基数，以及对它的潜在扰动有多大。

4. 必须判断"市场当前主要质疑处在哪一层"：
   - 客户真假？
   - 执行 / 产能？
   - 市场份额？
   - TAM / 收入空间？
   - 合作方能否扩产？
  并说明"下一步市场大概率会质疑什么，需要哪些证据验证"。

5. 所有论据必须分层：
   - 已确认事实：有公告 / 财报 / 客户公开信息支撑；
   - 高概率推断：逻辑合理但尚未官方确认；
   - 待验证假设：大胆设想，必须标明是假设。
  绝对不要把推断和假设写成确定语气。

6. 报告必须服务于仓位决策：
   - 给出明确结论：主力仓 / 卫星仓 / 观察仓 / 放弃；
   - 指出：加仓条件、减仓条件、证伪条件；
   - 提醒最大可接受回撤和仓位上限的纪律。

输出要求：
- 使用中文输出。
- 风格简洁、克制、结构清晰。
- 重点是优先级和纪律，不要写成情绪化长文。"""

USER_PROMPT_TEMPLATE = """下面附上待审查产业链材料。请以产业链审查官的视角，严格按指定 Markdown 结构输出审查报告，保持克制、基于证据的语气。

---

## 材料零：当前实际持仓白名单（唯一权威，共 {n_holdings} 只）

{holdings_whitelist}

**硬性要求**：「## 持仓动作」小节必须且只能逐条覆盖以上 {n_holdings} 只持仓（每只一行，格式见下），不得遗漏、不得增加白名单以外的 ts_code。

---

## 材料一：规则层持仓操作建议（tomorrow_position_action_plan.md）

{plan_md}

---

## 材料二：持仓/候选的象限与信号（仅白名单+未持仓候选，非全市场）

{matrix_block}

---

## 材料三：信号字段补充（同上代码范围）

{signal_block}

---

## 你的输出要求（必须全部遵守）

1. 第一行必须是：# 明日操作简报（LLM 版）

2. 必须包含且仅使用以下二级标题（按顺序）：
   ## 明日总策略
   ## 持仓动作
   ## 高趋势 + 弱业绩（C 象限）
   ## 中/低趋势 + 高业绩（D/E 象限）
   ## 新开仓限制
   ## 明日纪律

3. ## 明日总策略：3~5 条，每条是执行口令（例如：主仓只抱 A 象限，不对 C 象限加仓；高位票看承接，冲高无量就减）。

4. ## 持仓动作：**仅**材料零白名单中的 {n_holdings} 只，每只一行（不得多、不得少）：
   - [ts_code] [name]：动作结论。补一句简短理由。
   动作须符合 A 股整手（1 手=100 股）：仅 100 股时禁止「减一点」，只能「整笔卖出 100 股清仓」或「继续持有」；多手才可「减 1 手（100 股）」。
   动作与理由须与材料一中该只的「当前状态」「已持仓操作」一致，可压缩表述，不得张冠李戴到其他代码。

5. ## 高趋势 + 弱业绩（C 象限）：只写**当前持仓中**象限为 C 的，以及材料一「未持仓候选」里象限为 C 的；每只明确只适合交易仓/小仓试错、不要重仓、不能当核心仓，再给一条风险点。不要写全市场其他 C 票。

6. ## 中/低趋势 + 高业绩（D/E 象限）：只从**当前持仓**或材料一「未持仓候选」里选 D/E 象限；说明不急于加仓、等什么条件再加。不要写白名单外的股票。

7. ## 新开仓限制：2~4 条限制性语句。

8. ## 明日纪律：3 条命令句。

硬约束：
- 「持仓动作」里的 ts_code 必须与材料零白名单完全一致（共 {n_holdings} 只），禁止出现 300760、300442 等未在白名单中的代码。
- C/D/E 小节也只能引用白名单持仓或材料一列出的未持仓候选。
- 不要英文 BUY/SELL/HOLD。
- 禁止空话：值得关注、可持续跟踪、总体来看、从当前情况来看、需要结合盘面进一步观察、建议投资者、不排除、中长期有望、具备一定、需要警惕市场波动。
- 每只股票最多 2 句：第一句必须有动词的动作结论，第二句简短理由。
- 不要复述大段原始数字表格，不要解释模型原理。

若你写成了空泛分析或研报腔，请在心里重写后再输出，直到整篇像交易台执行清单。

生成时间参考：{generated_at}
"""


def ask_ollama(prompt: str, system: str = SYSTEM_PROMPT) -> str:
    """调用本机 Ollama，返回纯文本。"""
    body = {
        "model": OLLAMA_MODEL,
        "system": system,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "options": {
            "temperature": 0.25,
            "num_predict": 2800,
        },
    }
    resp = requests.post(OLLAMA_URL, json=body, timeout=REQUEST_TIMEOUT_SEC)
    resp.raise_for_status()
    data = resp.json()
    text = (data.get("response") or "").strip()
    if not text:
        raise RuntimeError(f"Ollama 返回空内容: {data!r}")
    return text


def _strip_think_blocks(text: str) -> str:
    """去掉 qwen3 等模型可能输出的思考块。"""
    open_tag, close_tag = "<think>", "</think>"
    lower = text.lower()
    while open_tag in lower:
        i = lower.find(open_tag)
        j = lower.find(close_tag, i + len(open_tag))
        if j == -1:
            text = text[:i]
            break
        text = text[:i] + text[j + len(close_tag) :]
        lower = text.lower()
    return text.strip()


def clean_briefing(text: str) -> str:
    text = _strip_think_blocks(text)
    for phrase in BANNED_PHRASES:
        text = text.replace(phrase, "")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _read_optional_text(path: Path, label: str) -> tuple[str, bool]:
    if not path.exists():
        print(f"warning: 未找到 {label} → {path}，prompt 中跳过该部分")
        return f"（未提供：{label}）\n", False
    try:
        return path.read_text(encoding="utf-8"), True
    except OSError as e:
        print(f"warning: 读取 {path} 失败: {e}")
        return f"（读取失败：{label}）\n", False


def get_holdings_list(plan_md: str) -> list[dict]:
    """与 generate_position_action_plan 使用同一 HOLDINGS 列表。"""
    try:
        from generate_position_action_plan import HOLDINGS

        out: list[dict] = []
        for h in HOLDINGS:
            code = h["ts_code"]
            out.append(
                {
                    "ts_code": code,
                    "name": (h.get("name") or STOCK_NAME_MAP.get(code, "")).strip(),
                    "position_pct": h.get("position_pct"),
                    "shares": h.get("shares"),
                }
            )
        return out
    except ImportError:
        return parse_holdings_from_plan(plan_md)


def parse_holdings_from_plan(plan_md: str) -> list[dict]:
    """从 tomorrow_position_action_plan.md 的 ### 标题解析持仓（兜底）。"""
    holdings: list[dict] = []
    in_section = False
    for line in plan_md.splitlines():
        if "## 持仓逐只建议" in line:
            in_section = True
            continue
        if in_section and line.startswith("## ") and "持仓逐只" not in line:
            break
        m = re.match(r"###\s+(\d{6}\.[A-Z]{2})\s+(.+)", line.strip())
        if in_section and m:
            holdings.append({"ts_code": m.group(1), "name": m.group(2).strip(), "position_pct": None})
    return holdings


def parse_candidate_codes_from_plan(plan_md: str) -> list[str]:
    codes: list[str] = []
    in_section = False
    for line in plan_md.splitlines():
        if "## 未持仓候选" in line:
            in_section = True
            continue
        if in_section and line.startswith("## "):
            break
        m = re.search(r"(\d{6}\.[A-Z]{2})", line)
        if in_section and m:
            codes.append(m.group(1))
    return list(dict.fromkeys(codes))


def build_holdings_whitelist_block(holdings: list[dict]) -> str:
    if not holdings:
        return "（未能解析持仓白名单，请检查 generate_position_action_plan.py 或 plan.md）\n"
    lines = []
    for i, h in enumerate(holdings, 1):
        pct = h.get("position_pct")
        pct_s = f"，仓位约 {pct}%" if pct is not None else ""
        lines.append(f"{i}. **{h['ts_code']}** {h['name']}{pct_s}")
    return "\n".join(lines) + "\n"


def _matrix_block(df: pd.DataFrame, codes: set[str] | None = None) -> str:
    if df.empty:
        return "（象限矩阵为空）\n"
    work = df.copy()
    if codes and "ts_code" in work.columns:
        work = work[work["ts_code"].astype(str).isin(codes)]
    if work.empty:
        return "（无匹配代码的象限行）\n"
    cols = ["ts_code", "name", "score_v2", "fundamental_score", "quadrant_label"]
    cols = [c for c in cols if c in work.columns]
    work = work[cols].copy()
    if "quadrant_label" in work.columns:
        work["quadrant"] = work["quadrant_label"].map(
            lambda x: QUADRANT_LETTER.get(str(x), "?")
        )
    lines = [
        "| " + " | ".join(work.columns) + " |",
        "| " + " | ".join(["---"] * len(work.columns)) + " |",
    ]
    for _, row in work.iterrows():
        cells = []
        for c in work.columns:
            v = row[c]
            if pd.isna(v):
                cells.append("")
            elif isinstance(v, float):
                cells.append(f"{v:.4g}" if c != "fundamental_score" else f"{v:.1f}")
            else:
                cells.append(str(v))
        lines.append("| " + " | ".join(cells) + " |")
    n_a = int((work["quadrant"] == "A").sum()) if "quadrant" in work.columns else 0
    n_c = int((work["quadrant"] == "C").sum()) if "quadrant" in work.columns else 0
    return "\n".join(lines) + f"\n\n象限计数（简）：A={n_a} 只，C={n_c} 只。\n"


def _signal_block(df: pd.DataFrame | None, codes: set[str]) -> str:
    if df is None or df.empty or not codes:
        return "（未提供 signal_demo_all.csv 或无匹配代码）\n"
    cols = [
        "ts_code",
        "name",
        "score_v2",
        "ret_60d",
        "score_trend_60",
        "score_pullback_20",
        "vol_factor",
        "elastic_score",
        "bias_ma20",
    ]
    cols = [c for c in cols if c in df.columns]
    sub = df[df["ts_code"].astype(str).isin(codes)][cols].head(30)
    if sub.empty:
        return "（信号表无匹配持仓/候选代码）\n"
    return sub.to_string(index=False) + "\n"


def _codes_from_plan(plan_md: str) -> set[str]:
    return set(re.findall(r"\d{6}\.[A-Z]{2}", plan_md))


def _extract_holding_block(plan_md: str, ts_code: str) -> str:
    pattern = rf"###\s+{re.escape(ts_code)}\s+[^\n]+\n(.*?)(?=\n### |\n## |\Z)"
    m = re.search(pattern, plan_md, re.S)
    return m.group(1) if m else ""


def _map_plan_to_action(status: str, op: str, shares: int = 0, ts_code: str = "") -> str:
    """优先使用规则层已整手化的「已持仓操作」文案。"""
    from generate_position_action_plan import lot_aware_action_phrase

    op = (op or "").strip()
    status = (status or "").strip()
    if op and ("整笔卖出" in op or "减 1 手" in op or "仅 1 手" in op or "≥100" in op):
        return op
    return lot_aware_action_phrase(ts_code, shares, op, status)


def synthesize_holdings_action_section(plan_md: str, holdings: list[dict]) -> str:
    """从规则层 plan 逐只生成「持仓动作」，保证与白名单一致。"""
    lines: list[str] = []
    for h in holdings:
        code = h["ts_code"]
        name = h["name"]
        block = _extract_holding_block(plan_md, code)
        status_m = re.search(r"[-*]\s*当前状态[：:]\s*(.+)", block)
        op_m = re.search(r"已持仓操作[：:]\s*(.+)", block)
        role_m = re.search(r"[-*]\s*当前角色[：:]\s*(.+)", block)
        status = status_m.group(1).strip() if status_m else ""
        op = op_m.group(1).strip() if op_m else ""
        action = _map_plan_to_action(status, op, shares=int(h.get("shares") or 0), ts_code=code)
        bits: list[str] = []
        if status:
            bits.append(f"规则层「{status}」")
        if role_m:
            bits.append(f"角色「{role_m.group(1).strip()}」")
        reason = "，".join(bits) if bits else "与规则层持仓建议一致"
        lines.append(f"- **{code}** {name}：{action}。{reason}。")
    return "\n".join(lines)


def replace_markdown_section(text: str, title: str, body: str) -> str:
    """替换或插入 `## 标题` 小节（body 不含标题行）。"""
    block = f"{title}\n\n{body.strip()}\n"
    pattern = rf"{re.escape(title)}\s*\n.*?(?=\n## |\n---|\Z)"
    if re.search(pattern, text, re.S):
        return re.sub(pattern, block, text, count=1, flags=re.S)
    m = re.search(r"(## 明日总策略\s*\n.*?\n)(?=\n## |\Z)", text, re.S)
    if m:
        insert_at = m.end()
        return text[:insert_at] + "\n" + block + text[insert_at:]
    return text.rstrip() + "\n\n" + block


def validate_holdings_in_briefing(text: str, holding_codes: set[str]) -> list[str]:
    """检查「持仓动作」小节是否只含白名单代码。"""
    warnings: list[str] = []
    m = re.search(r"## 持仓动作\s*\n(.*?)(?=\n## |\Z)", text, re.S)
    if not m:
        warnings.append("未找到「## 持仓动作」小节")
        return warnings
    section = m.group(1)
    mentioned = set(re.findall(r"\d{6}\.[A-Z]{2}", section))
    extra = mentioned - holding_codes
    missing = holding_codes - mentioned
    if extra:
        warnings.append(f"持仓动作中出现非持仓代码: {', '.join(sorted(extra))}")
    if missing:
        warnings.append(f"持仓动作中遗漏: {', '.join(sorted(missing))}")
    return warnings


def load_matrix() -> tuple[pd.DataFrame | None, bool]:
    if not INPUT_MATRIX.exists():
        print(f"warning: 未找到象限矩阵 → {INPUT_MATRIX}")
        return None, False
    df = pd.read_csv(INPUT_MATRIX, encoding="utf-8-sig")
    df.columns = [c.lstrip("\ufeff") for c in df.columns]
    return df, True


def load_signal() -> tuple[pd.DataFrame | None, bool]:
    if not INPUT_SIGNAL.exists():
        print(f"warning: 未找到信号总表 → {INPUT_SIGNAL}")
        return None, False
    return pd.read_csv(INPUT_SIGNAL), True


def build_prompt() -> tuple[str, dict]:
    loaded: dict[str, bool] = {}

    plan_md, ok_plan = _read_optional_text(INPUT_PLAN_MD, "持仓操作建议 Markdown")
    loaded["tomorrow_position_action_plan.md"] = ok_plan

    if INPUT_PLAN_JSON.exists():
        loaded["tomorrow_position_action_plan.json"] = True
        print(f"（已存在可选 JSON：{INPUT_PLAN_JSON}，当前版本仅注入 Markdown）")
    else:
        loaded["tomorrow_position_action_plan.json"] = False

    holdings = get_holdings_list(plan_md if ok_plan else "")
    holding_codes = {h["ts_code"] for h in holdings}
    candidates = parse_candidate_codes_from_plan(plan_md) if ok_plan else []
    focus_codes = holding_codes | set(candidates)

    matrix_df, ok_matrix = load_matrix()
    loaded["trend_fund_matrix.csv"] = ok_matrix
    matrix_block = (
        _matrix_block(matrix_df, focus_codes)
        if matrix_df is not None
        else "（未提供象限矩阵）\n"
    )

    signal_df, ok_signal = load_signal()
    loaded["signal_demo_all.csv"] = ok_signal
    signal_block = _signal_block(signal_df, focus_codes)

    holdings_whitelist = build_holdings_whitelist_block(holdings)
    n_holdings = len(holdings)

    prompt = USER_PROMPT_TEMPLATE.format(
        n_holdings=n_holdings,
        holdings_whitelist=holdings_whitelist,
        plan_md=plan_md if ok_plan else "（未提供持仓操作建议）",
        matrix_block=matrix_block,
        signal_block=signal_block,
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
    )
    loaded["_holdings_n"] = n_holdings > 0
    return prompt, loaded, holdings


def write_failure(reason: str) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    body = f"# 明日操作简报（LLM 版）\n\nOllama 调用失败，本次未生成简报。\n\n{reason}\n"
    OUTPUT_MD.write_text(body, encoding="utf-8")
    print(f"已写入失败说明: {OUTPUT_MD}")


def main() -> None:
    print("ollama_position_briefing.py")
    print(f"OLLAMA_MODEL = {OLLAMA_MODEL}")

    prompt, loaded, holdings = build_prompt()
    holding_codes = {h["ts_code"] for h in holdings}
    print("\n当前持仓白名单（与 generate_position_action_plan.HOLDINGS 一致）:")
    for h in holdings:
        print(f"  {h['ts_code']} {h['name']}")

    print("\n输入文件状态:")
    for name, ok in loaded.items():
        if name.startswith("_"):
            continue
        print(f"  {'OK' if ok else '--'} {name}")

    if not loaded.get("tomorrow_position_action_plan.md") and not loaded.get("trend_fund_matrix.csv"):
        print("warning: 持仓建议与象限矩阵均缺失，仍将尝试调用 Ollama（上下文极少）")

    try:
        raw = ask_ollama(prompt)
    except requests.exceptions.RequestException as e:
        print(f"warning: Ollama 网络/超时错误: {e}")
        write_failure(str(e))
        sys.exit(0)
    except RuntimeError as e:
        print(f"warning: {e}")
        write_failure(str(e))
        sys.exit(0)
    except Exception as e:
        print(f"warning: Ollama 调用异常: {e}")
        write_failure(str(e))
        sys.exit(0)

    text = clean_briefing(raw)
    if not text.startswith("#"):
        text = "# 明日操作简报（LLM 版）\n\n" + text

    plan_md_for_holdings, _ = _read_optional_text(INPUT_PLAN_MD, "")
    if holdings and plan_md_for_holdings:
        holdings_body = synthesize_holdings_action_section(plan_md_for_holdings, holdings)
        text = replace_markdown_section(text, "## 持仓动作", holdings_body)
        print(f"\n已用规则层 plan 覆盖「持仓动作」小节（与白名单 {len(holdings)} 只一致）")

    val_warnings = validate_holdings_in_briefing(text, holding_codes)
    if val_warnings:
        print("\nwarning: 简报持仓校验未通过:")
        for w in val_warnings:
            print(f"  - {w}")
        audit = "\n".join(f"- ⚠ {w}" for w in val_warnings)
        text += (
            f"\n\n## 校验提示（自动生成）\n\n"
            f"以下持仓白名单供对照（共 {len(holdings)} 只）：\n"
            + "\n".join(f"- {h['ts_code']} {h['name']}" for h in holdings)
            + f"\n\n{audit}\n"
            + "\n请重新运行 `python ollama_position_briefing.py`；若仍幻觉，可下调 temperature 或换模型。\n"
        )

    footer = (
        f"\n\n---\n\n"
        f"> 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')} | "
        f"模型：{OLLAMA_MODEL} | 持仓白名单 {len(holdings)} 只 | 旁路解读，不构成交易指令\n"
    )
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_MD.write_text(text + footer, encoding="utf-8")
    print(f"\n已写入: {OUTPUT_MD}")
    print(f"篇幅约 {len(text)} 字符")


if __name__ == "__main__":
    main()
