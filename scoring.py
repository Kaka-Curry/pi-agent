# -*- coding: utf-8 -*-
"""横截面因子评分：统一入口（薄 shim）。实现分散在 scoring_* 模块。"""
from __future__ import annotations

from scoring_common import *  # noqa: F401,F403
from scoring_common import (  # noqa: F401
    _SCORE_WEIGHTS_JSON,
    _PULLBACK_BANDS,
    _apply_weights_override,
    _coerce_bool_column,
    _experiment_short_momentum_rank,
    _finalize_score_dtypes,
    _warn_weight_fallback,
    _rolling_self_pct_rank,
    resolve_rank_eligible_col
)
from scoring_v2weights import *  # noqa: F401,F403
from scoring_v3 import *  # noqa: F401,F403
from scoring_v2build import *  # noqa: F401,F403
from scoring_v1 import *  # noqa: F401,F403
from scoring_panel import *  # noqa: F401,F403
from scoring_cpo import *  # noqa: F401,F403
from scoring_validate import *  # noqa: F401,F403

# ════════════════════════════════════════════════════════════
# score_v3 live 叠加已搬至 scoring_live.py（2026-09-13 结构拆分，数学未改）
# 此处 re-import 以保持 `from scoring import ...` 兼容
# ════════════════════════════════════════════════════════════
from scoring_live import (  # noqa: E402,F401
    _ema_macd,
    _macd_hist,
    _macd_trend_point,
    compute_macd_trend_scores,
    attach_macd_trend_blend,
    apply_live_primary_overlays,
)
