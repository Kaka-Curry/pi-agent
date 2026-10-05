#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pkg/discovery/expression.py — 表达式层（树 + 编译 + 合法性与复杂度约束）
=====================================================================
表达式表示（嵌套元组）：
    叶子      ("atom", "close")
    一元时序  ("ts_mean", <expr>, 20)
    一元截面  ("cs_rank", <expr>)
    一元元素  ("neg", <expr>)
    二元元素  ("div", <expr>, <expr>)
    二元时序  ("ts_corr", <expr>, <expr>, 60)

设计约束（抑制「公式挖矿」，对应设计里的「复杂度惩罚」）：
  - 节点数硬上限 max_nodes（默认 6）
  - 窗口只能取 WINDOWS 中的值（有限搜索空间，也便于去重）
  - 禁止裸常数叶子（避免 (close>0)*1 这类无信息表达式）
  - 表达式必须可编译为 DataFrame 且覆盖率足够

防未来函数：
  本模块只调用 pkg/factor/ops 的算子，全部基于 rolling/shift。
  自身不含任何前视逻辑；窗口参数一律非负。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..factor import ops as O

WINDOWS = [5, 10, 20, 60, 120]
MAX_NODES = 6

UNARY_TS = list(O.UNARY_TS)
UNARY_CS = list(O.UNARY_CS)
UNARY_ELEM = list(O.UNARY_ELEM)
BINARY_ELEM = list(O.BINARY_ELEM)
BINARY_TS = list(O.BINARY_TS)
ALL_UNARY = UNARY_TS + UNARY_CS + UNARY_ELEM


# ================================================================ 结构工具
def children(expr) -> list:
    if not isinstance(expr, tuple) or expr[0] not in O.OPS_REGISTRY:
        return []
    kind = O.OPS_REGISTRY[expr[0]]["kind"]
    if kind in ("ts", "cs", "elem"):
        return [expr[1]]
    return [expr[1], expr[2]]


def node_count(expr) -> int:
    if not isinstance(expr, tuple) or expr[0] not in O.OPS_REGISTRY:
        return 1
    return 1 + sum(node_count(c) for c in children(expr))


def window_count(expr) -> int:
    """
    窗口总数（用于复杂度惩罚）。

    ⚠️ 修过的 bug（2026-09-27）：原先 ts 分支写成 `return window_count(expr[1])`，
    漏了算子自身的 "+1"，导致所有一元时序算子的窗口都不计数，
    复杂度系统性偏低 → 复杂度惩罚形同虚设。
    是靠「手算复算报告里的 score」发现的：报告 score 与手算差 0.006，
    恰好等于 0.012 × 0.5（少算了一个窗口）。
    回归测试见 tests/test_factor_discovery_no_lookahead.py::test_window_count_counts_ts_operators
    """
    if isinstance(expr, tuple) and expr[0] in O.OPS_REGISTRY:
        k = O.OPS_REGISTRY[expr[0]]["kind"]
        if k == "bin_ts":
            return 1 + window_count(expr[1]) + window_count(expr[2])
        if k == "ts":
            return 1 + window_count(expr[1])
        return window_count(expr[1])
    return 0


def complexity(expr) -> float:
    """用于惩罚项：节点数 + 0.5×窗口数（窗口越多越像过拟合雕琢）。"""
    return node_count(expr) + 0.5 * window_count(expr)


def to_str(expr) -> str:
    """可读表达式字符串。"""
    if not isinstance(expr, tuple):
        return str(expr)
    op = expr[0]
    if op == "atom":
        return expr[1]
    if op not in O.OPS_REGISTRY:
        return str(expr)
    kind = O.OPS_REGISTRY[op]["kind"]
    if kind in ("ts", "cs", "elem"):
        return f"{op}({to_str(expr[1])},{expr[2]})" if kind == "ts" \
            else f"{op}({to_str(expr[1])})"
    if kind == "bin_ts":
        return f"{op}({to_str(expr[1])},{to_str(expr[2])},{expr[3]})"
    return f"{op}({to_str(expr[1])},{to_str(expr[2])})"


def _split_top(s: str) -> list:
    """按【顶层】逗号切分（忽略括号内的逗号）。"""
    parts, depth, cur = [], 0, []
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return [x.strip() for x in parts]


