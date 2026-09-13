# -*- coding: utf-8 -*-
"""
Tushare Token 统一读取（勿硬编码到源码）。

读取顺序：
  1. 环境变量 TUSHARE_TOKEN
  2. 项目根目录 tushare_token.txt（单行，无引号）

配置示例（终端一次即可）：
  echo '你的token' > tushare_token.txt
  # 或写入 shell 配置：
  echo "export TUSHARE_TOKEN='你的token'" >> ~/.zshrc && source ~/.zshrc
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TUSHARE_KEY_FILE = ROOT / "tushare_token.txt"


def get_tushare_token() -> str:
    """返回 Tushare Token，优先环境变量，其次 tushare_token.txt。"""
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if token:
        return token
    if TUSHARE_KEY_FILE.is_file():
        text = TUSHARE_KEY_FILE.read_text(encoding="utf-8").strip()
        if text and not text.startswith("#"):
            return text
    return ""


def tushare_configured() -> bool:
    return bool(get_tushare_token())


def tushare_config_hint() -> str:
    return (
        f"未检测到 Tushare Token。请在终端配置后重试：\n\n"
        f"方式一（推荐，仅本项目）：\n"
        f"  cd \"{ROOT}\"\n"
        f"  echo '你的token' > tushare_token.txt\n\n"
        f"方式二（全局环境变量）：\n"
        f"  echo \"export TUSHARE_TOKEN='你的token'\" >> ~/.zshrc\n"
        f"  source ~/.zshrc"
    )
