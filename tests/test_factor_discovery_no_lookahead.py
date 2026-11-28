#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test_factor_discovery_no_lookahead.py — 因子发现层防未来函数门禁
====================================================================
这是【行为测试】，不是代码审查：往数据里注入未来信息，看过去的值会不会变。
会变 = 有前视泄漏 = 测试失败。

覆盖四类：
  A. 算子因果性：截断数据后，算子在过去时点的输出必须逐位不变
  B. 前瞻收益 T+1 起算：fwd[信号日] 必须【不含】信号日当天的收益
  C. 表达式编译器不引入未来信息
  D. 目标函数硬约束真的会拒（不是永远通过）

背景：本仓已修过三个 walk-forward 隐性缺陷（fold 上界截断、跨 fold 拼接、
部署模型用最后一折）。这类缺陷的共同特征是「代码能跑、数字好看、但评估口径错」，
只能靠门禁自动抓，人工看不过来。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 本仓 .venv 未安装 pytest（项目现状），而门禁的价值在于「随时可跑」。
# 故在无 pytest 环境下退化为最小 shim + 自带 runner（见文件末尾 _run_all）。
try:
    import pytest
    HAS_PYTEST = True
except ImportError:  # pragma: no cover
    HAS_PYTEST = False

    class _Approx:
        def __init__(self, expected, abs=None, rel=None):
            self.expected = expected
            self.tol = abs if abs is not None else 1e-9

        def __eq__(self, other):
            try:
                return abs(float(other) - float(self.expected)) <= self.tol
            except (TypeError, ValueError):
                return False

        def __repr__(self):
            return f"approx({self.expected}, abs={self.tol})"

    class _Mark:
        @staticmethod
        def parametrize(argnames, argvalues):
            def deco(fn):
                fn._parametrize = (argnames, argvalues)
                return fn
            return deco

    class _PytestShim:
        approx = staticmethod(lambda expected, abs=None, rel=None: _Approx(expected, abs, rel))
        mark = _Mark()

    pytest = _PytestShim()

from pkg.discovery import expression as X  # noqa: E402
from pkg.discovery.objective import DEFAULT_CFG, score_candidate  # noqa: E402
from pkg.factor import ops as O  # noqa: E402
from pkg.factor import panel as P  # noqa: E402


