# -*- coding: utf-8 -*-
"""按 ts_code 数字序号排序 universe.py 中的 CANDIDATE_STOCKS（去重保留首条）。"""

from __future__ import annotations

import ast
import re
from pathlib import Path

UNIVERSE_PATH = Path(__file__).resolve().parent / "universe.py"
MARKER_START = "CANDIDATE_STOCKS = ["
MARKER_END = "\n]\n\nCANDIDATE_TS_CODES"


def _sort_key(item: tuple[str, str]) -> tuple[int, str]:
    code, _ = item
    num, exch = code.split(".")
    return int(num), exch


def load_stocks(text: str) -> list[tuple[str, str]]:
    start = text.index(MARKER_START) + len(MARKER_START)
    end = text.index(MARKER_END, start)
    block = text[start:end]
    return ast.literal_eval("[" + block + "]")


def dedupe_stocks(stocks: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], list[str]]:
    seen: set[str] = set()
    unique: list[tuple[str, str]] = []
    dups: list[str] = []
    for code, name in stocks:
        if code in seen:
            dups.append(code)
            continue
        seen.add(code)
        unique.append((code, name))
    return unique, dups


def format_stocks(stocks: list[tuple[str, str]]) -> str:
    lines = [f'    ("{code}", "{name}"),' for code, name in stocks]
    return "\n".join(lines) + "\n"


def rewrite_universe(stocks: list[tuple[str, str]]) -> None:
    text = UNIVERSE_PATH.read_text(encoding="utf-8")
    start = text.index(MARKER_START) + len(MARKER_START)
    end = text.index(MARKER_END, start)
    new_block = "\n" + format_stocks(stocks)
    UNIVERSE_PATH.write_text(text[:start] + new_block + text[end:], encoding="utf-8")


def main() -> None:
    text = UNIVERSE_PATH.read_text(encoding="utf-8")
    raw = load_stocks(text)
    stocks, dups = dedupe_stocks(raw)
    sorted_stocks = sorted(stocks, key=_sort_key)
    rewrite_universe(sorted_stocks)
    print(f"已排序 {len(sorted_stocks)} 只（原始 {len(raw)} 条）")
    if dups:
        print(f"已去重: {', '.join(dups)}")


if __name__ == "__main__":
    main()