def parse_expr(s: str):
    """
    把 to_str 的输出解析回表达式树。**只解析本模块自己产出的格式**
    （`op(a,b)` / `op(a,b,w)` / `op(a)` / 原子名），不是通用表达式解析器。

    存在的理由（2026-09-27）：报告里只存 expr 字符串，但复演历史候选
    （换中性化基准集重评、做阈值扫描、做零假设对照）都需要把字符串变回树。
    没有它就只能把历史候选重搜一遍，那是不可比的做法。

    ⚠️ 叶子必须返回 ("atom", name) 而不是裸字符串 name：
      裸字符串交给 compile_expr 会走 to_key(str) → repr，最后静默返回 None，
      表现为「所有候选都编译失败」而不是报错。这个坑已踩过一次。
    """
    s = str(s).strip()
    i = s.find("(")
    if i < 0:
        return ("atom", s)
    if not s.endswith(")"):
        raise ValueError(f"表达式括号不匹配：{s}")
    op = s[:i]
    if op not in O.OPS_REGISTRY:
        raise ValueError(f"未知算子 {op}：{s}")
    args = _split_top(s[i + 1:-1])
    kind = O.OPS_REGISTRY[op]["kind"]
    if kind in ("cs", "elem"):
        return (op, parse_expr(args[0]))
    if kind == "ts":
        return (op, parse_expr(args[0]), int(args[1]))
    if kind == "bin_ts":
        return (op, parse_expr(args[0]), parse_expr(args[1]), int(args[2]))
    return (op, parse_expr(args[0]), parse_expr(args[1]))


def to_key(expr) -> str:
    """规范化 key：交换律算子内部排序，使 add(a,b) 与 add(b,a) 视为同一表达式。"""
    if not isinstance(expr, tuple):
        return str(expr)
    op = expr[0]
    if op == "atom":
        return f"atom:{expr[1]}"
    if op not in O.OPS_REGISTRY:
        return repr(expr)
    kind = O.OPS_REGISTRY[op]["kind"]
    if kind == "ts":
        # ⚠️ 必须带上窗口，不能只写 f"{op}({to_key(expr[1])})"。
        # 2026-09-27 实测的严重缺陷：漏掉窗口后
        #   to_key(ts_max(circ_mv,20)) == to_key(ts_max(circ_mv,120)) == "ts_max(atom:circ_mv)"
        # 而 compile_expr 的缓存与 run_search 的 evaluated 都按这个 key 索引，
        # 后果是：
        #   1. 同一 (算子, 参数) 的不同窗口【共用一个缓存条目】——
        #      后编译的窗口会拿到先编译窗口的【数据】，不是性能问题而是数据错误；
        #   2. 评估结果同样撞车，某个窗口的报告绩效其实是另一个窗口的。
        # 证据：ts_max(circ_mv,120) 在报告里记 11.31%，用空缓存重算是 17.13%。
        # 注意 bin_ts 那一支【本来就带窗口】——这个不对称正是漏写的证据，
        # 不是设计选择。所有 kind=="ts" 的算子都受影响：
        # ts_max/ts_min/ts_mean/ts_std/ts_skew/ts_sum/ts_rank/decay_linear/
        # delta/pct_change/ts_corr(非 bin_ts 形式不存在) 等。
        return f"{op}({to_key(expr[1])},{expr[2]})"
    if kind in ("cs", "elem"):
        return f"{op}({to_key(expr[1])})"
    if kind == "bin_ts":
        a, b = sorted([to_key(expr[1]), to_key(expr[2])])
        return f"{op}({a},{b},{expr[3]})"
    if op in ("add", "mul"):  # 交换律
        a, b = sorted([to_key(expr[1]), to_key(expr[2])])
        return f"{op}({a},{b})"
    return f"{op}({to_key(expr[1])},{to_key(expr[2])})"


# ================================================================ 合法性
# 自反常量算子：f(x, x) 数学上恒等于常数（不是「可能」而是「必然」）。
#   ts_corr(x, x, w) ≡ 1      sub(x, x) ≡ 0      div(x, x) ≡ 1
# 之所以必须在这里拦掉（2026-09-27 实测）：这类表达式在双精度下并非
# 精确常数，而是 1 ± 1e-12 的浮点噪声，于是 TopK 的 nlargest(k) 会
# 忠实地挑出「浮点尾数最大的 k 只」——一个信息量为零的表达式因此
# 拿到了一份看似正常的回测（实测通过全部硬约束、候选中排第 3、
# 净年化 24.5%）。在生成阶段就拒绝比在评估阶段拒绝便宜一万倍。
SELF_CONST_OPS = frozenset({"ts_corr", "sub", "div"})


def _self_constant(expr) -> bool:
    """递归检查是否存在 f(x, x)（f 为自反常量算子）。"""
    if not isinstance(expr, tuple):
        return False
    if expr[0] in SELF_CONST_OPS and len(expr) >= 3:
        try:
            if to_str(expr[1]) == to_str(expr[2]):
                return True
        except (IndexError, TypeError):
            pass
    for c in expr[1:]:
        if isinstance(c, tuple) and _self_constant(c):
            return True
    return False


