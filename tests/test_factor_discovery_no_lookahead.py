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
        ok, why = X.validate(m, names)
        assert ok, f"mutation 产出非法表达式: {X.to_str(m)} ({why})"
        c = X.crossover(base, other, rng)
        ok2, why2 = X.validate(c, names)
        assert ok2, f"crossover 产出非法表达式: {X.to_str(c)} ({why2})"


def test_random_expr_is_always_valid():
    """随机生成器产出的表达式必须能直接进搜索（否则种群会被空跑）。"""
    rng = np.random.default_rng(3)
    names = ["close", "amount", "ret_1d", "ep", "bp"]
    for d in (1, 2, 3, 4):
        for _ in range(30):
            e = X.random_expr(rng, names, depth=d)
            ok, why = X.validate(e, names)
            assert ok, f"depth={d} 产出非法: {X.to_str(e)} ({why})"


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
    }
    high_icir = {**base, "ic": {**base["ic"], "ICIR": 2.0}}
    a = score_candidate(base, ("atom", "close"), DEFAULT_CFG)
    b = score_candidate(high_icir, ("atom", "close"), DEFAULT_CFG)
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


if __name__ == "__main__":
    if HAS_PYTEST:
        raise SystemExit(pytest.main([__file__, "-q"]))
    print("未检测到 pytest，使用自带 runner\n" + "-" * 60)
    raise SystemExit(_run_all())