# ================================================================ 工具
def make_panel(rows: int = 30, cols: int = 6, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = [f"2024{m:02d}{d:02d}" for m in range(1, 13)
           for d in range(1, 4)][:rows]
    idx = [f"2024{1 + i // 28:02d}{1 + (i % 28):02d}" for i in range(rows)]
    cols_ = [f"{600000 + i}.SH" for i in range(cols)]
    return pd.DataFrame(rng.normal(size=(rows, cols)),
                        index=sorted(set(idx)), columns=cols_)


def _same(a: pd.DataFrame, b: pd.DataFrame) -> bool:
    """NaN-safe 逐位比较，且要求形状与 index 完全一致。"""
    if a.shape != b.shape or list(a.index) != list(b.index):
        return False
    if list(a.columns) != list(b.columns):
        return False
    av = a.to_numpy(dtype=float)
    bv = b.to_numpy(dtype=float)
    return np.allclose(np.nan_to_num(av, nan=-999.0),
                       np.nan_to_num(bv, nan=-999.0))


def causal_ok(fn, x: pd.DataFrame, cut: int) -> bool:
    """
    fn 只用过去信息 <=> fn(x[:cut+1]) 与 fn(x)[:cut+1] 逐位一致。
    形状/index 不一致直接判失败（静默改形状本身就是缺陷）。
    """
    return _same(fn(x).iloc[: cut + 1], fn(x.iloc[: cut + 1]))


# ================================================================ A 算子因果性
UNARY_TS = list(O.UNARY_TS)
UNARY_CS = list(O.UNARY_CS)
UNARY_ELEM = list(O.UNARY_ELEM)


@pytest.mark.parametrize("opname", UNARY_TS + UNARY_CS + UNARY_ELEM)
def test_unary_operators_are_causal(opname):
    """一元算子：截断未来数据不得改变过去输出。"""
    x = make_panel()
    spec = O.OPS_REGISTRY[opname]
    fn = spec["fn"]
    cut = 20
    wrapped = (lambda d: fn(d, 5)) if spec["kind"] == "ts" else (lambda d: fn(d))
    assert causal_ok(wrapped, x, cut), f"{opname} 存在前视泄漏"


BINARY_ELEM = list(O.BINARY_ELEM)


@pytest.mark.parametrize("opname", BINARY_ELEM)
def test_binary_elem_operators_are_causal(opname):
    """二元算子：两端同时截断，过去输出不得改变。"""
    x, y = make_panel(seed=11), make_panel(seed=12)
    fn = O.OPS_REGISTRY[opname]["fn"]
    assert _same(fn(x, y).iloc[:21], fn(x.iloc[:21], y.iloc[:21])), \
        f"{opname} 存在前视泄漏"


@pytest.mark.parametrize("opname", BINARY_ELEM)
def test_binary_elem_output_shape_matches_left(opname):
    """
    形状不变量：右操作数更长时，输出必须仍是左操作数的形状。
    pandas 算术默认 outer-join 会静默改形状，是「静默失效」的高发点。
    """
    x, y = make_panel(seed=11), make_panel(seed=12)
    fn = O.OPS_REGISTRY[opname]["fn"]
    out = fn(x, y)
    assert out.shape == x.shape, f"{opname} 输出形状 {out.shape} != 左操作数 {x.shape}"


def test_ts_corr_output_shape_matches_input():
    """
    回归测试：pandas Rolling.corr(other) 在 other 更长时会把结果 reindex 到
    other 的 index，导致返回 30 行而非 21 行（曾真实触发本仓测试失败）。
    ops.ts_corr 必须先对齐 other。
    """
    x, y = make_panel(seed=21), make_panel(seed=22)
    out = O.ts_corr(x.iloc[:21], y, 5)
    assert out.shape == (21, x.shape[1]), \
        f"ts_corr 输出形状 {out.shape}，应为 (21, {x.shape[1]})"


def test_ts_corr_is_causal():
    x, y = make_panel(seed=21), make_panel(seed=22)
    assert _same(O.ts_corr(x, y, 5).iloc[:21],
                 O.ts_corr(x.iloc[:21], y.iloc[:21], 5)), "ts_corr 存在前视泄漏"


def test_decay_linear_is_causal():
    """decay_linear 用 shift 累加实现，曾是手工实现的易错点。"""
    x = make_panel()
    assert causal_ok(lambda d: O.decay_linear(d, 10), x, 20), \
        "decay_linear 存在前视泄漏"


def test_industry_neutral_is_causal():
    x = make_panel()
    ind = pd.DataFrame(
        np.tile(np.array(["A", "B", "A", "B", "C", "C"]), (len(x), 1)),
        index=x.index, columns=x.columns)
    assert causal_ok(lambda d: O.industry_neutral(d, ind), x, 20), \
        "industry_neutral 存在前视泄漏"


def test_future_injection_does_not_leak_backward():
    """
    最强的一道：把 t=25 及以后的数据整体替换成极端值，
    检查 t<=24 的算子输出完全不变。直接模拟「未来信息污染」。
    """
    x = make_panel()
    tainted = x.copy()
    tainted.iloc[25:] = 1e6
    for opname in UNARY_TS:
        fn = O.OPS_REGISTRY[opname]["fn"]
        a = fn(x, 5).iloc[:25].to_numpy(dtype=float)
        b = fn(tainted, 5).iloc[:25].to_numpy(dtype=float)
        assert np.allclose(np.nan_to_num(a, nan=-999.0),
                           np.nan_to_num(b, nan=-999.0)), \
            f"{opname} 把未来数据泄漏到了过去"


# ================================================================ B T+1 起算
def test_forward_returns_start_at_t_plus_1():
    """
    fwd[信号日] 必须是【信号日之后】的收益。
    构造（需跨月，否则 month_end_dates 只返回一个日期）：
      信号日 20231202 当天 +10%（不应计入），其后三天各 +1%
      ⇒ 期望 1.01^3 - 1 = 0.030301
      若错误地把信号日当天计入，会得到 1.10*1.01^3 - 1 = 0.133331，必然被抓。
    """
    idx = ["20231202", "20240102", "20240103", "20240131"]
    a = "600000.SH"
    ret = pd.DataFrame({a: [0.10, 0.01, 0.01, 0.01]}, index=idx)
    dates = P.month_end_dates(ret)
    assert dates == ["20231202", "20240131"], f"月末日识别异常: {dates}"

    fwd = P.forward_returns(ret, dates)
    got = float(fwd.loc["20231202", a])
    assert got == pytest.approx(1.01 ** 3 - 1, abs=1e-9), \
        f"前瞻收益口径错：期望 T+1 起算 {1.01**3-1:.6f}，实得 {got:.6f}"
    assert got < 0.05, "前瞻收益疑似包含了信号日当天收益（前视泄漏）"


def test_forward_returns_last_period_dropped():
    """末尾日期无下一月，应被丢弃（避免用不完整期当完整期）。"""
    idx = ["20240101", "20240131", "20240229"]
    ret = pd.DataFrame({"600000.SH": [0.01, 0.01, 0.01]}, index=idx)
    dates = P.month_end_dates(ret)
    fwd = P.forward_returns(ret, dates)
    assert "20240229" not in fwd.index


# ================================================================ C 表达式编译器
def test_compile_expr_is_causal():
    atoms = {"close": make_panel(seed=31), "amount": make_panel(seed=32)}
    exprs = [
        ("ts_mean", ("atom", "close"), 5),
        ("cs_rank", ("pct_change", ("atom", "close"), 5)),
        ("div", ("atom", "close"), ("atom", "amount")),
        ("ts_rank", ("delta", ("atom", "close"), 5), 10),
        ("ts_corr", ("atom", "close"), ("atom", "amount"), 5),
    ]
    for e in exprs:
        ok, why = X.validate(e, sorted(atoms))
        assert ok, f"{X.to_str(e)} 不合法: {why}"
        full = X.compile_expr(e, atoms)
        assert full is not None, f"{X.to_str(e)} 编译失败"
        part = X.compile_expr(
            e, {"close": atoms["close"].iloc[:21], "amount": atoms["amount"].iloc[:21]})
        assert part is not None
        a = full.iloc[:21].to_numpy(dtype=float)
        b = part.to_numpy(dtype=float)
        assert np.allclose(np.nan_to_num(a, nan=-999.0),
                           np.nan_to_num(b, nan=-999.0)), \
            f"{X.to_str(e)} 编译后存在前视泄漏"


# ================================================================ D 约束与去重
def test_validate_rejects_bad_exprs():
    names = ["close", "amount"]
    bad = [
        ("ts_mean", ("atom", "close"), 999),       # 窗口不在 WINDOWS
        ("atom", "nonexistent"),                   # 未知原子
        ("not_an_op", ("atom", "close")),          # 未知算子
        ("ts_mean", ("atom", "close")),            # 参数个数错
    ]
    for e in bad:
        ok, _ = X.validate(e, names)
        assert not ok, f"{e} 本应非法却通过了"


def test_to_key_treats_commutative_as_same():
    a = ("add", ("atom", "close"), ("atom", "amount"))
    b = ("add", ("atom", "amount"), ("atom", "close"))
    assert X.to_key(a) == X.to_key(b), "交换律去重失效（会重复评估同一表达式）"


def _assert_structurally_wellformed(e, names, tag):
    """
    繁殖/生成算子的契约：产物必须【结构完好】——
    未知原子 / 非法窗口 / 参数个数错 / 节点数超限，一个都不能有。
    唯一允许的「不合法」是自反常量 f(x,x)：那是算子按通用树规则
    拼接子树时可能撞上的语义退化（如 div(amount,amount)≡1），
    由 validate 在关口统一拦掉，而不是要求每个繁殖算子都懂语义。
    """
    ok, why = X.validate(e, names)
    if ok:
        return
    assert "自反常量" in why, f"{tag} 产出结构性非法表达式: {X.to_str(e)} ({why})"


def test_mutate_and_crossover_produce_valid_exprs():
    """
    覆盖繁殖算子。曾经 mutate/crossover 用 rng.randrange（numpy Generator 无此方法）
    直接把整轮搜索打断；单代搜索能跑通所以没暴露，必须用多代测试锁住。
    """
    rng = np.random.default_rng(0)
    names = ["close", "amount", "ret_1d", "ep"]
    base = ("ts_mean", ("atom", "close"), 20)
    other = ("cs_rank", ("atom", "amount"))
    for _ in range(40):
        m = X.mutate(base, rng, names)
        _assert_structurally_wellformed(m, names, "mutation")
        c = X.crossover(base, other, rng)
        _assert_structurally_wellformed(c, names, "crossover")


def test_random_expr_is_always_valid():
    """随机生成器产出的表达式必须能直接进搜索（否则种群会被空跑）。"""
    rng = np.random.default_rng(3)
    names = ["close", "amount", "ret_1d", "ep", "bp"]
    for d in (1, 2, 3, 4):
        for _ in range(30):
            e = X.random_expr(rng, names, depth=d)
            _assert_structurally_wellformed(e, names, f"depth={d}")


def test_generators_hardly_waste_draws_on_self_constants():
    """
    有效性量化：自反常量必须只占少数，否则 validate 会把种群抽干
    （_init_population 有 guard 上限，空跑会直接缩水初始种群）。
    """
    rng = np.random.default_rng(5)
    names = ["close", "amount", "ret_1d", "ep", "bp", "illiq"]
    n, bad = 500, 0
    for _ in range(n):
        if not X.validate(X.random_expr(rng, names, depth=3), names)[0]:
            bad += 1
    assert bad / n < 0.15, f"自反常量占比过高：{bad}/{n}"


def test_complexity_penalizes_windows():
    simple = ("atom", "close")
    complex_ = ("ts_mean", ("ts_std", ("atom", "close"), 20), 60)
    assert X.complexity(simple) < X.complexity(complex_)


def test_window_count_counts_ts_operators():
    """
    回归测试：一元时序算子必须给自己计一个窗口。
    曾漏了 "+1"，导致窗口全不计数、复杂度惩罚失效（靠手算复算 score 才发现）。
    """
    assert X.window_count(("atom", "close")) == 0
    assert X.window_count(("cs_rank", ("atom", "close"))) == 0
    assert X.window_count(("ts_mean", ("atom", "close"), 20)) == 1
    assert X.window_count(
        ("ts_mean", ("ts_std", ("atom", "close"), 20), 60)) == 2
    assert X.window_count(
        ("ts_corr", ("atom", "close"), ("atom", "amount"), 20)) == 1


def test_complexity_exact_values():
    """复杂度必须可手算复现——它是惩罚项，算错就直接扭曲排序。"""
    # 1 原子 + 1 算子，无窗口
    assert X.complexity(("cs_rank", ("atom", "close"))) == 2.0
    # 1 原子 + 1 算子 + 1 窗口×0.5
    assert X.complexity(("ts_mean", ("atom", "close"), 20)) == 2.5
    # 1 原子 + 2 算子 + 1 窗口×0.5
    assert X.complexity(("neg", ("ts_std", ("atom", "ret_1d"), 20))) == 3.5


def test_objective_rejects_negative_and_thin_samples():
    """硬约束必须真的会拒——一个永远通过的约束等于没有约束。"""
    thin = {"insufficient": True}
    assert not score_candidate(thin, ("atom", "close"))["passed"]

    bad = {
        "ic": {"n_periods": 5, "oos_same_sign_ratio": 0.2},
        "long_only_net": {"insufficient": True},
        "breakeven_cost_one_way_bps": 3.0,
    }
    r = score_candidate(bad, ("atom", "close"))
    assert not r["passed"], "样本不足 + 同号率低 + 成本打不过，本应被拒"
    assert len(r["rejects"]) >= 3, f"应同时触发多条硬约束，实得 {r['rejects']}"


def test_objective_icir_not_in_score():
    """
    核心不变量：ICIR 不进目标函数。
    构造两个评估结果，ICIR 差 10 倍但可交易指标相同 ⇒ score 必须相同。
    """
    base = {
        "ic": {"n_periods": 60, "ICIR": 0.2, "rankIC_mean": 0.03,
               "oos_same_sign_ratio": 0.8},
        "long_only_net": {"avg_universe": 2000, "net_ann_ret": 0.25,
                          "net_Calmar": 1.2, "win_rate_monthly": 0.6,
                          "mean_turnover": 0.3, "by_year_net": {"2024": 0.2}},
        "breakeven_cost_one_way_bps": 50.0,
        "monotonicity": 0.5,
        # H6 是 fail-closed：评估结果里没有头部暴露就直接淘汰，
        # 故本 fixture 必须显式给出（否则测的是 H6 而不是 ICIR 不变量）
        "head_exposure": {"max_style": "SIZE", "max_dev": 0.1,
                          "verdict": "head_neutral"},
        # H7 同理（fail-closed）：不给区分度就会被 H7 拒，测不到 ICIR 不变量
        "cs_dispersion": 0.28,
    }
    high_icir = {**base, "ic": {**base["ic"], "ICIR": 2.0}}
    a = score_candidate(base, ("atom", "close"), _cfg())
    b = score_candidate(high_icir, ("atom", "close"), _cfg())
    assert a["passed"] and b["passed"]
    assert a["score"] == b["score"], \
        "ICIR 变化影响了 score —— 违反「ICIR 仅诊断、不进目标函数」"


def _run_all() -> int:
    """无 pytest 时的自带 runner：展开 parametrize 后逐个执行。"""
    import traceback

    names = sorted(n for n, f in globals().items()
                   if n.startswith("test_") and callable(f))
    npass = nfail = 0
    failures: list[str] = []
    for name in names:
        fn = globals()[name]
        params = getattr(fn, "_parametrize", None)
        if params:
            _, argvalues = params
            for v in argvalues:
                vals = v if isinstance(v, tuple) else (v,)
                try:
                    fn(*vals)
                    npass += 1
                except Exception as exc:  # noqa: BLE001
                    nfail += 1
                    failures.append(f"{name}{vals}")
                    print(f"FAIL {name}{vals}: {exc}")
        else:
            try:
                fn()
                npass += 1
            except Exception:  # noqa: BLE001
                nfail += 1
                failures.append(name)
                traceback.print_exc()
    print(f"\n{'=' * 60}\n通过 {npass}，失败 {nfail}")
    if failures:
        print("失败项：" + ", ".join(failures))
    return 1 if nfail else 0


def test_style_exposure_classifies_proxy():
    """
    风格暴露检测必须能把「已知风格代理」认出来。
    背景：首轮搜索把 ratio(total_mv,low) 选为最佳，事后发现它与总股本因子
    相关 = 1.000（同一个东西换个分母）。这个测试锁住该检测能力。
    """
    from pkg.factor import style as S

    rng = np.random.default_rng(5)
    dates = [f"2024{m:02d}28" for m in range(1, 13)]
    # 列数必须 >= panel.MIN_STOCKS(300)，否则 max_correlation 会跳过该期返回 None
    n_cols = 320
    cols = [f"6{i:05d}.SH" for i in range(n_cols)]
    a = pd.DataFrame(rng.normal(size=(12, n_cols)), index=dates, columns=cols)
    b = pd.DataFrame(rng.normal(size=(12, n_cols)), index=dates, columns=cols)

    same = S.style_exposure(a, {"SIZE": a})
    assert same["verdict"] == "style_proxy", same
    assert same["max_style_corr"] == 1.0

    other = S.style_exposure(b, {"SIZE": a})
    assert other["max_style_corr"] < 0.8, \
        f"独立因子被误判为风格代理: {other}"


def test_style_exposure_handles_empty_benchmarks():
    from pkg.factor import style as S
    rng = np.random.default_rng(6)
    x = pd.DataFrame(rng.normal(size=(6, 20)),
                     index=[f"2024{m:02d}28" for m in range(1, 7)],
                     columns=[f"6000{i:02d}.SH" for i in range(20)])
    r = S.style_exposure(x, {})
    assert r["verdict"] == "unknown"


def _style_fixture(n_dates: int = 8, n_stocks: int = 320, seed: int = 33):
    """造一组风格基准 + 一个「纯风格代理」因子（= 基准的线性组合 + 小噪声）。"""
    rng = np.random.default_rng(seed)
    idx = [f"2024{m:02d}28" for m in range(1, n_dates + 1)]
    cols = [f"{600000 + i}.SH" for i in range(n_stocks)]
    benches = {
        "SIZE": pd.DataFrame(rng.normal(size=(n_dates, n_stocks)),
                             index=idx, columns=cols),
        "SHARES": pd.DataFrame(rng.normal(size=(n_dates, n_stocks)),
                               index=idx, columns=cols),
        "ILLIQ": pd.DataFrame(rng.normal(size=(n_dates, n_stocks)),
                              index=idx, columns=cols),
    }
    proxy = (1.7 * benches["SIZE"] - 0.9 * benches["ILLIQ"]
             + 0.01 * pd.DataFrame(rng.normal(size=(n_dates, n_stocks)),
                                   index=idx, columns=cols))
    return benches, proxy


def test_neutralize_sets_reference_known_benchmarks():
    """中性化基准集里的名字必须都在风格基准表里，否则会静默中性化个空。"""
    from pkg.factor import style as S
    for setname, names in S.NEUTRALIZE_SETS.items():
        for n in names:
            assert n in S.BENCHMARK_EXPRS, f"{setname} 含未知基准 {n}"
    assert set(S.NEUTRALIZE_SETS["none"]) == set(), "none 集必须为空"
    # core 不得包含动量/波动（否则等于禁止搜索这两个方向，是过度约束）
    assert "MOM20" not in S.NEUTRALIZE_SETS["core"]
    assert "VOL20" not in S.NEUTRALIZE_SETS["core"]


def test_residualize_preserves_alignment():
    """残差必须与输入同 index / columns，且不引入额外 NaN 扩散。"""
    from pkg.factor import style as S
    benches, proxy = _style_fixture()
    res, diag = S.residualize_monthly(proxy, benches)
    assert list(res.index) == list(proxy.index), "残差 index 与输入不一致"
    assert list(res.columns) == list(proxy.columns), "残差 columns 与输入不一致"
    assert diag["periods_used"] == len(proxy), \
        f"应全部期数都可中性化，实得 {diag['periods_used']}"


def test_residualize_is_orthogonal_in_rank_space():
    """
    算法正确性：残差必须精确正交于【rank 化的】基准（最小二乘正交性）。
    ⚠️ 注意不是对原始基准正交 —— rank 是非线性变换，两个空间不同。
    实测原始空间残余相关约 0.02~0.05，这是 rank 残差化的固有性质，不是 bug。
    """
    from pkg.factor import style as S
    benches, proxy = _style_fixture()
    res, _ = S.residualize_monthly(proxy, benches)
    for d in res.index:
        r = res.loc[d].to_numpy(dtype=float)
        for name, b in benches.items():
            xr = b.loc[d].rank(pct=True).to_numpy(dtype=float)
            c = float(np.corrcoef(xr, r)[0, 1])
            assert abs(c) < 1e-8, \
                f"{d} 残差未与 rank({name}) 正交：{c:.3e}（中性化算法有误）"


def test_residualize_reduces_raw_space_exposure():
    """实效性：残差与【原始】基准的相关虽非 0，但必须显著低于中性化前。"""
    from pkg.factor import style as S
    benches, proxy = _style_fixture()
    res, _ = S.residualize_monthly(proxy, benches)
    for name, b in benches.items():
        before = [abs(float(np.corrcoef(
            b.loc[d].to_numpy(dtype=float),
            proxy.loc[d].to_numpy(dtype=float))[0, 1])) for d in proxy.index]
        after = [abs(float(np.corrcoef(
            b.loc[d].to_numpy(dtype=float),
            res.loc[d].to_numpy(dtype=float))[0, 1])) for d in res.index]
        mb, ma = float(np.mean(before)), float(np.mean(after))
        assert ma < 0.15, f"中性化后与 {name} 的原始相关仍高达 {ma:.3f}"
        # 只有「中性化前确实有明显暴露」的基准才要求大幅下降；
        # 对本来无关的基准（如本例的 SHARES，仅 0.04 的偶然相关）
        # 要求再降 75% 是无意义的严格。
        if mb > 0.30:
            assert ma < mb * 0.25, \
                f"与 {name} 的暴露未显著下降：{mb:.3f} -> {ma:.3f}"


def test_residualize_kills_pure_style_proxy():
    """纯风格代理被中性化后，残留信息应大幅衰减（这是去伪的判据）。"""
    from pkg.factor import style as S
    benches, proxy = _style_fixture()
    res, diag = S.residualize_monthly(proxy, benches)
    assert diag["mean_r2"] > 0.95, \
        f"该构造几乎全由风格解释，R² 应接近 1，实得 {diag['mean_r2']}"
    assert diag["info_retained"] < 0.10, \
        f"纯代理残留信息应<0.10，实得 {diag['info_retained']}"

    # 反之：与风格无关的因子，中性化不该把它打散
    rng = np.random.default_rng(99)
    independent = pd.DataFrame(rng.normal(size=proxy.shape),
                              index=proxy.index, columns=proxy.columns)
    _, diag2 = S.residualize_monthly(independent, benches)
    assert diag2["info_retained"] > 0.85, \
        f"独立因子被过度中性化，残留仅 {diag2['info_retained']}"
    assert diag2["mean_r2"] < 0.10, \
        f"独立因子的 R² 应接近 0，实得 {diag2['mean_r2']}"


def test_residualize_is_causal():
    """
    中性化只能用【当期】截面信息：截掉后面的期数，前面各期的残差必须逐位不变。
    若实现里混入了全样本统计量（如全局均值/标准差），这条会失败。
    """
    from pkg.factor import style as S
    benches, proxy = _style_fixture()
    full, _ = S.residualize_monthly(proxy, benches)
    cut = 5
    part, _ = S.residualize_monthly(proxy.iloc[: cut + 1],
                                    {k: v.iloc[: cut + 1] for k, v in benches.items()})
    f = full.iloc[: cut + 1]
    assert _same(f, part), "中性化引入前视泄漏：截断未来后过去残差发生变化"


def test_residualize_skips_gracefully_when_benchmarks_missing():
    """基准残缺时跳过该期，而不是崩溃或静默降级成原值。"""
    from pkg.factor import style as S
    benches, proxy = _style_fixture()
    thin = {"SIZE": benches["SIZE"].copy()}
    thin["SIZE"].iloc[:, :] = np.nan          # 基准全空
    res, diag = S.residualize_monthly(proxy, thin, min_benches=3)
    assert diag["periods_used"] == 0, "基准不足时不应产出任何残差"
    assert diag["periods_skipped"] == len(proxy)
    assert res.isna().all().all(), "跳过的期数应留空，不得回填原值"


def test_residualize_all_nan_row_when_skipped():
    """混合场景：部分期可中性化、部分被跳过，跳过的那期必须是全 NaN。"""
    from pkg.factor import style as S
    benches, proxy = _style_fixture()
    b = {k: v.copy() for k, v in benches.items()}
    for k in b:                                # 最后两期基准缺失
        b[k].iloc[-2:, :] = np.nan
    res, diag = S.residualize_monthly(proxy, b)
    assert diag["periods_used"] == len(proxy) - 2
    assert res.iloc[-2:].isna().all().all(), "基准缺失期的残差必须为 NaN"
    assert res.iloc[:-2].notna().all().all()


def test_head_exposure_catches_hidden_topk_tilt():
    """
    锁住 2026-09-27 实测发现的缺陷：**全截面正交 ≠ 头部无暴露**。

    构造一个「排序上 99% 与风格无关、但 Top10 完全就是风格 Top10」的因子：
      全截面 rank 相关 ≈ 0  -> style_exposure 判 independent（漏报）
      但 Top10 的基准分位 ≈ 1.0 -> head_exposure 必须判 head_tilt
    实盘含义：TopK 组合只看头部 0.2%，用全截面相关做判据会放行伪因子。
    """
    from pkg.factor import style as S
    benches, _ = _style_fixture()
    b = benches["SIZE"]
    rng = np.random.default_rng(77)
    n_dates, n_cols = b.shape
    y = pd.DataFrame(rng.normal(size=(n_dates, n_cols)),
                     index=b.index, columns=b.columns)
    for d in y.index:                      # 只把头部对齐到风格 Top10
        top = list(b.loc[d].nlargest(10).index)
        y.loc[d, top] = 1000.0 + np.arange(len(top))

    full = S.style_exposure(y, benches)
    head = S.head_exposure(y, benches, k=10)
    assert full["verdict"] == "independent", \
        f"该构造的全截面相关应很低，实得 {full['max_style_corr']}"
    assert head["verdict"] == "head_tilt", \
        f"头部暴露漏报！max_style={head['max_style']} dev={head['max_dev']}"
    assert head["max_style"] == "SIZE", "应指向被对齐的那个基准"
    assert head["max_dev"] > 0.4, f"Top10 分位应接近 1.0，实得 {head['max_dev']}"


def test_head_exposure_is_quiet_on_random_factor():
    """反向保障：随机因子的头部暴露不该误报（否则该判据无区分力）。"""
    from pkg.factor import style as S
    benches, _ = _style_fixture()
    rng = np.random.default_rng(123)
    y = pd.DataFrame(rng.normal(size=benches["SIZE"].shape),
                     index=benches["SIZE"].index,
                     columns=benches["SIZE"].columns)
    head = S.head_exposure(y, benches, k=10)
    assert head["verdict"] == "head_neutral", \
        f"随机因子被误判为头部暴露：{head['max_style']} dev={head['max_dev']}"
    for name, v in head["exposure"].items():
        assert abs(v - 0.5) < 0.25, f"{name} 分位偏离过大：{v}"


def test_head_exposure_reports_periods_and_shape():
    """诊断字段完整性：periods 必须反映实际参与期数（NaN 期不计入）。"""
    from pkg.factor import style as S
    benches, _ = _style_fixture()
    y = benches["SIZE"].copy()
    y.iloc[-2:, :] = np.nan
    head = S.head_exposure(y, benches, k=10)
    assert head["periods"] == len(y) - 2, \
        f"应只统计 2 期以外，实得 {head['periods']}"
    assert head["k"] == 10


# ================================================================ E H6 硬约束
# ---- 测试基底：显式关闭所有【可选】约束 -----------------------------------
# 为什么需要它：DEFAULT_CFG 是【生产默认值】，会随决策变动。
#   2026-09-27 晚的两次决策（max_head_dev 0.25 → None 改连续惩罚；
#   min_raw_net_ann None → 0.0 进生产）一次就让 14 条测试变红，
#   而它们绝大多数测的根本不是默认值，只是拿 DEFAULT_CFG 当了基底。
#   那是**假红**，会让真信号淹没在噪声里。
# 故：凡【不测默认值】的用例，一律用 _cfg(...) 做基底
#     （关掉全部可选约束，再按需只开被测的那一条）。
# ⚠️ 这里刻意写死字面量、不引用 DEFAULT_CFG：默认值再变也不会传染到这里。
CFG_OFF = {
    "max_head_dev": None,       # H6 旧硬约束：关
    "p_head_dev": 0.0,          # H6' 连续惩罚：关
    "min_cs_dispersion": None,  # H7：关
    "min_raw_net_ann": None,    # H8：关
}
# H7 的阈值只有一处真源（DEFAULT_CFG），测试要开 H7 时从这里取，避免写死。
H7_TH = float(DEFAULT_CFG["min_cs_dispersion"])


def _cfg(**over) -> dict:
    """关闭全部可选约束后的配置，再按需覆盖（测哪条就只开哪条）。"""
    return {**DEFAULT_CFG, **CFG_OFF, **over}


def _ok_ev(**over) -> dict:
    """一个「除 H6/H7 外全部满足」的评估结果，供隔离测试各条硬约束。"""
    ev = {
        "ic": {"n_periods": 60, "oos_same_sign_ratio": 0.8, "ICIR": 0.2},
        "long_only_net": {"avg_universe": 2000, "net_ann_ret": 0.25,
                          "net_Calmar": 1.2, "win_rate_monthly": 0.6,
                          "mean_turnover": 0.3, "by_year_net": {"2024": 0.2}},
        "breakeven_cost_one_way_bps": 50.0,
        "head_exposure": {"max_style": "SIZE", "max_dev": 0.05,
                          "verdict": "head_neutral"},
        # H7 的输入。必须给，否则 fail-closed 会把「除 H6 外全满足」
        # 变成「被 H7 拒绝」，测试就测错了对象。
        "cs_dispersion": 0.28,
    }
    ev.update(over)
    return ev


def test_h6_rejects_head_tilted_candidate():
    """H6 必须真的会拒——否则只是报告里多一列装饰。"""
    tilt = _ok_ev(head_exposure={"max_style": "ILLIQ", "max_dev": 0.877,
                                 "verdict": "head_tilt"})
    r = score_candidate(tilt, ("atom", "close"), _cfg(max_head_dev=0.25))
    assert not r["passed"], "头部暴露 0.877 的候选本应被 H6 淘汰"
    assert any(str(x).startswith("H6") for x in r["rejects"]), r["rejects"]

    ok = _ok_ev()
    assert score_candidate(ok, ("atom", "close"),
                           _cfg(max_head_dev=0.25))["passed"]


def test_h6_is_fail_closed_when_exposure_missing():
    """
    关键政策：开了 H6 却拿不到头部暴露时必须【淘汰】，不得静默放行。
    否则任何忘记传风格基准的调用路径都会退化成无约束——正是要防的事。
    """
    ev = _ok_ev()
    del ev["head_exposure"]
    r = score_candidate(ev, ("atom", "close"), _cfg(max_head_dev=0.25))
    assert not r["passed"], "缺少头部暴露时应 fail-closed"
    assert any("H6" in x and "无法验证" in x for x in r["rejects"]), r["rejects"]


def test_h6_can_be_disabled_explicitly():
    """
    两种 H6 形态【都】关掉（max_head_dev=None 且 p_head_dev=0）时不得拒——
    对照组实验需要这条路径。
    ⚠️ 只关硬约束、不关惩罚项是不够的（自 2026-09-27 起默认就是这么配的）。
    """
    ev = _ok_ev()
    del ev["head_exposure"]
    for off in (None, 0, 0.0):
        cfg = _cfg(max_head_dev=off)
        r = score_candidate(ev, ("atom", "close"), cfg)
        assert r["passed"], f"max_head_dev={off!r} 时不应生效"
    # 两形态都关后，head_tilt 也应放行（关的是约束，不是字段）
    tilt = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": 0.9,
                                 "verdict": "head_tilt"})
    r = score_candidate(tilt, ("atom", "close"), _cfg())
    assert r["passed"]


