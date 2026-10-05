#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pkg/minute — 分钟级（日内）数据层
=================================
为什么有这一层（2026-09-27）：
  日频截面范式已两轮独立证伪（本轮因子发现 + 09-15 全A 375万行），
  路径指向分钟级/日内形态。但仓库里读分钟数据的代码全是【根目录一次性脚本】，
  且各自硬编码 sqlite 路径与列名，没有一个可复用的读入口：
    intraday_15m_factor_ic.py  -> 读 data/minute_bars_15/*.csv（另一套数据源）
    intraday_15m_validate.py   -> 读 pool_min15.sqlite
    intraday_perstock_analysis -> 读 pool_min15.sqlite
    （dyn_min15.sqlite 这个 1166 只 / 207 万行的大库，pkg 内【无人读取】）

本层只做两件事：
  1. reader    —— 统一读入口 + 单位归一 + 覆盖度过滤（含全部已知数据缺陷的处理）
  2. fingerprint —— 逐日日内指纹 + 吸筹期前窗聚合（固定时点，无次日信息）

audit-only：本层不写任何生产文件、不改主分链。
"""
from . import fingerprint, reader  # noqa: F401

__all__ = ["reader", "fingerprint"]
