# -*- coding: utf-8 -*-
"""
pkg/factor — 因子研究共享层
===========================
抽取自 factor_lab.py / factor_tradeable_frontier.py / factor_capacity_test.py
三份互相重复的实现（三者各复制了一份 month_end_dates / forward_returns /
build_factors 骨架）。新代码一律走本包，不要再复制第四份。

模块职责：
  panel    数据面板：收益矩阵、日频字段、月末日期、T+1 前瞻收益
  atoms    原子层：基础字段 + 有经济含义的语义原子
  ops      算子层：时序算子 / 截面算子 / 交互算子
  evaluate 评估层：RankIC、分层、成本后裁定、冗余矩阵

口径铁律（与既有生产脚本一致，勿改）：
  1. 信号日 d 的因子只用 <= d 的数据
  2. 前瞻收益从 d 的【下一交易日】起算（T+1），杜绝前视
  3. 收益矩阵先过 data_hygiene.clean_ret_matrix
"""
from __future__ import annotations

__all__ = ["panel", "atoms", "ops", "evaluate"]