def test_h6_penalty_alone_is_also_fail_closed():
    """
    ⚠️ 本轮新增政策：惩罚项【也必须】fail-closed。
    若缺 head_dev 时惩罚项选择「不罚」，它就退化成 fail-open——
    一条忘记传风格基准的调用路径会静默拿到满分，比硬约束更危险。
    """
    ev = _ok_ev()
    del ev["head_exposure"]
    r = score_candidate(ev, ("atom", "close"), _cfg(p_head_dev=1.0))
    assert not r["passed"], "惩罚项单独开启时缺少 head_dev 必须淘汰"
    assert any("H6" in x and "无法验证" in x for x in r["rejects"]), r["rejects"]


def test_h6_threshold_is_inclusive_at_boundary():
    """
    边界语义：dev >= 阈值 即拒，与 style.head_exposure 的 verdict 判据严格一致。
    若这里用 >，dev 恰等于阈值时会出现「被标 head_tilt 却通过 H6」的矛盾报告。
    """
    from pkg.factor import style as S
    th = float(S.HEAD_TILT_THRESH)
    c = _cfg(max_head_dev=th)
    eq = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": th,
                               "verdict": "head_tilt"})
    assert not score_candidate(eq, ("atom", "close"), c)["passed"], \
        "恰好等于阈值应被拒（与 verdict 的 >= 判据对齐）"
    under = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": th - 0.001,
                                  "verdict": "head_neutral"})
    assert score_candidate(under, ("atom", "close"), c)["passed"]


def test_h6_default_form_and_threshold_single_source_of_truth():
    """
    ⚠️ 2026-09-27 晚 H6 形态变更后本测试已改写。
    旧版断言 `DEFAULT_CFG["max_head_dev"] == style.HEAD_TILT_THRESH`，
    在默认值改成 None（连续惩罚）后失效。现在锁三件事：
      ① 生产默认必须是【连续惩罚】（旧硬约束关闭）——防有人"顺手"改回硬约束
      ② style.HEAD_TILT_THRESH 仍是报告「判定(头部)」列的判读阈值，
         它不再用于淘汰，但数值漂移会让报告与历史不可比
      ③ 惩罚系数落在量纲锚给出的上界内（推导见 objective 模块顶部 H6 段）
    """
    from pkg.factor import style as S
    assert DEFAULT_CFG["max_head_dev"] is None, \
        "H6 旧硬约束不该是默认形态（现行是连续惩罚，见 p_head_dev）"
    assert DEFAULT_CFG["p_head_dev"] > 0, \
        "连续惩罚项被关掉了 —— 头部暴露将完全不受约束"
    assert float(S.HEAD_TILT_THRESH) == 0.25, \
        "style.HEAD_TILT_THRESH 漂移 —— 报告「判定(头部)」列会与历史不可比"
    # 量纲锚：主体分项 ≈0.6、典型 dev ≈0.27~0.31 ⇒ 上界 ≈1.0~1.1。
    # 放到 1.5 是为了容差，但绝不允许到"惩罚主导排序"的量级（≥3）。
    assert 0 < DEFAULT_CFG["p_head_dev"] <= 1.5, \
        (f"惩罚系数 {DEFAULT_CFG['p_head_dev']} 超出量纲锚上界 1.5 —— "
         "p≥3 时惩罚项会主导排序（实测净年化中位 +24.5%→+12.0%）")


def test_head_monitor_matches_head_exposure():
    """
    HeadExposureMonitor 是 head_exposure 的加速版（基准 rank 预处理）。
    两份实现必须给出同一个答案，否则搜索内 H6 与报告列会互相矛盾。
    """
    from pkg.factor import style as S
    benches, _ = _style_fixture()
    rng = np.random.default_rng(99)
    y = pd.DataFrame(rng.normal(size=benches["SIZE"].shape),
                     index=benches["SIZE"].index,
                     columns=benches["SIZE"].columns)

    slow = S.head_exposure(y, benches, k=10)
    fast = S.HeadExposureMonitor(benches).expose(y, k=10)

    assert slow["periods"] == fast["periods"], (slow["periods"], fast["periods"])
    assert slow["verdict"] == fast["verdict"], (slow["verdict"], fast["verdict"])
    assert slow["max_style"] == fast["max_style"]
    for name in slow["exposure"]:
        assert abs(slow["exposure"][name] - fast["exposure"][name]) <= 0.005, \
            f"{name} 两份实现不一致：{slow['exposure'][name]} vs {fast['exposure'][name]}"


