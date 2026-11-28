"""A股交易单位合规单一事实源（lot guard）。

问题背景
--------
复盘/调仓建议里反复出现「破均线→减半100股」这类错误：科创板(688)最低交易单位
200股、持仓200股时根本不能减半；主板/创业板最低100股、持仓100股(1手)也不能减半。
历史上该规则只在 scoring_config.check_sell_feasibility 与 generate_comprehensive_review_v3
里实现，却没接到「每日复盘」这条真正产出防御线的路径，导致每次复盘都重新自由生成、
反复踩同一个坑。

本模块是**唯一**权威来源：所有产出「减半/减仓/清仓」建议的代码与叙述都必须先过这里。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"

STAR_MIN = 200   # 科创板最低买入/保留单位
MAIN_MIN = 100   # 主板/创业板/北交所最低单位


def board_of(ts_code: str) -> str:
    """返回 'star' | 'bse' | 'cyb' | 'main'。"""
    c = str(ts_code).split(".")[0]
    if c.startswith("688"):
        return "star"
    if c.startswith("8"):          # 北交所 83/87/92 开头
        return "bse"
    if c.startswith("30"):         # 创业板
        return "cyb"
    return "main"


def min_unit(ts_code: str) -> int:
    return STAR_MIN if board_of(ts_code) == "star" else MAIN_MIN


def board_label(ts_code: str) -> str:
    return {"star": "科创板(688)", "bse": "北交所", "cyb": "创业板(300)",
            "main": "主板"}[board_of(ts_code)]


def feasible_sell_actions(ts_code: str, shares: int) -> list[str]:
    """返回该持仓**唯一合规**的卖出动作清单（人类可读）。

    规则：
    - 科创板持仓 == 200 股（最低单位）：只能全清或不动，不可减半。
    - 科创板持仓 >  200 股：可减至保留200股，或全清。
    - 科创板持仓 <  200 股（零股）：只能一次性全清。
    - 其他板块持仓 <= 100 股（1手）：只能全清或不动，不可减半。
    - 其他板块持仓 >  100 股：可减至保留100股，或全清。
    """
    b = board_of(ts_code)
    if b == "star":
        if shares <= STAR_MIN:
            return [f"全清{shares}股", "持有不动（最低单位不拆）"]
        return [f"减{shares - STAR_MIN}股保留{STAR_MIN}股", f"全清{shares}股"]
    # 主板/创业板/北交所
    if shares <= MAIN_MIN:
        return [f"全清{shares}股", "持有不动（1手不拆）"]
    return [f"减{shares - MAIN_MIN}股保留{MAIN_MIN}股", f"全清{shares}股"]


def compliant_action_line(ts_code: str, shares: int) -> str:
    """可直接拼进复盘 Markdown 的合规提示行。"""
    acts = " / ".join(feasible_sell_actions(ts_code, shares))
    return (f"⚠ 交易单位合规：{board_label(ts_code)}最低{STAR_MIN if board_of(ts_code)=='star' else MAIN_MIN}股"
            f"→ 本仓{shares}股，减仓仅可：{acts}")


def lot_safe_weight_cut(
    ts_code: str,
    shares: int | None,
    target_w: float,
    cut_mult: float,
    reason: str,
) -> tuple[float, str]:
    """把「权重减半」翻译成合规手数。最低单位仓不改权重、禁止出现减半二字（「不可减半」除外）。"""
    if shares is None or shares <= 0:
        return target_w, f"{reason}→观察（缺手数，禁止写减半）"
    mu = min_unit(ts_code)
    if shares <= mu:
        acts = " / ".join(feasible_sell_actions(ts_code, shares))
        return target_w, (
            f"{reason}→观察不拆手（{board_label(ts_code)}{shares}股不可减半；仅可 {acts}）"
        )
    sell = shares - mu
    return cut_mult * target_w, f"{reason}→减{sell}股留{mu}股"


def _load_holdings(path: Path | None = None) -> dict:
    """读取持仓文件。

    2026-09-03 修正：原 `except Exception: return {}` 会静默返回空。
    后果是 lot_guard 找不到该持仓 → `lot_safe_weight_cut` 走
    "缺手数，禁止写减半" 分支，**看起来像"用户没填股数"，实际是文件读不了**——
    排查方向会被带偏。现改为显式告警，让"数据缺失"和"真的没持仓"可区分。
    """
    p = path or HOLDINGS_PATH
    if not p.exists():
        print(f"[lot_guard] ⚠️ 持仓文件不存在：{p} → 合规校验无法覆盖任何持仓")
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        print(
            f"[lot_guard] ⚠️ 持仓文件解析失败（{type(exc).__name__}: {exc}）→ {p}\n"
            f"            合规校验**未生效**，请勿据此下单；先修复 {p}"
        )
        return {}


def _iter_holdings(data: dict) -> list[dict]:
    """兼容两种结构：顶层 holdings[]，或 aggressive/stable 账户对象各含 holdings[]。"""
    out: list[dict] = []
    if isinstance(data.get("holdings"), list):
        out.extend(data["holdings"])
    for acct in ("aggressive", "stable", "robust", "conservative"):
        a = data.get(acct)
        if isinstance(a, dict) and isinstance(a.get("holdings"), list):
            out.extend(a["holdings"])
    return out


def holdings_shares_map(path: Path | None = None) -> dict[str, dict]:
    """ts_code(去后缀) -> {shares, name, ts_code}。"""
    data = _load_holdings(path)
    out: dict[str, dict] = {}
    for h in _iter_holdings(data):
        code = str(h.get("ts_code", "")).split(".")[0]
        out[code] = {"shares": int(h.get("shares", 0)),
                     "name": h.get("name", code),
                     "ts_code": h.get("ts_code", code)}
    return out


# ----- 复盘 Markdown 后处理闸：任何不合规的减半/减仓/清仓都会被强制改写 -----

_SELL_VERB = r"(减半\d*\s*股?|减仓|减\s*\d+\s*股|减\s*半|清仓\d*\s*股?)"
_CODE_RE = re.compile(r"(\d{6})\.(SH|SZ|BJ)", re.I)
_CORRECTIONS: list[tuple[str, str, str]] = []   # 记录被改写的条目，供打印


def _targets_in_line(line: str, holdings: dict[str, dict]) -> list[tuple[str, dict]]:
    """当前持仓名/代码，以及行内 6 位代码（已清仓名也能拦 688 减半）。"""
    found: list[tuple[str, dict]] = []
    seen: set[str] = set()
    for code, info in holdings.items():
        if info["name"] in line or code in line:
            found.append((code, info))
            seen.add(code)
    for m in _CODE_RE.finditer(line):
        c6 = m.group(1)
        if c6 in seen:
            continue
        info = holdings.get(c6) or {
            "shares": STAR_MIN if c6.startswith("688") else MAIN_MIN,
            "name": c6,
            "ts_code": c6,
        }
        found.append((c6, info))
        seen.add(c6)
    return found


def validate_recap_lots(recap_md: str, path: Path | None = None) -> str:
    """扫描复盘文本，对每只持仓出现的「减半/减仓」等不合规动作强制改写为合规动作。

    返回改写后的文本；并通过 `last_corrections()` 暴露被改写的条目。
    """
    _CORRECTIONS.clear()
    holdings = holdings_shares_map(path)
    lines = recap_md.split("\n")
    for i, line in enumerate(lines):
        if "减半" not in line and not re.search(_SELL_VERB, line):
            continue
        for code, info in _targets_in_line(line, holdings):
            if _is_feasible_in_line(code, int(info["shares"]), line):
                continue
            acts = " / ".join(feasible_sell_actions(code, int(info["shares"])))
            name = info.get("name") or code
            note = (f"  ❌[合规修正] {name} 持仓{info['shares']}股"
                    f"（{board_label(code)}最低"
                    f"{STAR_MIN if board_of(code)=='star' else MAIN_MIN}股），"
                    f"不可减半/部分减，仅可：{acts}")
            cleaned = re.sub(r"弹性转黄→减半", "弹性转黄→观察不拆手（不可减半）", line)
            cleaned = re.sub(r"长期破位→减半", "长期破位→观察不拆手（不可减半）", cleaned)
            cleaned = re.sub(r"破则?减半\d*\s*股?", "破则按下方合规动作处理", cleaned)
            cleaned = re.sub(r"(?<!不可)减半", "不可减半", cleaned)
            cleaned = re.sub(r"(不可)+减半", "不可减半", cleaned)
            lines[i] = cleaned + note
            _CORRECTIONS.append((str(name), line.strip(), acts))
            break
    text = "\n".join(lines)
    text = re.sub(r"(不可)+减半", "不可减半", text)
    cleaned_lines = []
    for line in text.split("\n"):
        head = line.split("❌[合规修正]")[0]
        if "❌[合规修正]" in line and not _bare_half(head):
            line = head.rstrip()
        cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


def _bare_half(line: str) -> bool:
    """是否出现需要改写的「减半」（「不可减半」除外）。"""
    return "减半" in line.replace("不可减半", "")


def _is_feasible_in_line(ts_code: str, shares: int, line: str) -> bool:
    """粗略判断该行建议是否合规：若出现「减半」且持仓为最低单位→不合规。"""
    min_u = min_unit(ts_code)
    if _bare_half(line) and shares <= min_u:
        return False
    if _bare_half(line) and board_of(ts_code) == "star" and shares <= STAR_MIN:
        return False
    m = re.search(r"减\s*(\d+)\s*股", line)
    if m:
        sell = int(m.group(1))
        if shares - sell < min_u and shares - sell > 0:
            return False
    return True


def last_corrections() -> list[tuple[str, str, str]]:
    return list(_CORRECTIONS)
