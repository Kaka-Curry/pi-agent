# -*- coding: utf-8 -*-
"""本机 Ollama HTTP 客户端（共用）。"""

from __future__ import annotations

import json
import os
from typing import Any

import requests

_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
if not _HOST.startswith("http"):
    _HOST = f"http://{_HOST}"
DEFAULT_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:14b")
DEFAULT_TIMEOUT = int(os.environ.get("OLLAMA_TIMEOUT_SEC", "300"))


def base_url() -> str:
    return _HOST


def tags_url() -> str:
    return f"{base_url()}/api/tags"


def is_up(timeout: float = 3.0) -> bool:
    try:
        return requests.get(tags_url(), timeout=timeout).ok
    except requests.RequestException:
        return False


def generate(
    prompt: str,
    *,
    system: str = "",
    model: str | None = None,
    temperature: float = 0.3,
    timeout: int | None = None,
) -> str:
    body: dict[str, Any] = {
        "model": model or DEFAULT_MODEL,
        "prompt": prompt if not system else f"{system}\n\n{prompt}",
        "stream": False,
        "think": False,  # qwen3 thinking models: keep lens latency low
        "options": {"temperature": temperature},
    }
    resp = requests.post(
        f"{base_url()}/api/generate",
        json=body,
        timeout=timeout or DEFAULT_TIMEOUT,
    )
    resp.raise_for_status()
    return str(resp.json().get("response", "")).strip()


def chat(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float = 0.3,
    timeout: int | None = None,
) -> str:
    try:
        resp = requests.post(
            f"{base_url()}/v1/chat/completions",
            json={
                "model": model or DEFAULT_MODEL,
                "messages": messages,
                "temperature": temperature,
            },
            headers={"Authorization": "Bearer ollama"},
            timeout=timeout or DEFAULT_TIMEOUT,
        )
        if resp.ok:
            return str(resp.json()["choices"][0]["message"]["content"]).strip()
    except (requests.RequestException, KeyError, IndexError, json.JSONDecodeError, TypeError):
        pass
    resp = requests.post(
        f"{base_url()}/api/chat",
        json={
            "model": model or DEFAULT_MODEL,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature},
        },
        timeout=timeout or DEFAULT_TIMEOUT,
    )
    resp.raise_for_status()
    data = resp.json()
    if "message" in data:
        return str(data["message"].get("content", "")).strip()
    return str(data.get("response", "")).strip()