def test_head_monitor_finds_tilt_and_ignores_unknown_columns():
    """监视器要在两种边界下都正确：①识别头部对齐 ②忽略不在基准里的列。"""
    from pkg.factor import style as S
    benches, _ = _style_fixture()
    b = benches["SIZE"]
    rng = np.random.default_rng(101)
    y = pd.DataFrame(rng.normal(size=b.shape), index=b.index,
                     columns=b.columns)
    for d in y.index:
        top = list(b.loc[d].nlargest(10).index)
        y.loc[d, top] = 1000.0 + np.arange(len(top))
    mon = S.HeadExposureMonitor(benches)
    hd = mon.expose(y, k=10)
    assert hd["verdict"] == "head_tilt" and hd["max_style"] == "SIZE", hd

    # 追加一列不在任何基准里的股票：不得报错，也不得被当成有效索引
    y2 = y.copy()
    y2["NOT_IN_BENCH.SH"] = 9999.0            # 它会抢走 Top1
    hd2 = mon.expose(y2, k=10)
    assert hd2["verdict"] == "head_tilt", \
        f"未知列应被剔除而非当作有效暴露，实得 {hd2}"
    assert hd2["max_style"] == "SIZE"


def test_cli_parses_args_without_runtime_error():
    """
    回归测试：argparse 的 default= 表达式在【函数体内】求值，
    故 py_compile 通过、import 也通过，运行时却 NameError。
    本轮就是这样漏掉了 DEFAULT_CFG 未导入，三组实验全部秒退。
    """
    import run_factor_discovery as R
    a = R.parse_args([])
    # ⚠️ 这里不能写 float(DEFAULT_CFG["max_head_dev"])——它默认是 None，
    #    float(None) 会抛 TypeError。这类"默认值改成 None 后旧断言炸掉"
    #    正是本测试想防的运行时错误，只是换了个方向。
    assert a.max_head_dev is None, \
        "H6 旧硬约束的 CLI 默认应为 None（现行为连续惩罚）"
    assert a.p_head_dev == DEFAULT_CFG["p_head_dev"], \
        "CLI 的 --p-head-dev 默认与 DEFAULT_CFG 漂移（两处写死会失同步）"
    assert a.head_dev_ref == DEFAULT_CFG["head_dev_ref"]
    assert a.min_raw_net_ann == DEFAULT_CFG["min_raw_net_ann"], \
        "CLI 的 H8 默认与生产口径漂移"
    assert a.min_raw_net_ann == 0.0, "H8 生产默认应为 0.0"
    assert R.parse_args(["--max-head-dev", "0"]).max_head_dev == 0
    assert R.parse_args(["--p-head-dev", "0"]).p_head_dev == 0
    assert a.min_cs_dispersion == float(DEFAULT_CFG["min_cs_dispersion"])
    assert R.parse_args(["--min-cs-dispersion", "0"]).min_cs_dispersion == 0


# ================================================================ F H7 反退化
def test_self_corr_is_rejected_structurally():
    """
    本轮最重要的护栏：f(x,x) 数学上恒等于常数，不能进入搜索空间。
    实测 ts_corr(illiq,illiq,120) 通过全部旧约束、候选中排第 3、净年化 24.5%，
    其 TopK 完全由 double 的第 12 位小数决定。
    """
    from pkg.discovery.expression import validate
    atoms_ok = ["illiq", "close", "open"]
    bad = [
        ("ts_corr", ("atom", "illiq"), ("atom", "illiq"), 120),
        ("sub", ("atom", "close"), ("atom", "close")),
        ("div", ("atom", "open"), ("atom", "open")),
        # 嵌套在深层也要能抓到
        ("neg", ("ts_corr", ("atom", "close"), ("atom", "close"), 60)),
        ("mul", ("atom", "close"),
         ("div", ("atom", "illiq"), ("atom", "illiq"))),
    ]
    for e in bad:
        ok, why = validate(e, atoms_ok)
        assert not ok, f"自反常量表达式本应被拒：{e}"
        assert "自反" in why, why

    # 不能误杀：合法用法必须放行
    good = [
        ("ts_corr", ("atom", "illiq"), ("atom", "close"), 120),
        ("sub", ("atom", "close"), ("atom", "open")),
        ("div", ("atom", "close"), ("atom", "open")),
        # add/mul/ratio 的 f(x,x) 并非常数，必须放行：
        #   add(x,x)=2x   mul(x,x)=x²   ratio(x,x)=x/(|x|+1e-9)≈sign(x)
        ("add", ("atom", "close"), ("atom", "close")),
        ("mul", ("atom", "close"), ("atom", "close")),
        ("ratio", ("atom", "close"), ("atom", "close")),
    ]
    for e in good:
        ok, why = validate(e, atoms_ok)
        assert ok, f"误杀合法表达式 {e}：{why}"

    # 自反常量算子的集合必须恰好是这三个，多一个会误杀，少一个会漏放
    from pkg.discovery.expression import SELF_CONST_OPS
    assert SELF_CONST_OPS == {"ts_corr", "sub", "div"}, SELF_CONST_OPS


def test_random_expr_generator_never_emits_self_constant():
    """生成器在 validate 把关后，不应再吐出任何自反常量。"""
    import numpy as np
    from pkg.discovery.expression import random_expr, _self_constant, validate
    rng = np.random.default_rng(7)
    names = ["close", "open", "illiq", "amount", "pb", "gap"]
    n_ok = 0
    for _ in range(400):
        e = random_expr(rng, names, max_nodes=6)
        if validate(e, names)[0]:
            n_ok += 1
            assert not _self_constant(e), f"validate 放行了自反常量：{e}"
    assert n_ok > 50, f"生成器有效率过低（{n_ok}/400），样本不足以说明问题"


def _disp_fixture(constant: bool, n_dates: int = 40, n_stocks: int = 400,
                  seed: int = 11):
    """造一个横截面因子：constant=True 时每行都是 1 ± 1e-12 的浮点噪声。

    日期必须唯一 —— 重复 index 会让 pandas 在 reindex 时报
    「cannot reindex on an axis with duplicate labels」。
    """
    import numpy as np
    rng = np.random.default_rng(seed)
    dates = [f"20{24 + i // 12:02d}{i % 12 + 1:02d}28" for i in range(n_dates)]
    cols = [f"{i:06d}.SZ" for i in range(n_stocks)]
    if constant:
        arr = 1.0 + rng.normal(0, 1e-12, size=(n_dates, n_stocks))
    else:
        arr = rng.normal(0, 1.0, size=(n_dates, n_stocks))
    return pd.DataFrame(arr, index=dates, columns=cols)


def test_cross_section_dispersion_separates_constant_from_real():
    """
    标定测试：区分度必须把「浮点噪声常量」与「真因子」分开至少 6 个数量级。
    实测口径（真实数据）：退化 3 条 <= 4.6e-11，最近正常 9.2e-3。
    """
    from pkg.factor.evaluate import cross_section_dispersion
    d_const = cross_section_dispersion(_disp_fixture(True))
    d_real = cross_section_dispersion(_disp_fixture(False))
    assert d_const is not None and d_real is not None
    assert d_const < 1e-9, f"常量因子的区分度应接近 0，实得 {d_const:.3e}"
    assert d_real > 1e-3, f"真因子的区分度不应被判小，实得 {d_real:.3e}"
    assert d_real / d_const > 1e6, "分离度不足 6 个数量级"


def test_h7_rejects_constant_candidate():
    """H7 必须真的拒——否则常数因子照样进候选表。"""
    c = _cfg(min_cs_dispersion=H7_TH)
    r = score_candidate(_ok_ev(cs_dispersion=4.6e-11),
                        ("atom", "close"), c)
    assert not r["passed"], "区分度 4.6e-11（≈常量）本应由 H7 淘汰"
    assert any(str(x).startswith("H7") for x in r["rejects"]), r["rejects"]

    ok = score_candidate(_ok_ev(cs_dispersion=9.2e-3),
                         ("atom", "close"), c)
    assert ok["passed"], ok["rejects"]


def test_h7_is_fail_closed_when_dispersion_missing():
    """
    同 H6 政策：算不出区分度 = 无法验证 = 淘汰。
    这里尤其不能宽松——常量因子恰好最容易让下游统计量退化成 NaN，
    若把 NaN 当通过，等于对最该拦的那一类网开一面。
    """
    c = _cfg(min_cs_dispersion=H7_TH)
    ev = _ok_ev()
    del ev["cs_dispersion"]
    r = score_candidate(ev, ("atom", "close"), c)
    assert not r["passed"], "缺少区分度时应 fail-closed"
    assert any("H7" in x and "无法计算" in x for x in r["rejects"]), r["rejects"]

    r2 = score_candidate(_ok_ev(cs_dispersion=float("nan")),
                         ("atom", "close"), c)
    assert not r2["passed"], "NaN 区分度必须被拒，不能被当作通过"

    off = score_candidate(ev, ("atom", "close"), _cfg())
    assert off["passed"], "显式关闭 H7 时应放行"


def test_h7_threshold_is_exclusive_at_boundary():
    """边界语义：与 H6 的「>= 即拒」相反，H7 是「< 即拒」，等于阈值应放行。"""
    c = _cfg(min_cs_dispersion=H7_TH)
    assert score_candidate(_ok_ev(cs_dispersion=H7_TH), ("atom", "close"),
                           c)["passed"]
    assert not score_candidate(_ok_ev(cs_dispersion=H7_TH * 0.99),
                               ("atom", "close"), c)["passed"]


def test_dispersion_must_be_measured_before_neutralization():
    """
    本轮最重要的架构不变量，且方向与 H6【相反】：

      中性化在 rank 空间做，rank 抹掉量级信息 ——
      1±1e-12 的浮点噪声经 rank 后是一组完整的 0..1 均匀排列，
      与真因子完全无法区分。
      实测：常量矩阵中性化后 cs_dispersion 从 ~1e-13 变成 0.537。

    ⇒ 若把 H7 也放在中性化之后算（像 H6 那样），
      它会恰好放过自己该拦的那一类：常数表达式。

    这个不变量必须被测到，否则将来有人为了「代码对称好看」
    把 H7 挪到中性化之后，护栏会静默失效。
    """
    import numpy as np
    from pkg.factor.evaluate import cross_section_dispersion
    from pkg.factor.style import StyleNeutralizer

    d = _disp_fixture(True)
    # 必须给 >= min_benches(默认 3) 个基准，否则 StyleNeutralizer 会把
    # 每一期判为 valid=False 全部跳过，residualize 返回全 NaN。
    rng = np.random.default_rng(5)
    benches = {f"B{i}": pd.DataFrame(rng.normal(0, 1, size=d.shape),
                                    index=d.index, columns=d.columns)
               for i in range(3)}
    before = cross_section_dispersion(d)
    after = cross_section_dispersion(StyleNeutralizer(benches).residualize(d)[0])

    assert before is not None and before < 1e-9, \
        f"中性化前：常量因子必须被判为常量，实得 {before}"
    assert after is not None and after > 0.1, \
        f"中性化后 rank 已经把噪声变成完整排列，应失去退化特征，实得 {after}"
    assert after / before > 1e6, \
        "中性化前后差异不足 6 个数量级 —— 说明本题设已不成立，需重审 H7 的取数位置"


def test_dispersion_keeps_working_after_realistic_noise():
    """
    边界：区分度不能对「只是量级很大」的真因子误报。
    total_mv ~1e9 的真实因子，其 ratio 必须远高于阈值。
    """
    import numpy as np
    from pkg.factor.evaluate import cross_section_dispersion
    rng = np.random.default_rng(9)
    d = pd.DataFrame(
        rng.lognormal(mean=22, sigma=1.0, size=(40, 400)),
        index=[f"2024{i // 12:01d}{i % 12 + 1:02d}28" for i in range(40)],
        columns=[f"{i:06d}.SZ" for i in range(400)])
    disp = cross_section_dispersion(d)
    assert disp is not None and disp > 1e-3, f"大尺度真因子被误判：{disp}"


# ================================================================ G 表达式键的完整性
# 背景（2026-09-27 实测的严重缺陷）：
#   to_key 对 kind=="ts" 的算子漏写了窗口参数，于是
#     to_key(ts_max(circ_mv,20)) == to_key(ts_max(circ_mv,120))
#   而 compile_expr 的编译缓存与 run_search 的 evaluated 都按 to_key 索引，
#   后果不是「慢」而是【数据错误】——后编译的窗口拿到先编译窗口的数据。
#   证据：ts_max(circ_mv,120) 在报告里记 11.31%，用空缓存重算是 17.13%。
#   同一族的 bin_ts 分支【本来就带窗口】，这个不对称正是漏写的证据。
def test_to_key_distinguishes_ts_windows():
    """
    kind=="ts" 的算子，窗口必须进 key。
    这条测试存在的唯一目的就是防止那个漏写被重新引入。
    """
    from pkg.discovery.expression import to_key

    pairs = [
        ("ts_max", "circ_mv", 20, 120),
        ("ts_std", "ep", 5, 20),
        ("ts_sum", "amount", 10, 60),
        ("decay_linear", "close", 5, 20),
        ("delta", "open", 20, 60),
        ("pct_change", "close", 5, 120),
        ("ts_rank", "gap", 10, 60),
        ("ts_skew", "ret_1d", 20, 60),
    ]
    for op, atom, w1, w2 in pairs:
        a = (op, ("atom", atom), w1)
        b = (op, ("atom", atom), w2)
        ka, kb = to_key(a), to_key(b)
        assert ka != kb, (
            f"{op} 不同窗口撞同一个 key：{ka} == {kb} —— "
            f"key 里漏了窗口，编译缓存会跨窗口串味（数据错误，非性能问题）")
        assert str(w1) in ka and str(w2) in kb, \
            f"{op} 的 key 里看不到窗口号：{ka} / {kb}"


