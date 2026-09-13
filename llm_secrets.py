# -*- coding: utf-8 -*-
"""
本机 LLM API 密钥（勿提交 Git）。

读取顺序：
  1. 环境变量 DEEPSEEK_API_KEY
  2. 项目根目录 deepseek_api_key.txt（单行，无引号）

模型 / 端点（可选环境变量覆盖）：
  DEEPSEEK_MODEL       默认 deepseek-v4-pro
  DEEPSEEK_BASE_URL    默认 https://api.deepseek.com

配置示例（终端一次即可）：
  echo 'sk-你的key' > deepseek_api_key.txt
  # 或写入 shell 配置：
  echo \"export DEEPSEEK_API_KEY='sk-你的key'\" >> ~/.zshrc && source ~/.zshrc
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEEPSEEK_KEY_FILE = ROOT / "deepseek_api_key.txt"
DEEPSEEK_DEFAULT_MODEL = "deepseek-v4-pro"
DEEPSEEK_DEFAULT_BASE_URL = "https://api.deepseek.com"

DEEPSEEK_MODEL_OPTIONS: dict[str, str] = {
    "deepseek-v4-pro": "V4 Pro（更强，较贵）",
    "deepseek-v4-flash": "V4 Flash（更快，更省）",
}


def deepseek_model_locked() -> bool:
    """环境变量 DEEPSEEK_MODEL 已设置时，看板不可切换。"""
    return bool(os.environ.get("DEEPSEEK_MODEL", "").strip())


def resolve_deepseek_model(ui_choice: str | None = None) -> str:
    locked = os.environ.get("DEEPSEEK_MODEL", "").strip()
    if locked:
        return locked
    if ui_choice and ui_choice in DEEPSEEK_MODEL_OPTIONS:
        return ui_choice
    return DEEPSEEK_DEFAULT_MODEL


def get_deepseek_api_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    if DEEPSEEK_KEY_FILE.is_file():
        text = DEEPSEEK_KEY_FILE.read_text(encoding="utf-8").strip()
        if text and not text.startswith("#"):
            return text
    return ""


def get_deepseek_model() -> str:
    model = os.environ.get("DEEPSEEK_MODEL", DEEPSEEK_DEFAULT_MODEL).strip()
    return model or DEEPSEEK_DEFAULT_MODEL


def get_deepseek_base_url() -> str:
    url = os.environ.get("DEEPSEEK_BASE_URL", DEEPSEEK_DEFAULT_BASE_URL).strip()
    return url or DEEPSEEK_DEFAULT_BASE_URL


def deepseek_configured() -> bool:
    return bool(get_deepseek_api_key())


def deepseek_config_hint() -> str:
    return (
        f"未检测到 DeepSeek Key。请在终端配置后重启看板：\n\n"
        f"方式一（推荐，仅本项目）：\n"
        f"  cd \"{ROOT}\"\n"
        f"  echo 'sk-你的key' > deepseek_api_key.txt\n\n"
        f"方式二（全局环境变量）：\n"
        f"  echo \"export DEEPSEEK_API_KEY='sk-你的key'\" >> ~/.zshrc\n"
        f"  source ~/.zshrc"
    )
