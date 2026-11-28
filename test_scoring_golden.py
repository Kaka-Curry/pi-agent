# -*- coding: utf-8 -*-
"""scoring 核心数学的黄金快照测试（防拆分/重构改变行为）——全隔离版。

背景：scoring.py 的核心入口（score_cross_section / score_v3）此前零直接测试。
本测试在固定快照输入（tests/fixtures/scoring_snapshot.csv，2026-09-11 全截面 193 只）
上跑 score_cross_section，对关键输出列做 md5 哈希断言。

任何数学/权重/列变化都会让哈希失配 → 拆分 scoring.py 前先让它绿，拆完再跑必须仍绿。

──────────────── 2026-09-15 隔离改造（为什么必须改）────────────────
原实现只冻结了 weights（set_weights_override），但 score_cross_section 还读两个**活的**
外部文件，它们每天被覆盖：
  ① output/score_v2_weights.json 的 `pullback_bonus` 与 `cta` 段（reco_memory 每日 rewrite）
  ② output/cta_strategy_best.csv（VeighNa 回测产物，每日 rewrite）
于是哈希随「今天」的产物漂移，红/绿与代码无关。实测：只把 ② 换成另一天的内容，
score_v2 列就有 186/193 行变化。

现在：全部外部输入改指 tests/fixtures/ 的冻结文件，且两份夹具的 md5 被断言。
本测试不读 output/ 下任何文件（验证方式：整棵代码树复制到无 output/ 的目录里跑，仍全绿）。

哈希基线在同一提交里重新标定（_GOLDEN_HASH_FULL / _GOLDEN_HASH_V3）。
旧值 f058efec3eaad42391f164967fd6e9aa 无法从任何冻结夹具重建：当时活的 CTA 表与权重
json 都是「当日覆盖、无按日备份」的文件，24 组「权重档 × CTA 档 × CTA 表」组合全扫无一
还原（含 enforce/shadow/off/默认 0.25/blend 0.15/全 0 夏普），故只能重标一次；此后任何
漂移由「夹具 md5 + 两个哈希」双重拦住。重标不是放宽标准，是把外部依赖换成可复现输入。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

import scoring_common
import scoring_v2weights as scoring_v2weights
import sync_cta_strategies
from scoring import score_cross_section

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "tests" / "fixtures"
PANEL_FIXTURE = FIXTURES / "scoring_snapshot.csv"
WEIGHTS_FIXTURE = FIXTURES / "score_v2_weights_frozen.json"
CTA_FIXTURE = FIXTURES / "cta_lookup_frozen.csv"

# 生产活产物路径（只用来识别「需要被改指的绑定」，不读内容）
PROD_WEIGHTS_JSON = HERE / "output" / "score_v2_weights.json"

# 输入夹具指纹：夹具被动过就先看这条，**不要直接改哈希**
_FIXTURE_MD5 = {
    "scoring_snapshot.csv": "bfc7e7de72d2930833bfba59b529944a",
    "score_v2_weights_frozen.json": "705229ae6dfcd80a3aafaa4fc4cea8bd",
    "cta_lookup_frozen.csv": "fdd1e7f6e3ef83db62a29c5ab93331c6",
}

# 基线（冻结环境下标定，2026-09-15）
_GOLDEN_HASH_FULL = "4f45c4bbb1ae2aad7fcc45b0adc1c92c"  # 7 列（含 score_v2 / score_v2_factor，受 CTA 融合影响）
_GOLDEN_HASH_V3 = "51a00656521e5a0994ec1e7ccdc6ce58"  # 仅 v3 四列：与 CTA 无关，主链漂移的第一道警报

_KEY_COLS = [
    "score_v2",
    "rank_today_v2",
    "score_v3",
    "rank_today_v3",
    "score_v3_base",
    "score_v3_1d",
    "score_v2_factor",
]
_V3_COLS = ["score_v3", "rank_today_v3", "score_v3_base", "score_v3_1d"]


def _set_weights_json(target: Path) -> int:
    """把「读哪个权重文件」的内存绑定全部改指到 target，返回改了模块数。

    `_SCORE_WEIGHTS_JSON` 被 9 个 scoring_* 模块各自 `from ... import` 了一份绑定，
    只改 scoring_common 的那一份对其它模块无效 → 按 sys.modules 逐个改。
    """
    n = 0
    for mod in list(sys.modules.values()):
        if isinstance(getattr(mod, "_SCORE_WEIGHTS_JSON", None), Path):
            mod._SCORE_WEIGHTS_JSON = target
            n += 1
    return n


@pytest.fixture(autouse=True)
def _frozen_env(monkeypatch):
    """所有外部输入 → 冻结夹具；并压掉跨测试可能泄漏的模块级全局。"""
    assert WEIGHTS_FIXTURE != PROD_WEIGHTS_JSON and WEIGHTS_FIXTURE.exists()
    assert _set_weights_json(WEIGHTS_FIXTURE) >= 1, "没有任何模块持有 _SCORE_WEIGHTS_JSON → 隔离无效"
    monkeypatch.setattr(sync_cta_strategies, "CTA_OUTPUT", CTA_FIXTURE)
    monkeypatch.setattr(scoring_common, "_WEIGHTS_OVERRIDE", None)  # 权重只来自夹具
    monkeypatch.setattr(scoring_v2weights, "_AUTO_STANCE", None)  # 不被别的测试的 stance 污染
    yield
    # 收尾：改指是直接赋值（非 monkeypatch），这里无条件还原到生产路径
    _set_weights_json(PROD_WEIGHTS_JSON)


def _hash_columns(df: pd.DataFrame, cols: list[str]) -> str:
    sub = df[[c for c in cols if c in df.columns]]
    return hashlib.md5(pd.util.hash_pandas_object(sub, index=True).values.tobytes()).hexdigest()


def _run() -> pd.DataFrame:
    return score_cross_section(pd.read_csv(PANEL_FIXTURE, dtype={"ts_code": str}))


def test_fixture_fingerprints():
    for name, want in _FIXTURE_MD5.items():
        got = hashlib.md5((FIXTURES / name).read_bytes()).hexdigest()
        assert got == want, f"夹具 {name} 变了：先确认是故意的，再同步 _FIXTURE_MD5 与两个哈希基线"


def test_score_cross_section_golden_hash():
    assert _hash_columns(_run(), _KEY_COLS) == _GOLDEN_HASH_FULL


def test_score_v3_golden_hash():
    assert _hash_columns(_run(), _V3_COLS) == _GOLDEN_HASH_V3


def test_frozen_inputs_are_what_scoring_actually_uses():
    """隔离生效自检：实际生效的权重/CTA 必须来自夹具，而不是生产文件。

    生产权重档（trend/vol/ram = 0.3/0.3/0.3 → 各 1/3）与夹具档（0.2/0.35/0.3 →
    0.235/0.412/0.353）不同，所以本条能区分「读夹具」与「读生产文件」。
    """
    core = scoring_v2weights.get_v2_core_weights()
    assert core == pytest.approx({"trend": 0.2 / 0.85, "vol": 0.35 / 0.85, "ram": 0.3 / 0.85})
    assert scoring_v2weights.get_pullback_bonus_weight() == pytest.approx(0.12)
    assert scoring_v2weights.get_cta_blend_config()["blend_weight"] == pytest.approx(0.15)


def test_weights_fixture_is_load_bearing(monkeypatch, tmp_path):
    """灵敏度自检：把权重档换掉，全列哈希必须变 → 证明冻结的权重真参与打分。"""
    fake = tmp_path / "w_alt.json"
    fake.write_text(json.dumps({
        "weights": {"trend": 0.5, "pullback": 0.1, "vol": 0.25, "ram": 0.25},
        "cta": {"enabled": True, "blend_weight": 0.15, "sharpe_min": 0.7, "require_backtest": False},
    }), encoding="utf-8")
    assert _set_weights_json(fake) >= 1
    assert _hash_columns(_run(), _KEY_COLS) != _GOLDEN_HASH_FULL


def test_cta_fixture_is_load_bearing_and_only_touches_v2(monkeypatch, tmp_path):
    """CTA 表被换 ⇒ v2 侧哈希变、v3 侧不变。

    锁住两条事实：① 冻结的 CTA 表真的被读（否则隔离是假的）；
    ② CTA 融合只作用于 score_v2 一线，v3 主分不受影响。
    """
    fake = tmp_path / "cta_zero.csv"
    d = pd.read_csv(CTA_FIXTURE)
    d["sharpe_ratio"] = 0.0
    d.to_csv(fake, index=False)
    monkeypatch.setattr(sync_cta_strategies, "CTA_OUTPUT", fake)
    out = _run()
    assert _hash_columns(out, _KEY_COLS) != _GOLDEN_HASH_FULL
    assert _hash_columns(out, _V3_COLS) == _GOLDEN_HASH_V3


def test_score_v3_fully_scored():
    out = _run()
    assert out["score_v3"].notna().sum() == len(out)
    assert out["score_v2"].notna().sum() == len(out)


def test_score_v3_in_0_1_range():
    out = _run()
    assert (out["score_v3"].dropna() >= 0).all()
    assert (out["score_v3"].dropna() <= 1).all()