def test_to_key_ts_and_bin_ts_are_consistent():
    """
    ts 与 bin_ts 两个分支对「窗口是否进 key」必须一致。
    它们不一致本身就是缺陷信号（历史上就是 bin_ts 带了、ts 没带）。
    """
    from pkg.discovery.expression import to_key

    ts_pair = [to_key(("ts_max", ("atom", "circ_mv"), w)) for w in (20, 120)]
    bin_pair = [to_key(("ts_corr", ("atom", "open"), ("atom", "close"), w))
                for w in (20, 120)]
    assert ts_pair[0] != ts_pair[1], "ts 分支未区分窗口"
    assert bin_pair[0] != bin_pair[1], "bin_ts 分支未区分窗口"


def test_compile_cache_does_not_leak_across_windows():
    """
    行为测试：用【同一个缓存】先后编译同算子不同窗口，结果必须与各自
    用空缓存编译的结果逐位一致。
    这条测试不依赖 to_key 的实现细节，直接测「数据有没有被串味」。
    """
    import numpy as np
    from pkg.discovery.expression import compile_expr

    dates = [f"2024{m:02d}28" for m in range(1, 13)]
    cols = [f"{i:06d}.SZ" for i in range(40)]
    rng = np.random.default_rng(11)
    atoms = {
        "x": pd.DataFrame(rng.normal(0, 1, size=(len(dates), len(cols))).cumsum(0),
                          index=dates, columns=cols),
        "y": pd.DataFrame(rng.normal(0, 1, size=(len(dates), len(cols))),
                          index=dates, columns=cols),
    }
    ex20 = ("ts_max", ("atom", "x"), 5)
    ex120 = ("ts_std", ("atom", "x"), 10)

    shared: dict = {}
    a1 = compile_expr(ex20, atoms, None, shared)
    b1 = compile_expr(ex120, atoms, None, shared)
    a2 = compile_expr(ex20, atoms, None, {})
    b2 = compile_expr(ex120, atoms, None, {})

    assert a1 is not None and b1 is not None, "编译失败，题设不成立"
    assert _same(a1, a2), \
        "共享缓存下 ts_max(x,5) 与空缓存不一致 —— 缓存跨窗口串味"
    assert _same(b1, b2), \
        "共享缓存下 ts_std(x,10) 与空缓存不一致 —— 缓存跨窗口串味"
    assert not _same(a1, b1), "两个不同窗口编译出同一份数据，题设不成立"


def test_parse_expr_roundtrips_to_str():
    """
    parse_expr 必须与 to_str 互为逆运算。
    报告里只存字符串，复演历史候选（换中性化档重评、做阈值扫描）
    全靠这个往返；不成立就无法复现任何历史结论。
    """
    from pkg.discovery.expression import parse_expr, to_str

    cases = [
        "illiq",
        "cs_zscore(total_mv)",
        "neg(cs_rank(size))",
        "ts_max(add(cs_zscore(open),total_mv),120)",
        "ts_corr(close,div(low,high),120)",
        "neg(ts_corr(ts_skew(ret_1d,60),size,60))",
        "ts_corr(pct_change(close,5),pct_change(ts_std(ep,20),5),20)",
        "decay_linear(sub(cs_winsorize(pre_close),close_pos),10)",
    ]
    for c in cases:
        assert to_str(parse_expr(c)) == c, f"往返失败：{c}"
    # 叶子必须解析成 ("atom", name) 而不是裸字符串：
    # 裸字符串会让 compile_expr 静默返回 None，表现为「所有候选都编译失败」。
    leaf = parse_expr("illiq")
    assert isinstance(leaf, tuple) and leaf[0] == "atom" and leaf[1] == "illiq", \
        f"叶子解析结果不对：{leaf!r}"


def test_parse_expr_rejects_garbage():
    """解析器要报错，不要静默返回一个错树。"""
    from pkg.discovery.expression import parse_expr
    for bad in ["ts_max(x,20", "nosuchop(x)", "ts_max(x"]:
        try:
            parse_expr(bad)
        except ValueError:
            continue
        raise AssertionError(f"非法表达式未被拒绝：{bad}")


# ================================================================ H H8 原始净年化
def test_h8_is_on_in_production_by_default():
    """
    ⚠️ 口径已于 2026-09-27 晚由 Kaka 定案：**H8 进生产**，默认 0.0。
    口径定之前它必须是默认关闭的（建模决策不是数据问题，不许悄悄改默认值）；
    口径定之后它必须是默认开的 —— 若有人"为了历史可复现"把默认改回 None，
    生产就会静默回到"允许靠减去负相关投影翻正"的旧行为，这里会红。
    ⚠️ 断言必须写 `== 0.0` 而不是 `is not None`：0 是 H8 唯一有意义的取值，
       写成"非 None 即可"会让默认值漂到 0.05 之类也照样通过。
    """
    from pkg.discovery.objective import DEFAULT_CFG as DC, score_candidate

    assert DC["min_raw_net_ann"] == 0.0, \
        "H8 生产默认应为 0.0（Kaka 2026-09-27 决定：残差多头组合不算合法 alpha）"
    r = score_candidate(_ok_ev(raw_long_only_net={"net_ann_ret": -0.5}),
                        ("atom", "x"))
    assert not r["passed"], \
        "H8 默认(0.0)下，原始净年化为负的候选必须被拒"
    assert any(str(x).startswith("H8") for x in r["rejects"]), r["rejects"]
    # 关闭 H8 的路径（对照实验）仍须可用
    off = score_candidate(_ok_ev(raw_long_only_net={"net_ann_ret": -0.5}),
                          ("atom", "x"), _cfg())
    assert off["passed"], "显式关闭 H8 时应放行"


def test_h8_rejects_negative_raw_return():
    """
    H8 开 = 要求候选【自己】赚钱。
    实测场景：core 路径 10 条候选里 8 条原始净年化为负（−6.9%~−22.5%），
    靠中性化减去负相关的风格投影才翻正。H8 拦的就是这一类。
    """
    from pkg.discovery.objective import score_candidate

    cfg = _cfg(min_raw_net_ann=0.0)
    bad = score_candidate(_ok_ev(raw_long_only_net={"net_ann_ret": -0.0846}),
                          ("atom", "x"), cfg)
    assert not bad["passed"], "H8 未拦住原始净年化为负的候选"
    assert any(str(x).startswith("H8") for x in bad["rejects"]), \
        f"拒绝原因里没有 H8：{bad['rejects']}"

    good = score_candidate(_ok_ev(raw_long_only_net={"net_ann_ret": 0.0991}),
                           ("atom", "x"), cfg)
    assert good["passed"], f"原始净年化为正却被拒：{good['rejects']}"


def test_h8_zero_threshold_is_active_not_treated_as_off():
    """
    ⚠️ 回归点：H8 的合法取值包含 0.0（语义「必须 > 0」）。
    任何写 `if mrn:` 的地方都会把 0.0 静默当成「关闭」，
    恰好把最该开的那一档关掉，而且完全没有报错。
    """
    from pkg.discovery.objective import describe, score_candidate

    d = describe({"min_raw_net_ann": 0.0})
    assert "中性化前净年化> 0" in d, f"0.0 被判成关闭：{d}"
    assert "已关闭" not in d.split("仅诊断")[0].split("中性化前净年化")[-1][:6], \
        f"H8 显示成了已关闭：{d}"
    r = score_candidate(_ok_ev(raw_long_only_net={"net_ann_ret": -0.01}),
                        ("atom", "x"), _cfg(min_raw_net_ann=0.0))
    assert not r["passed"], "min_raw_net_ann=0.0 未生效（被当成关闭了）"
    # 关闭态文案：必须显式传 None 才是关闭（默认已是 0.0）
    assert "中性化前净年化(已关闭)" in describe({"min_raw_net_ann": None}), \
        "关闭态文案不对"
    assert "中性化前净年化> 0" in describe({}), \
        "默认态文案应为「> 0」（H8 进生产后默认即开启）"


def test_h8_is_fail_closed_when_raw_missing():
    """开了 H8 却拿不到原始绩效 ⇒ 淘汰，不能放行。"""
    from pkg.discovery.objective import score_candidate

    cfg = {"min_raw_net_ann": 0.0}
    for ev in (_ok_ev(), _ok_ev(raw_long_only_net=None),
               _ok_ev(raw_long_only_net={"insufficient": True}),
               _ok_ev(raw_long_only_net={"net_ann_ret": None})):
        r = score_candidate(ev, ("atom", "x"), cfg)
        assert not r["passed"], f"未 fail-closed：{ev.get('raw_long_only_net')}"
        assert any(str(x).startswith("H8") for x in r["rejects"]), r["rejects"]


def test_h8_threshold_is_strict_at_boundary():
    """
    语义是「必须 > 阈值」，故恰好等于阈值应被拒。
    同 H7 的边界口径测试：差一个等号就是「零信息候选刚好过关」。
    """
    from pkg.discovery.objective import score_candidate

    cfg = {"min_raw_net_ann": 0.0}
    eq = score_candidate(_ok_ev(raw_long_only_net={"net_ann_ret": 0.0}),
                         ("atom", "x"), cfg)
    assert not eq["passed"], "恰好等于阈值的原始净年化被放行了"
    eps = score_candidate(_ok_ev(raw_long_only_net={"net_ann_ret": 1e-9}),
                          ("atom", "x"), cfg)
    assert eps["passed"], f"略高于阈值却被拒：{eps['rejects']}"


def test_h5_no_longer_lets_nan_pass_silently():
    """
    与 H7 同型的 NaN 漏洞：写成 `ann <= 0` 时，NaN 会静默通过 H5。
    已改成 `not (ann > 0)`。这里锁住修复。
    """
    from pkg.discovery.objective import score_candidate

    r = score_candidate(_ok_ev(long_only_net={
        "avg_universe": 2000, "net_ann_ret": float("nan"),
        "net_Calmar": 1.2, "win_rate_monthly": 0.6, "mean_turnover": 0.3,
        "by_year_net": {}}), ("atom", "x"))
    assert not r["passed"], "NaN 净年化静默通过了 H5"
    assert any(str(x).startswith("H5") for x in r["rejects"]), r["rejects"]


def test_score_candidate_keeps_components_when_rejected():
    """
    被拒时也要算出 components / score_if_passed / constraint_pass。
    这是「离线阈值扫描」的前提：没有它，任何阈值分析都只能靠重跑搜索，
    而重跑搜索会换一批种群 ⇒ 变成失控对照。
    """
    from pkg.discovery.objective import score_candidate

    r = score_candidate(_ok_ev(head_exposure={"max_style": "ILLIQ",
                                              "max_dev": 0.9,
                                              "verdict": "head_tilt"}),
                        ("atom", "x"), _cfg(max_head_dev=0.25))
    assert not r["passed"], "题设不成立：该候选应被 H6 拒"
    assert r["components"].get("net_ann") == 0.25, \
        f"被拒时丢了 components：{r['components']}"
    assert r["score_if_passed"] is not None, "被拒时没算 score_if_passed"
    cps = r.get("constraint_pass") or {}
    assert cps.get("H6") is False, f"constraint_pass 未记录 H6：{cps}"
    # ⚠️ 只断言【已记录】的那些：_cfg() 关掉了可选约束，其键本就不该出现。
    #    早期写成硬列 ("H1",...,"H7") 会在默认值变动后假红（H7 被关 ⇒ 键缺失）。
    assert all(v for k, v in cps.items() if k != "H6"), \
        f"除 H6 外的约束应全过：{cps}"
    assert cps.get("H1") and cps.get("H5"), f"必需键缺失：{cps}"


def test_penalty_does_not_affect_pass_reject_only_score():
    """
    ⚠️ 惩罚项与硬约束的机制差别（必须显式锁住，否则很容易被误改）：
      硬约束：dev 超阈值 ⇒ passed=False（改变【谁能进候选集】）
      惩罚项：dev 越大 ⇒ score 越低（只改变【排序】，不淘汰任何人）
    若惩罚项把候选淘汰了，说明代码里混进了淘汰逻辑。
    """
    from pkg.discovery.objective import score_candidate

    hi = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": 0.45,
                               "verdict": "head_tilt"})
    r = score_candidate(hi, ("atom", "x"), _cfg(p_head_dev=1.0))
    assert r["passed"], \
        f"惩罚项不该淘汰候选（它只调排序）：{r['rejects']}"
    lo = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": 0.05,
                               "verdict": "head_neutral"})
    s_lo = score_candidate(lo, ("atom", "x"), _cfg(p_head_dev=1.0))["score"]
    assert r["score"] < s_lo, f"高暴露候选的分数应更低：{r['score']} vs {s_lo}"