def validate(expr, atom_names, max_nodes: int = MAX_NODES) -> tuple[bool, str]:
    """结构合法性检查。返回 (ok, 原因)。"""
    if not isinstance(expr, tuple) or not expr:
        return False, "非法节点"
    op = expr[0]
    if op == "atom":
        if expr[1] not in atom_names:
            return False, f"未知原子 {expr[1]}"
        return True, ""
    if op not in O.OPS_REGISTRY:
        return False, f"未知算子 {op}"
    kind = O.OPS_REGISTRY[op]["kind"]
    if kind == "ts":
        if len(expr) != 3 or expr[2] not in WINDOWS:
            return False, f"{op} 窗口非法"
    elif kind == "bin_ts":
        if len(expr) != 4 or expr[3] not in WINDOWS:
            return False, f"{op} 窗口非法"
    elif kind == "cs" or kind == "elem":
        if len(expr) != 2:
            return False, f"{op} 参数个数错"
    elif kind == "bin_elem":
        if len(expr) != 3:
            return False, f"{op} 参数个数错"
    for c in children(expr):
        ok, why = validate(c, atom_names, max_nodes)
        if not ok:
            return False, why
    if node_count(expr) > max_nodes:
        return False, f"节点数 {node_count(expr)} > {max_nodes}"
    # 自反常量：f(x,x) —— 恒等于常数，不可能携带截面信息
    if _self_constant(expr):
        return False, f"自反常量算子（{sorted(SELF_CONST_OPS)} 中出现 f(x,x)）"
    return True, ""


# ================================================================ 编译
def compile_expr(expr, atoms: dict[str, pd.DataFrame],
                 ind: pd.DataFrame | None = None,
                 cache: dict | None = None) -> pd.DataFrame | None:
    """
    编译表达式为日频宽表。失败返回 None（不抛异常，交给搜索器跳过）。
    cache: 按 to_key 缓存中间结果，跨代复用（同子表达式在多代反复出现）。
    """
    if cache is None:
        cache = {}
    key = to_key(expr)
    hit = cache.get(key)
    if hit is not None:
        return hit

    op = expr[0]
    try:
        if op == "atom":
            out = atoms.get(expr[1])
            if out is None:
                return None
        else:
            kind = O.OPS_REGISTRY[op]["kind"]
            fn = O.OPS_REGISTRY[op]["fn"]
            if kind in ("ts", "cs", "elem"):
                x = compile_expr(expr[1], atoms, ind, cache)
                if x is None:
                    return None
                out = fn(x, expr[2]) if kind == "ts" else fn(x)
            elif kind == "bin_ts":
                a = compile_expr(expr[1], atoms, ind, cache)
                b = compile_expr(expr[2], atoms, ind, cache)
                if a is None or b is None:
                    return None
                out = fn(a, b, expr[3])
            else:
                a = compile_expr(expr[1], atoms, ind, cache)
                b = compile_expr(expr[2], atoms, ind, cache)
                if a is None or b is None:
                    return None
                out = fn(a, b)
    except Exception:  # noqa: BLE001  单项表达式失败不该中断整个搜索
        return None

    if out is None:
        return None
    out = out.replace([np.inf, -np.inf], np.nan)
    if not isinstance(out, pd.DataFrame):
        return None
    if out.notna().sum().sum() == 0:
        return None
    cache[key] = out
    return out


# ================================================================ 生成 / 变异
def _grow(rng: np.random.Generator, atom_names: list[str], depth: int,
          budget: int):
    """
    按【节点预算】生成子树，保证 node_count(结果) <= budget。

    ⚠️ 修过的 bug（2026-09-27）：原先 random_expr 声明了 max_nodes 参数却从未使用，
    depth=4 能生成 10 个节点、远超上限 6，导致搜索器大量候选被 validate 拒掉空转。
    """
    atom = ("atom", str(rng.choice(atom_names)))
    if budget <= 1 or depth <= 0 or rng.random() < 0.32:
        return atom
    pick = rng.random()
    if pick < 0.42:
        return (str(rng.choice(UNARY_TS)), _grow(rng, atom_names, depth - 1, budget - 1),
                int(rng.choice(WINDOWS)))
    if pick < 0.62:
        return (str(rng.choice(UNARY_CS)), _grow(rng, atom_names, depth - 1, budget - 1))
    if pick < 0.74:
        return (str(rng.choice(UNARY_ELEM)), _grow(rng, atom_names, depth - 1, budget - 1))
    if budget < 3:
        return atom                      # 预算不足以容纳二元算子
    left = _grow(rng, atom_names, depth - 1, 1 + int(rng.integers(budget - 2)))
    left_n = node_count(left)
    right = _grow(rng, atom_names, depth - 1, budget - 1 - left_n)
    if left_n + node_count(right) + 1 > budget:
        return atom
    op = str(rng.choice(BINARY_ELEM if pick < 0.88 else BINARY_TS))
    if op in BINARY_TS:
        return (op, left, right, int(rng.choice(WINDOWS)))
    return (op, left, right)


