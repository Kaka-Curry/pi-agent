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

# 代理绕过（必需，勿删）
# Tushare Pro 走明文 HTTP（http://api.tushare.pro）。本机若开启系统代理
# （Clash 类，127.0.0.1:7899），明文 HTTP 经代理转发时响应体可能被污染：
# 正文开头混入上游状态行/响应头，requests 解析即报
#   Expecting value: line 1 column 1 (char 0)
# 这里把 tushare 域名加入 no_proxy，保证任何调用方都直连。
TUSHARE_NO_PROXY_HOSTS = ("api.tushare.pro", "api.waditu.com")


def ensure_tushare_no_proxy() -> None:
    """幂等地把 Tushare 域名加入 NO_PROXY / no_proxy。"""
    for var in ("NO_PROXY", "no_proxy"):
        hosts = [h.strip() for h in os.environ.get(var, "").split(",") if h.strip()]
        for host in TUSHARE_NO_PROXY_HOSTS:
            if host not in hosts:
                hosts.append(host)
        os.environ[var] = ",".join(hosts)


ensure_tushare_no_proxy()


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