def test_constraint_pass_enables_offline_threshold_replay():
    """
    直接演示离线阈值重放：同一条候选，只改 H6 阈值，
    constraint_pass 的「其他约束」部分必须不变 —— 这正是可离线重放的依据。
    """
    from pkg.discovery.objective import score_candidate

    ev = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": 0.26,
                               "verdict": "head_tilt"})
    # ⚠️ 显式关掉惩罚项（p_head_dev=0）：本测试要隔离的是【硬约束阈值】的作用，
    #    若让默认的惩罚项也生效，两次调用的分数差里就混进了惩罚项，
    #    而本测试断言的是「其他约束的判读结果不变」，不是分数。
    lo = score_candidate(ev, ("atom", "x"),
                         _cfg(max_head_dev=0.25))
    hi = score_candidate(ev, ("atom", "x"),
                         _cfg(max_head_dev=0.30))
    assert not lo["passed"] and hi["passed"], \
        "同一 head_dev=0.26 在 0.25 下应拒、0.30 下应过"
    other = tuple(h for h in ("H1", "H2", "H3", "H4", "H5", "H7")
                  if h in lo["constraint_pass"])
    assert len(other) >= 4, f"可用于对照的约束太少：{lo['constraint_pass']}"
    assert all(lo["constraint_pass"][h] == hi["constraint_pass"][h]
               for h in other), "改 H6 阈值影响了其他约束的判读结果"


# ================================================= I H8 在 none 路径上是恒等式
def _eval_fixture(n_dates: int = 24, n_stocks: int = 400, seed: int = 5):
    """够 evaluate_monthly 出 ic 的最小平板（需 >= 12 期）。"""
    rng = np.random.default_rng(seed)
    dates = [f"20{24 + i // 12:02d}{i % 12 + 1:02d}28" for i in range(n_dates)]
    cols = [f"{i:06d}.SZ" for i in range(n_stocks)]
    fac = pd.DataFrame(rng.normal(size=(n_dates, n_stocks)),
                       index=dates, columns=cols)
    fwd = pd.DataFrame(rng.normal(0, 0.05, size=(n_dates, n_stocks)),
                       index=dates, columns=cols)
    return fac, fwd, dates


class _FakeNeutralizer:
    """只为验证【分支】而存在：把截面乘 0.9（不改秩），并留下一个诊断标记。"""

    def __init__(self):
        self.calls = 0

    def residualize(self, facm):
        self.calls += 1
        return facm * 0.9, {"note": "fake"}


def _h8_eval(neutralizer):
    """跑一次 _eval_expr，返回 (结果, topk_net_ann 被调用次数)。"""
    from pkg.discovery import search as SE

    fac, fwd, dates = _eval_fixture()
    cfg = dict(DEFAULT_CFG, top_k=10, cost_one_way_bps=10.0,
               min_raw_net_ann=0.0)          # 0.0 是【打开】，不是关闭
    hit = {"n": 0}
    real = SE.E.topk_net_ann

    def spy(*a, **kw):
        hit["n"] += 1
        return real(*a, **kw)

    SE.E.topk_net_ann = spy
    try:
        r = SE._eval_expr(("atom", "close"), {"close": fac}, fwd, dates,
                          None, None, cfg, SE.ExprCache(4),
                          neutralizer, None)
    finally:
        SE.E.topk_net_ann = real
    return r, hit["n"]


def test_h8_none_path_is_identity_not_independent_evidence():
    """
    ⚠️ 本轮最容易被误读的一点：neutralize_set="none" 时，
    H8 的「中性化前净年化」与 H5 的「净年化」是【同一个数字】。

    原始截面 == 被打分截面 ⇒ raw_long_only_net 必须直接复用 long_only_net。
    下面的 spy 会让「另算一次」抛异常：一旦有人把这条复用当成
    「可优化掉的重复计算」删掉，测试立刻红。

    为什么必须锁住：否则会出现「H8 与 H5 在 none 路径上互相印证」这种读法，
    而实际上它们是一条证据被数了两遍。
    """
    r, n_called = _h8_eval(None)
    assert n_called == 0, (
        f"none 路径不该另算一次原始净年化（调用了 {n_called} 次）——"
        "那是恒等式复用，不是可以省掉的重复计算")
    assert r["diagnostics"].get("raw_net_ann") == r["components"].get("net_ann"), (
        "none 路径下 H8 判据与 H5 判据不是同一个数："
        f"raw={r['diagnostics'].get('raw_net_ann')} "
        f"net={r['components'].get('net_ann')}")


def test_h8_does_recompute_when_neutralization_is_on():
    """反向锁：开了中性化就必须【真的另算】，否则 H8 恒等于 H5（永远放行）。"""
    nz = _FakeNeutralizer()
    r, n_called = _h8_eval(nz)
    assert nz.calls == 1, "中性化没被调用，题设不成立"
    assert n_called == 1, (
        f"开了中性化却没另算原始净年化（调用 {n_called} 次）——"
        "此时 H8 会静默退化成 H5 的副本，等于没有这道约束")


def test_h8_reads_raw_slice_not_the_scored_slice():
    """
    中性化打开时，H8 判据必须来自【中性化前】的截面。
    这里用一个「把截面整体反向」的假中性化器：反向后排名完全倒置，
    被打分绩效应当与原截面不同；若 H8 误取打分后的绩效，两者会相等。
    """
    from pkg.discovery import search as SE

    class _Flip:
        def residualize(self, facm):
            return -facm, {"note": "flip"}

    fac, fwd, dates = _eval_fixture(seed=9)
    cfg = dict(DEFAULT_CFG, top_k=10, cost_one_way_bps=10.0,
               min_raw_net_ann=0.0)
    r = SE._eval_expr(("atom", "close"), {"close": fac}, fwd, dates,
                      None, None, cfg, SE.ExprCache(4), _Flip(), None)
    raw = r["diagnostics"].get("raw_net_ann")
    net = r["components"].get("net_ann")
    assert raw is not None, "原始净年化没算出来"
    assert raw != net, (
        "中性化把截面完全翻转了，H8 判据却与 H5 判据相同 —— "
        f"说明 H8 读错了截面（raw={raw}, net={net}）")


# ============================================= J 报告计数的口径必须一致
def _tiny_search(seed: int = 42):
    """最小可跑的 run_search：2 代 × 12 条，0.3 秒。"""
    from pkg.discovery import search as SE

    rng = np.random.default_rng(3)
    dates = [f"20{24 + i // 12:02d}{i % 12 + 1:02d}28" for i in range(24)]
    cols = [f"{i:06d}.SZ" for i in range(400)]
    mk = lambda: pd.DataFrame(rng.normal(size=(24, 400)),  # noqa: E731
                              index=dates, columns=cols)
    atoms = {"close": mk(), "amount": mk(), "total_mv": mk()}
    fwd = pd.DataFrame(rng.normal(0, 0.05, size=(24, 400)),
                       index=dates, columns=cols)
    cfg = dict(SE.SEARCH_DEFAULTS, population=12, generations=2, elite=4,
               keep_top=3, seed=seed, neutralize_set="none")
    cfg.update({"min_periods": 6, "min_universe": 100, "min_oos_same_sign": 0.0,
                "min_breakeven_bps": -1e9, "max_head_dev": None,
                "min_cs_dispersion": None, "min_raw_net_ann": None})
    return SE.run_search(atoms, fwd, dates, ind=None, amount=None,
                         cfg=cfg, verbose=False)


def test_report_count_keys_share_one_scope():
    """
    回归点（2026-09-27 实测缺陷）：`n_evaluated` 用【跨代累积唯一】口径，
    而 `n_passed` 曾经用 `len(scored)` = 【最后一代】口径。
    两个相邻的键、两套口径 ⇒ 「评估 324、通过 48、通过率 15%」这种读法全错
    （`_2000` 真实累积通过是 166/324）。

    这里锁住：两个键都必须能从 evaluated_diag 复算出来（即同为累积口径），
    最后一代的规模单独放在 *_last_gen 里。
    """
    res = _tiny_search()
    diag = res["evaluated_diag"]

    assert res["n_evaluated"] == len(diag), "n_evaluated 与 dump 长度不一致"
    assert res["n_passed"] == sum(1 for r in diag if r["passed"]), (
        "n_passed 不是累积唯一口径（疑似又用回最后一代的 len(scored)）")
    assert res["n_evaluated_last_gen"] <= res["n_evaluated"]
    assert res["n_passed_last_gen"] <= res["n_passed"]


def test_reject_reasons_are_deduplicated_across_generations():
    """
    回归点：`reject_counter` 在【每一代】对当前种群重新累加，
    精英被保留 N 代 ⇒ 同一个表达式被计 N 次。它会给出「H5 拒了 167 条」
    这类看着合理、但回答不了「这道约束拦掉了多少条候选」的数字。

    报告里的 reject_reasons 必须等于从 evaluated_diag 复算的唯一口径值；
    旧的逐代累加值改名保留在 reject_reasons_per_gen_tally 里。
    """
    res = _tiny_search()
    want: dict = {}
    for r in res["evaluated_diag"]:
        for why in (r.get("rejects") or []):
            tag = str(why).split()[0]
            want[tag] = want.get(tag, 0) + 1

    got = {k: v for k, v in res["reject_reasons"].items() if v}
    assert got == want, f"拒绝分布不是唯一口径：报告 {got}，复算 {want}"

    tally = res["reject_reasons_per_gen_tally"]
    assert sum(tally.values()) >= sum(want.values()), \
        "逐代累加值不可能少于唯一口径值"
    # 精英保留 ⇒ 同一表达式必然跨代重评 ⇒ 两个口径应当真的不同，
    # 否则这条测试没有分辨力（若将来改成不保留精英，这里会先红）。
    assert sum(tally.values()) > sum(want.values()), (
        "逐代累加与唯一口径相同 —— 这条测试失去了分辨力，"
        "请检查 seed / population / elite 是否被改得不再重复评估")


def test_evaluated_diag_carries_both_expr_serializations():
    """
    回归点：`evaluated_diag` 原来只有一个 `expr` 字段，装的却是 to_key 的输出，
    而同一份报告里 `candidates[].expr` 装的是 to_str —— 同名不同格式。

    后果不是报错，是静默失败：`parse_expr("ts_max(atom:ret_1d,5)")` 会把叶子
    读成字符串 "atom:ret_1d"，得到的树里原子名是假的，
    `compile_expr` 查不到这个原子就返回 None ⇒「所有候选都编译失败」。

    现在 dump 里同时给：
      expr     = to_str，与 candidates[].expr 同格式，可被 parse_expr 反解
      expr_key = to_key，本 dump 的去重键，不可喂给 parse_expr
    """
    from pkg.discovery.expression import parse_expr, to_key, to_str

    res = _tiny_search()
    diag = res["evaluated_diag"]
    assert diag, "微型搜索没产出任何评估记录，题设不成立"

    for r in diag:
        assert "atom:" not in r["expr"], (
            f"expr 字段里出现了 to_key 的原子前缀（格式串味）：{r['expr']}")
        t = parse_expr(r["expr"])                      # 必须能反解
        assert to_str(t) == r["expr"], f"to_str 往返失败：{r['expr']}"
        assert to_key(t) == r["expr_key"], (
            f"expr 与 expr_key 不是同一个表达式：{r['expr']} / {r['expr_key']}")

    assert any(r["expr"] != r["expr_key"] for r in diag), (
        "两种序列化完全相同 —— 这条测试失去分辨力（检查是否有人把两者合一）")


def test_zero_means_off_for_h6_but_on_for_h8():
    """
    ⚠️ 同一个配置字典里，`0` 对不同约束含义【相反】：
        max_head_dev      = 0  ⇒ 关闭 H6 旧硬约束（阈值型上限，0 无意义）
        p_head_dev        = 0  ⇒ 关闭 H6' 惩罚项（系数，0 无意义）
        min_cs_dispersion = 0  ⇒ 关闭 H7
        min_raw_net_ann   = 0  ⇒ 打开 H8，且是最该开的那一档（"必须 > 0"）

    这条测试是刻意把不对称【钉住】的：它看起来像不一致，
    但语义方向确实不同（H8 的命题本身就是"严格大于零"）。
    若有人为了"统一"而把 H8 的 0 也改成关闭，这里会红并给出原因。
    反过来，命令行上 `--max-head-dev 0` 与 `--min-raw-net-ann 0`
    是【两个相反的动作】，写脚本时极易搞混 —— 这正是要显式锁住的理由。
    （本仓已踩过一次：写 2×2 对照脚本时把「H6 关」写成"不传参数"，
      而 CLI 默认是 0.25 ⇒ 四格全塌成一格。见 skill 记录。）
    """
    from pkg.discovery.objective import describe, score_candidate

    tilt = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": 0.9,
                                 "verdict": "head_tilt"})
    # H6 硬约束的 0 = 关闭（且必须同时关掉惩罚项，否则仍会被扣分）
    assert score_candidate(tilt, ("atom", "x"),
                           _cfg(max_head_dev=0))["passed"], \
        "max_head_dev=0 应为【关闭】H6，实测把它当成了最严阈值"
    # H6' 惩罚项的 0 = 关闭
    assert score_candidate(tilt, ("atom", "x"),
                           _cfg(p_head_dev=0))["passed"], \
        "p_head_dev=0 应为【关闭】惩罚项"
    # H8 的 0 = 打开（最严的一档）
    neg = _ok_ev(raw_long_only_net={"net_ann_ret": -0.01})
    assert not score_candidate(neg, ("atom", "x"),
                               _cfg(min_raw_net_ann=0))["passed"], \
        "min_raw_net_ann=0 应为【打开】H8，实测把它当成了关闭"

    # 报告口径里也要能看出这个不对称（否则读报告的人会误判配置）
    d_off = describe({**DEFAULT_CFG, "max_head_dev": 0, "p_head_dev": 0,
                      "min_raw_net_ann": 0})
    assert "头部暴露(已关闭)" in d_off, d_off
    assert "中性化前净年化> 0" in d_off, d_off


