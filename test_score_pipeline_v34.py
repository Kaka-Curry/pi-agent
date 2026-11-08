# -*- coding: utf-8 -*-
"""v3.4 合同：版本戳 + 数学权重冻结。"""
from scoring_config import (
    SCORE_PIPELINE_VERSION,
    V3_BOARD_SPECIFIC_WEIGHTS_ENABLED,
    V3_CTA_BLEND_ENABLED,
    V3_EXECUTION_CONTRACT,
    V3_HOLD_HORIZON,
    V3_MONDAY_PLAN,
    V3_W_FACTOR,
    V3_W_LAUNCH,
    V3_W_REVERSAL,
    V3_W_VOLUME_RHYTHM,
)


def test_pipeline_version_is_v34():
    assert SCORE_PIPELINE_VERSION == "v4.0"


def test_math_weights_unchanged_from_v33():
    assert V3_W_LAUNCH == 0.45
    assert V3_W_REVERSAL == 0.15
    assert V3_W_VOLUME_RHYTHM == 0.40
    assert V3_W_FACTOR == 0.00


def test_hold_and_execution_contract():
    assert V3_HOLD_HORIZON == "T+4"
    assert V3_EXECUTION_CONTRACT == "friday_close_to_monday_1430"
    assert V3_MONDAY_PLAN == "output/monday_e_plan.json"


def test_unpromoted_flags_stay_off():
    assert V3_BOARD_SPECIFIC_WEIGHTS_ENABLED is False
    assert V3_CTA_BLEND_ENABLED is False


if __name__ == "__main__":
    test_pipeline_version_is_v34()
    test_math_weights_unchanged_from_v33()
    test_hold_and_execution_contract()
    test_unpromoted_flags_stay_off()
    print("test_score_pipeline_v34: 4 ok")