def random_expr(rng: np.random.Generator, atom_names: list[str],
                depth: int = 2, max_nodes: int = MAX_NODES):
    """随机生成表达式。depth 控制形态复杂度，max_nodes 是硬预算。"""
    return _grow(rng, atom_names, depth, max(1, int(max_nodes)))


def _subexprs(expr) -> list:
    out = [expr]
    for c in children(expr):
        out.extend(_subexprs(c))
    return out


def mutate(expr, rng: np.random.Generator, atom_names: list[str],
           max_nodes: int = MAX_NODES):
    """
    随机子树替换。新子树的节点预算 = max_nodes − (总节点数 − 被替换子树节点数)，
    保证替换后整体仍不超上限（不超限才不会空跑整代）。
    """
    subs = _subexprs(expr)
    # 注意：numpy Generator 没有 randrange（那是 random.Random 的方法），
    # 必须用 rng.integers(n) 取 [0, n) —— 曾因此 AttributeError 中断整轮搜索。
    target = subs[int(rng.integers(len(subs)))]
    budget = max(1, int(max_nodes) - (node_count(expr) - node_count(target)))
    fresh = random_expr(rng, atom_names, depth=int(rng.integers(1, 3)),
                        max_nodes=budget)

    def rebuild(node):
        if node is target:
            return fresh
        if not isinstance(node, tuple) or node[0] not in O.OPS_REGISTRY:
            return node
        kind = O.OPS_REGISTRY[node[0]]["kind"]
        if kind in ("ts", "cs", "elem"):
            return (node[0], rebuild(node[1]), *node[2:])
        if kind == "bin_ts":
            return (node[0], rebuild(node[1]), rebuild(node[2]), node[3])
        return (node[0], rebuild(node[1]), rebuild(node[2]))

    return rebuild(expr)


def crossover(a, b, rng: np.random.Generator, max_nodes: int = MAX_NODES):
    """子树互换。若互换后节点数超上限，则退化为父代 a（不产出非法个体）。"""
    sa, sb = _subexprs(a), _subexprs(b)
    ta = sa[int(rng.integers(len(sa)))]
    tb = sb[int(rng.integers(len(sb)))]
    if node_count(a) - node_count(ta) + node_count(tb) > int(max_nodes):
        return a

    def rebuild(node, target, repl):
        if node is target:
            return repl
        if not isinstance(node, tuple) or node[0] not in O.OPS_REGISTRY:
            return node
        kind = O.OPS_REGISTRY[node[0]]["kind"]
        if kind in ("ts", "cs", "elem"):
            return (node[0], rebuild(node[1], target, repl), *node[2:])
        if kind == "bin_ts":
            return (node[0], rebuild(node[1], target, repl),
                    rebuild(node[2], target, repl), node[3])
        return (node[0], rebuild(node[1], target, repl),
                rebuild(node[2], target, repl))

    return rebuild(a, ta, tb)


# ================================================================ 种子表达式
def seed_expressions(atom_names: list[str]) -> list:
    """
    人工给定的种子：把既有系统里已验证有效的因子族写成表达式，
    给搜索器一个不瞎试的起点（对齐「不机械复制模板」的原则）。
    """
    seeds: list = []
    have = set(atom_names)

    def add(e):
        ok, _ = validate(e, atom_names)
        if ok:
            seeds.append(e)

    if "close" in have:
        add(("pct_change", ("atom", "close"), 20))
        add(("pct_change", ("atom", "close"), 60))
        add(("ts_rank", ("pct_change", ("atom", "close"), 20), 120))
        add(("neg", ("pct_change", ("atom", "close"), 5)))
    if "ep" in have and "bp" in have:
        add(("add", ("atom", "ep"), ("atom", "bp")))
        add(("cs_rank", ("atom", "ep")))
    if "close_pos" in have:
        add(("ts_mean", ("atom", "close_pos"), 20))
    if "hl_range" in have:
        add(("cs_rank", ("ts_mean", ("atom", "hl_range"), 20)))
    if "illiq" in have:
        add(("cs_rank", ("atom", "illiq")))
    if "size" in have:
        add(("cs_rank", ("atom", "size")))
    if {"close", "amount"} <= have:
        add(("ts_corr", ("pct_change", ("atom", "close"), 5),
              ("pct_change", ("atom", "amount"), 5), 20))
    if "ret_1d" in have:
        add(("ts_std", ("atom", "ret_1d"), 20))
        add(("neg", ("ts_std", ("atom", "ret_1d"), 20)))
    return seeds