# ============================================ J H6' 连续惩罚项（2026-09-27 晚新增）
def test_head_dev_penalty_is_monotone_decreasing():
    """
    惩罚项的核心性质：dev 越大分越低，且【连续】。
    旧硬约束不满足这一点——它在阈值两侧给出相同的分数
    （0.24 与 0.249 一样过、0.251 与 0.9 一样拒），
    这正是 Kaka 决定改成连续惩罚项要解决的问题。
    """
    from pkg.discovery.objective import score_candidate

    c = _cfg(p_head_dev=1.0)
    scores = []
    for d in (0.0, 0.1, 0.2, 0.3, 0.4, 0.5):
        ev = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": d,
                                   "verdict": "head_tilt"})
        r = score_candidate(ev, ("atom", "x"), c)
        assert r["passed"], r["rejects"]
        scores.append(r["score"])
    assert all(scores[i] > scores[i + 1] for i in range(len(scores) - 1)), \
        f"惩罚项不单调：{scores}"


def test_head_dev_penalty_matches_its_closed_form():
    """逐点核对闭式值 p·max(0, dev−ref)，防止系数或 ref 被写歪。"""
    from pkg.discovery.objective import score_candidate

    p, ref = 2.0, 0.10
    zero_ev = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": 0.0,
                                    "verdict": "head_neutral"})
    s0 = score_candidate(zero_ev, ("atom", "x"), _cfg())["score"]
    for d in (0.05, 0.10, 0.20, 0.35):
        ev = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": d,
                                   "verdict": "head_tilt"})
        r = score_candidate(ev, ("atom", "x"),
                            _cfg(p_head_dev=p, head_dev_ref=ref))
        want = round(s0 - p * max(0.0, d - ref), 5)
        assert abs(r["score"] - want) < 1e-9, \
            f"dev={d}：实得 {r['score']}，闭式应为 {want}"
        # dev <= ref 时不得罚（起罚点语义）
        if d <= ref:
            assert abs(r["score"] - s0) < 1e-9, \
                f"dev={d} <= ref={ref} 时应不罚"


def test_head_dev_ref_is_only_a_constant_shift_in_the_active_region():
    """
    ⚠️ 标定事实写成测试：在候选实际所在的高 dev 区（>= 0.23），
    `max(0, d − ref)` 退化为 `d − ref` ⇒ 改 ref 只是给所有候选加同一个常数
    ⇒ 【不改变排序】。所以 ref 不是关键旋钮（真实种群 head_dev p10=0.228，
    三档 ref 的候选 top-15 实测完全相同）；真正决定行为的是 p_head_dev。
    若有人以为调 ref 能替代调 p，这里给出反证。
    """
    from pkg.discovery.objective import score_candidate

    p = 1.0
    devs = (0.26, 0.30, 0.40)
    # dev 越大分越低 ⇒ 相邻分差为负（符号别写反，这里踩过一次）
    want_gaps = [round(-p * (devs[i] - devs[i + 1]), 9)
                 for i in range(len(devs) - 1)]
    for ref in (0.0, 0.131, 0.184):
        ss = []
        for d in devs:
            ev = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": d,
                                       "verdict": "head_tilt"})
            ss.append(score_candidate(
                ev, ("atom", "x"),
                _cfg(p_head_dev=p, head_dev_ref=ref))["score"])
        gaps = [round(ss[i] - ss[i + 1], 9) for i in range(len(ss) - 1)]
        assert gaps == want_gaps, \
            f"ref={ref} 时相邻候选分差变了（{gaps} vs {want_gaps}）—— " \
            "说明 ref 在候选实际区间并非常数平移，标定结论需复核"


def test_penalty_is_off_when_p_is_zero():
    """p=0 时惩罚项必须完全不存在（分数与不带该项一致），而不是"罚 0"。"""
    from pkg.discovery.objective import score_candidate

    ev = _ok_ev(head_exposure={"max_style": "SIZE", "max_dev": 0.45,
                               "verdict": "head_tilt"})
    a = score_candidate(ev, ("atom", "x"), _cfg(p_head_dev=0))["score"]
    b = score_candidate(_ok_ev(head_exposure={"max_style": "SIZE",
                                              "max_dev": 0.0,
                                              "verdict": "head_neutral"}),
                        ("atom", "x"), _cfg(p_head_dev=0))["score"]
    assert a == b, f"p=0 时不该因 dev 不同而分差：{a} vs {b}"
    # components 里也不该出现 head_dev（它只在惩罚生效时记录）
    assert "head_dev" not in (score_candidate(
        ev, ("atom", "x"), _cfg(p_head_dev=0))["components"] or {})


def test_nonpositive_candidates_are_annotated_not_filtered():
    """
    ⚠️ 2026-09-28 Kaka 授权后的口径变更：**score <= 0 的候选进表 + 打标，不删**。

    变更前的形态（09-27 晚，同一天就被自己推翻）：`score > 0` 才进候选表。
    它的问题不是"删错了"——被删的 6 条在原始净年化上本就更差一半——而是：
      ① H6 改连续惩罚的**全部理由**是「不再淘汰任何人，只改排序」，
         而这条门槛在分数层面重新引入了拒绝；
      ② 它等价于一条 `dev ≈ 0.36~0.38` 的**隐性暴露上限**，
         与刚被否决的"阈值型暴露上限"形式不同、后果部分重叠；
      ③ 池子已按 score 降序 ⇒ 负分条目**本来就在末尾**，硬删的边际信息为 0。

    ⇒ 现在由「排序」表达"综合价值低"、由 `score_positive` 标记表达
      "扣完惩罚是负的"，两者都保留、都不隐藏信息。

    构造法：惩罚系数调到极大 ⇒ 每条候选分数都为负 ⇒ 候选表**非空**
    且每条都带 `score_positive=False`（两条断言合起来才构成因果证据：
    是"标记"在起作用，不是"评分被算坏了"）。
    """
    from pkg.discovery import search as SE

    fac, fwd, dates = _eval_fixture(n_dates=24, n_stocks=400, seed=7)
    atoms = {"close": fac, "total_mv": fac * 1.1, "amount": fac.abs()}
    cfg = dict(SE.SEARCH_DEFAULTS, population=12, generations=1, elite=4,
               keep_top=5, seed=1, neutralize_set="none")
    cfg.update({"min_periods": 6, "min_universe": 100,
                "min_oos_same_sign": 0.0, "min_breakeven_bps": -1e9,
                "max_head_dev": None, "min_cs_dispersion": None,
                "min_raw_net_ann": None})
    base = SE.run_search(atoms, fwd, dates, ind=None, amount=None,
                         cfg=cfg, verbose=False)
    assert base["score_floor"] is None, \
        "默认必须是 None（不筛）——若变回 0.0，说明口径被改动"
    assert base["n_nonpos_skipped"] == 0, \
        f"默认不该跳过任何候选：{base['n_nonpos_skipped']}"
    assert all(c["score_positive"] for c in base["candidates"]), \
        "正常配置下候选应全为正分"

    harsh = dict(cfg, p_head_dev=1e6)
    res = SE.run_search(atoms, fwd, dates, ind=None, amount=None,
                        cfg=harsh, verbose=False)
    assert res["n_passed_last_gen"] > 0, \
        "题设不成立：极端惩罚不该改变「通过硬约束」的条数（惩罚不淘汰）"
    assert res["candidates"], \
        "极端惩罚下候选表不该为空——分数下界默认【不筛】"
    assert all(c["score"] <= 0 for c in res["candidates"]), \
        "题设不成立：极端惩罚应把每条候选都压到负分"
    assert not any(c["score_positive"] for c in res["candidates"]), \
        "负分候选必须带 score_positive=False 标记（否则读者无从分辨）"
    # 排序性质：负分条目必须排在正分之后（否则"靠排序表达价值"不成立）
    scores = [c["score"] for c in res["candidates"]]
    assert scores == sorted(scores, reverse=True), \
        f"候选表未按 score 降序：{scores}"


def test_score_floor_zero_restores_the_old_filter():
    """
    对照：显式传 `score_floor=0.0` 时恢复 09-27 晚的旧行为（负分不进表）。

    这一条是为了让口径变更**可回退、可对照**：同一个参数控制两种形态，
    而不是靠改代码回退。同时钉住「跳过计数 = 池中被扫到的 <=floor 条数」
    这个口径（旧注释里写错过，把"扫到的"当成"原本能进表的"）。
    """
    from pkg.discovery import search as SE

    fac, fwd, dates = _eval_fixture(n_dates=24, n_stocks=400, seed=7)
    atoms = {"close": fac, "total_mv": fac * 1.1, "amount": fac.abs()}
    cfg = dict(SE.SEARCH_DEFAULTS, population=12, generations=1, elite=4,
               keep_top=5, seed=1, neutralize_set="none", score_floor=0.0)
    cfg.update({"min_periods": 6, "min_universe": 100,
                "min_oos_same_sign": 0.0, "min_breakeven_bps": -1e9,
                "max_head_dev": None, "min_cs_dispersion": None,
                "min_raw_net_ann": None, "p_head_dev": 1e6})
    res = SE.run_search(atoms, fwd, dates, ind=None, amount=None,
                        cfg=cfg, verbose=False)
    assert res["candidates"] == [], \
        f"score_floor=0.0 时应恢复旧行为（表为空），实得 {len(res['candidates'])}"
    assert res["n_nonpos_skipped"] > 0, "旧行为下必须有被跳过的条目"
    assert res["n_nonpos_skipped"] <= res["n_candidate_pool"], \
        "跳过数不可能超过候选池——超出说明计数口径写错了"


def test_candidate_pool_defaults_to_all_generations():
    """
    ⚠️ 2026-09-28 Kaka 定案：候选池 = **跨代累积**的全部通过者（全代取优）。

    旧口径用 `scored`（最后一代）⇒ 历史代高分只要没被留到下一代就整条缺席
    （`_2055` 漏掉全代第 2 名 0.35077）。而 09-27 零假设 20 reps 的结论是：
    真实数据的优势在**整表/中位**而不在**最佳一条**
    （`原始档 max` 真实值落在置换区间内部，`原始档 中位` 才是 1.87× 的分离）
    ⇒ 表本身就是价值载体，"表里少几条"的代价被低估了。

    构造法：同一配置跑两遍，只改 `candidate_pool`（都关掉 elitism，
    使两次的 RNG 轨迹完全一致，两池可比）。断言三条：
      ① 默认值是 all_generations；
      ② 全代池 >= 末代池，且**严格更大**（否则测不到差异）；
      ③ 两模式下 #1 的 score，全代版 >= 末代版（超集性质）。
    """
    from pkg.discovery import search as SE

    assert SE.SEARCH_DEFAULTS["candidate_pool"] == "all_generations", \
        "默认口径必须是全代取优（Kaka 2026-09-28 定案）"

    fac, fwd, dates = _eval_fixture(n_dates=24, n_stocks=400, seed=7)
    atoms = {"close": fac, "total_mv": fac * 1.1, "amount": fac.abs()}
    cfg = dict(SE.SEARCH_DEFAULTS, population=12, generations=3, elite=4,
               keep_top=40, seed=1, neutralize_set="none", elitism=False)
    cfg.update({"min_periods": 6, "min_universe": 100,
                "min_oos_same_sign": 0.0, "min_breakeven_bps": -1e9,
                "max_head_dev": None, "min_cs_dispersion": None,
                "min_raw_net_ann": None})

    allg = SE.run_search(atoms, fwd, dates, ind=None, amount=None,
                         cfg=dict(cfg, candidate_pool="all_generations"),
                         verbose=False)
    lastg = SE.run_search(atoms, fwd, dates, ind=None, amount=None,
                          cfg=dict(cfg, candidate_pool="last_gen"),
                          verbose=False)

    assert allg["n_candidate_pool"] == allg["n_pool_all_gen"], \
        "all_generations 模式下 n_candidate_pool 必须等于全代池"
    assert lastg["n_candidate_pool"] == lastg["n_pool_last_gen"], \
        "last_gen 模式下 n_candidate_pool 必须等于末代池"
    # 两次运行除池口径外完全同参 ⇒ 累积量必须逐位相同
    assert allg["n_pool_all_gen"] == lastg["n_pool_all_gen"], \
        "两次运行的「全代通过数」不该不同——说明除池口径外还有别的变量"
    assert allg["n_candidate_pool"] > lastg["n_candidate_pool"], \
        (f"全代池 {allg['n_candidate_pool']} 未大于末代池 "
         f"{lastg['n_candidate_pool']}——测不到口径差异，题设不成立")
    best_all = allg["candidates"][0]["score"]
    best_last = lastg["candidates"][0]["score"]
    assert best_all >= best_last, \
        f"全代池是末代池的超集，#1 分数不该更低：{best_all} < {best_last}"


