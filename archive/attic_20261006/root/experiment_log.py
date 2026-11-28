# -*- coding: utf-8 -*-
"""
实验信号标记规范（EXP-008）。

规则：
1. 实验输出文件统一使用 EXP_ 前缀
2. 每次实验运行写入一条日志到 output/experiment_log.jsonl
3. 日志包含：实验ID、时间、代码版本(git SHA)、参数、输出文件、结果摘要

用法:
    from experiment_log import log_experiment, EXP_PREFIX

    # 在实验脚本中
    log_experiment(
        exp_id="EXP-007",
        description="分板块权重实验 - 创业板 rhythm 降权",
        params={"board": "chinext", "rhythm_w": 0.30},
        output_files=["output/EXP_EXP-007_chinext_top10_20260808.csv"],
        result_summary={"win_rate_3d": 0.62, "sharpe": 1.1},
    )
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

EXP_PREFIX = "EXP_"
LOG_PATH = Path(__file__).resolve().parent / "output" / "experiment_log.jsonl"


def _git_sha() -> str:
    """获取当前 Git commit SHA（短）。"""
    try:
        import subprocess
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            cwd=Path(__file__).resolve().parent.parent,
        )
        return result.stdout.strip() if result.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def log_experiment(
    *,
    exp_id: str,
    description: str,
    params: dict[str, Any] | None = None,
    output_files: list[str] | None = None,
    result_summary: dict[str, Any] | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """
    记录一次实验运行到 experiment_log.jsonl。

    返回写入的日志条目。
    """
    entry = {
        "exp_id": exp_id,
        "timestamp": datetime.now().isoformat(),
        "git_sha": _git_sha(),
        "description": description,
        "params": params or {},
        "output_files": output_files or [],
        "result_summary": result_summary or {},
        "notes": notes,
    }

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return entry


def read_experiment_log(exp_id: str | None = None) -> list[dict[str, Any]]:
    """
    读取实验日志。

    Args:
        exp_id: 若指定，只返回该实验ID的记录；否则返回全部。
    """
    if not LOG_PATH.exists():
        return []
    entries = []
    for line in LOG_PATH.read_text(encoding="utf-8").strip().split("\n"):
        if not line:
            continue
        try:
            entry = json.loads(line)
            if exp_id is None or entry.get("exp_id") == exp_id:
                entries.append(entry)
        except json.JSONDecodeError:
            continue
    return entries


def make_exp_filename(exp_id: str, base_name: str, date_str: str = "") -> str:
    """
    生成实验输出文件名。

    格式: EXP_{exp_id}_{base_name}_{date}.ext

    Examples:
        >>> make_exp_filename("EXP-007", "top10", "20260808")
        'EXP_EXP-007_top10_20260808.csv'
        >>> make_exp_filename("EXP-009", "ollama_eval")
        'EXP_EXP-009_ollama_eval.json'
    """
    parts = [EXP_PREFIX, exp_id, "_", base_name]
    if date_str:
        parts.extend(["_", date_str])
    # 确定扩展名
    if not any(base_name.endswith(ext) for ext in (".csv", ".json", ".md", ".txt")):
        parts.append(".csv")  # 默认 .csv
    name = "".join(parts)
    # 去除可能的双下划线
    name = name.replace("__", "_")
    return name


if __name__ == "__main__":
    # 自测
    print("EXP_PREFIX:", EXP_PREFIX)
    print("LOG_PATH:", LOG_PATH)
    print("make_exp_filename:", make_exp_filename("EXP-007", "top10", "20260808"))
    print("make_exp_filename:", make_exp_filename("EXP-009", "ollama_eval.json"))
    print("git_sha:", _git_sha())
