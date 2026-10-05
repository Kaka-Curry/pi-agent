# -*- coding: utf-8 -*-
"""
pkg/discovery — 因子发现层
==========================
对齐顶层设计的第三层：通过表达式搜索发现复合因子。

三层分解：
  原子层 pkg/factor/atoms     基础字段 + 语义原子（叶子）
  算子层 pkg/factor/ops       时序 / 截面 / 交互算子
  表达式层 本包               表达式树 + 搜索 + 目标函数

铁律（不可违反）：
  1. audit-only。本包产物一律写 output/factor_discovery/，绝不写回 score_v3
     主分链，也不进 feedback/ 的晋升通道。任何晋升须单独决策 + Kaka 确认。
  2. 目标函数不用 ICIR 主导。ICIR 是秩相关，对尾部收益不敏感，与收益最大化
     目标不一致。详见 objective.py 顶部说明。
  3. 防未来函数：算子只用 rolling/shift 向过去看；收益一律 T+1 起算。
"""
from __future__ import annotations

__all__ = ["expression", "objective", "search"]