def test_elitism_changes_trajectory_and_keeps_best_monotone():
    """
    精英保留（elitism）的判据 —— ⚠️ **2026-09-28 更正过一次，这里有教训**。

    **首版的名字是 `test_elitism_makes_best_score_monotone_across_generations`，
    名字承诺的是"单调性就是精英的判据"。四臂实测证明这句话不成立**：
    真实配置下 `elitism=False` 的臂 **best_score 同样单调**
    （A1/A2/B 均为 0.22825 → 0.24945 → 0.28595 → 0.35077 → 0.43035）。
    原因：`keep_top` 选择 + 父本取自上一代前列 ⇒ **单调是本搜索的固有性质**，
    与是否原样复制精英无关。⇒ **单调性对 elitism 没有鉴别力**，
    名字承诺因果而断言只锁现象，属于"断言-命名不符"这一类缺陷。

    **真正有鉴别力的两条（本测试现按这两条钉）**：
    1. ⭐ **搜索轨迹改变**：有/无精英下 `n_pool_all_gen` 序列必须不同
       （实测真实配置 88 → 81）。这是"精英确实进了下一代种群"的直接后果。
    2. ⭐ **单调性作为结构性保证**：开启精英后 best_score 单调不减
       （这条仍然保留，因为它是**开启后**的真实性质，只是**不能反推**无精英时失效）。
    （另注：C 臂在 gen4 就达最佳、B 臂要到 gen5 ⇒ 收敛更快，也是方向一致的旁证。）
    """
    from pkg.discovery import search as SE

    fac, fwd, dates = _eval_fixture(n_dates=24, n_stocks=400, seed=7)
    atoms = {"close": fac, "total_mv": fac * 1.1, "amount": fac.abs()}
    cfg = dict(SE.SEARCH_DEFAULTS, population=16, generations=4, elite=4,
               keep_top=5, seed=3, neutralize_set="none")
    cfg.update({"min_periods": 6, "min_universe": 100,
                "min_oos_same_sign": 0.0, "min_breakeven_bps": -1e9,
                "max_head_dev": None, "min_cs_dispersion": None,
                "min_raw_net_ann": None})

    on = SE.run_search(atoms, fwd, dates, ind=None, amount=None,
                       cfg=dict(cfg, elitism=True), verbose=False)
    assert on["elitism"] is True
    # `n_elite` 的语义边界：只有"发生了繁殖"的那几代才有意义，末代置 None。
    # 若末代也报一个数字，读者会以为"有 N 条精英被带下去"，而末代没有下一代。
    assert on["generations"][0]["n_elite"] and on["generations"][0]["n_elite"] > 0, \
        "第一代应有精英（否则精英保留没接上）"
    assert on["generations"][-1]["n_elite"] is None, \
        "末代不繁殖 ⇒ n_elite 必须为 None（报数字是「形式上正确、语义为空」）"
    bests = [g["best_score"] for g in on["generations"]
             if g["best_score"] is not None]
    assert len(bests) >= 2, "题设不成立：至少要有两代有通过者"
    for a, b in zip(bests, bests[1:]):
        assert b >= a, f"精英保留开启后 best_score 必须单调不减：{bests}"

    # 末代最佳必须等于全代最佳（这就是"精英没丢"的可观测后果）
    assert on["candidates"], "题设不成立：没有候选"
    assert on["candidates"][0]["score"] == pytest.approx(max(bests), abs=1e-9), \
        (f"末代/全代最佳不一致：候选#1 {on['candidates'][0]['score']} vs "
         f"各代最佳 {max(bests)}")

    off = SE.run_search(atoms, fwd, dates, ind=None, amount=None,
                        cfg=dict(cfg, elitism=False), verbose=False)
    assert off["elitism"] is False
    # ⭐ 主判据：关掉后**搜索轨迹必须不同**。
    # ⚠️ 不要再断言"关掉就不单调"—— 实测真实配置下关掉也单调（单调是本搜索
    #    的固有性质）。若照抄那个直觉，这条测试会在真实数据上假红/假绿。
    #    若两条轨迹完全相同，说明 elitism 开关根本没接进繁殖逻辑。
    assert [g["n_pool_all_gen"] for g in on["generations"]] != \
           [g["n_pool_all_gen"] for g in off["generations"]], \
        "elitism 开关没有改变搜索轨迹 —— 疑似没接进繁殖逻辑"


def test_candidate_table_carries_caliber_annotations():
    """
    ⚠️ 2026-09-28 Kaka 授权的 §7.12 方案 D：**表内强制标注口径三件套**。

    背景（本轮最重的一条事实）：H8 只要求【原始】净年化 > 0，实测被满足了，
    但 8 条候选里 **7 条的原始 rankIC ≤ 0**（中位 −0.0141）——
    即信号其实落在中性化后的**残差**里。
    "残差算不算合法 alpha"是建模口径决策（B/C 方案会把候选打到 1 条），
    按铁律不由数据裁决 ⇒ 处置是让读者**看得见**，而不是替读者决定。

    这里钉住五件事（缺一即"标注形同虚设"）：
      ① `raw_rankIC` / `resid_rankIC` 同时存在（不是只有一侧）；
      ② `style_explained_share` 存在；
      ③ `signal_carrier` 是 raw / resid / none 之一，且**与 IC 符号自洽**；
      ④ `head_top3` 给出头部暴露分档（按 |分位−0.5| 降序）；
      ⑤ 逐条自洽：`signal_carrier == "raw"` ⟺ `raw_rankIC > 0`。

    ⚠️ 关键在于 ⑤：标注列最容易变成"印出来但没人校验"的装饰，
       故用一条可复算的自洽式把它钉住。
    """
    from pkg.discovery import search as SE

    res, _, _ = _neutralized_search()
    cands = res["candidates"]
    assert cands, "题设不成立：中性化路径下没有候选，测不到标注"
    for c in cands:
        assert "raw_rankIC" in c, f"缺 raw_rankIC：{c['expr']}"
        assert "resid_rankIC" in c, f"缺 resid_rankIC：{c['expr']}"
        assert "style_explained_share" in c, f"缺 style_explained_share：{c['expr']}"
        assert "score_positive" in c, f"缺 score_positive：{c['expr']}"
        assert c["signal_carrier"] in ("raw", "resid", "none", "unknown"), \
            f"signal_carrier 取值非法：{c['signal_carrier']}"
        r_ic, n_ic = c.get("raw_rankIC"), c.get("resid_rankIC")
        want = ("raw" if (r_ic is not None and r_ic > 0)
                else "resid" if (n_ic is not None and n_ic > 0) else "none")
        assert c["signal_carrier"] == want, \
            (f"signal_carrier 与 IC 符号不自洽：标 {c['signal_carrier']}，"
             f"但 raw_rankIC={r_ic} / resid_rankIC={n_ic}")
        # 头部暴露分档：最多 3 条、按 |分位−0.5| 降序、与 head_exposure 的 max_style 一致
        hd = c.get("head_exposure") or {}
        top3 = c.get("head_top3") or []
        assert len(top3) <= 3
        devs = [t["dev"] for t in top3]
        assert devs == sorted(devs, reverse=True), f"分档未降序：{devs}"
        if hd.get("max_style") and top3:
            assert top3[0]["style"] == hd["max_style"], \
                "分档第一名与 head_exposure.max_style 不一致（两套口径）"
            assert top3[0]["dev"] == pytest.approx(float(hd["max_dev"]), abs=1e-9)
    # 中性化开启时 raw 与 resid 必须真的来自两次不同评估
    # （若相等，说明"原始 IC"其实读的是中性化后的值——口径混用）
    assert any(c.get("raw") for c in cands), "中性化路径下应存在 raw 快照"


def _neutralized_search():
    """
    中性化开启的最小搜索（供口径标注测试用）。

    ⚠️ 夹具必须让数据**真的带信号**，否则测不到东西：纯随机面板下
    H5（净年化 > 0）会把几乎所有候选都拒掉，候选表为空、标注无从验证。
    故造一个可预测的原子（`close = exp(0.3·sig)`）和一个与它同向的前瞻收益
    （`fwd = 0.03·sig + 噪声`）⇒ 用 close/ret_1d 的表达式能稳定过 H5。
    风格基准（SIZE / SHARES / LOWPRICE / TURN20）由另一些独立随机列构成
    ⇒ 中性化不会把信号一起洗掉，`raw` 与 `resid` 两档都有意义。
    """
    from pkg.discovery import search as SE

    rng = np.random.default_rng(11)
    dates = [f"20{24 + i // 12:02d}{i % 12 + 1:02d}28" for i in range(24)]
    cols = [f"{i:06d}.SZ" for i in range(400)]

    def mk(f=None):
        f = f or (lambda n: rng.normal(size=n))
        return pd.DataFrame(np.stack([f(400) for _ in range(24)]),
                            index=dates, columns=cols)

    sig = mk()
    atoms = {
        "close": np.exp(sig * 0.3), "open": np.exp(sig * 0.2),
        "high": np.exp(sig * 0.4), "low": np.exp(sig * 0.1),
        "pre_close": np.exp(sig * 0.25), "ret_1d": sig * 0.01,
        "total_mv": np.exp(mk().abs()), "circ_mv": np.exp(mk().abs()),
        "amount": np.exp(mk().abs()), "turnover_rate": mk().abs() + 1.0,
        "pe": mk().abs() + 5.0, "pb": mk().abs() + 1.0,
    }
    fwd = 0.03 * sig + mk(lambda n: rng.normal(0, 0.03, size=n))
    cfg = dict(SE.SEARCH_DEFAULTS, population=20, generations=2, elite=5,
               keep_top=5, seed=5, neutralize_set="core")
    cfg.update({"min_periods": 6, "min_universe": 100,
                "min_oos_same_sign": 0.0, "min_breakeven_bps": -1e9,
                "max_head_dev": None, "p_head_dev": 0.0,
                "min_cs_dispersion": None, "min_raw_net_ann": None})
    res = SE.run_search(atoms, fwd, dates, ind=None, amount=atoms["amount"],
                        cfg=cfg, verbose=False)
    return res, atoms, fwd


def test_candidate_funnel_adds_up():
    """
    ⚠️ 候选表的**漏斗恒等式**必须闭合。

    为什么需要这一条：`n_nonpos_skipped` 单独一个数**不足以**解释
    「池子里通过了 N 条却只输出 8 条」——读者会下意识把差额全算到
    分数下界头上，而它默认根本不筛（`score_floor=None`）。
    差额的大头其实是**相关性去冗余**，它另有计数但没有并排显示。

    ⇒ 把四个出口逐个计数，并用本测试钉住恒等式：
        候选池 = 分数下界 + 编译失败 + 去冗余 + 入选
        且 `候选池 == n_candidate_pool`（除非被 keep_top 提前截断）。

    ⚠️ 2026-09-28 口径变更：恒等式左边从 `n_passed_last_gen`
       （最后一代通过数）换成 `n_candidate_pool`（实际抽取候选的那个池子）。
       候选池改"全代取优"后，用末代通过数对账必然对不上——池子比它大。
       这正是 09-27 那版注释警告过的"相邻两个键、两套口径"，故一并修正。

    ⚠️ 这属于「同一件事必须有两个独立来源」的自查法：
        `len(candidates)` 由循环 push 得到，`n_redundancy_skipped` 由 continue 计数，
        两者若有一处写错（例如给 `continue` 加分支时忘了加计数），
        恒等式立刻不成立——比逐个断言各自的数值可靠得多。
    """
    from pkg.discovery import search as SE

    fac, fwd, dates = _eval_fixture(n_dates=24, n_stocks=400, seed=7)
    atoms = {"close": fac, "total_mv": fac * 1.1, "amount": fac.abs()}
    for keep_top in (3, 5, 40):
        for pool in ("all_generations", "last_gen"):
            for floor in (None, 0.0):
                cfg = dict(SE.SEARCH_DEFAULTS, population=12, generations=2,
                           elite=4, keep_top=keep_top, seed=1,
                           neutralize_set="none", candidate_pool=pool,
                           score_floor=floor)
                cfg.update({"min_periods": 6, "min_universe": 100,
                            "min_oos_same_sign": 0.0,
                            "min_breakeven_bps": -1e9,
                            "max_head_dev": None, "min_cs_dispersion": None,
                            "min_raw_net_ann": None})
                res = SE.run_search(atoms, fwd, dates, ind=None, amount=None,
                                    cfg=cfg, verbose=False)
                scanned = (res["n_nonpos_skipped"] + res["n_compile_failed"]
                           + res["n_redundancy_skipped"] + len(res["candidates"]))
                pool_n = res["n_candidate_pool"]
                tag = f"pool={pool} keep_top={keep_top} floor={floor}"
                assert scanned <= pool_n, \
                    (f"漏斗溢出：扫到 {scanned} > 候选池 {pool_n}（{tag}）")
                if res["n_keep_top_truncated"]:
                    assert len(res["candidates"]) == keep_top, \
                        (f"标了截断却没填满 keep_top："
                         f"{len(res['candidates'])} != {keep_top}（{tag}）")
                else:
                    assert scanned == pool_n, \
                        (f"漏斗不闭合：扫到 {scanned} != 候选池 {pool_n}"
                         f"（{tag}）——有出口没被计数")
                # 去冗余阈值必须回显，否则 n_redundancy_skipped 无法放回语境
                assert res["redundancy_thresh"] == cfg["redundancy_thresh"]



if __name__ == "__main__":
    if HAS_PYTEST:
        raise SystemExit(pytest.main([__file__, "-q"]))
    print("未检测到 pytest，使用自带 runner\n" + "-" * 60)
    raise SystemExit(_run_all())
