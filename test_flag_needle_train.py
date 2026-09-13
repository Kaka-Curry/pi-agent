# -*- coding: utf-8 -*-
"""旗×针×条件联合训练：样本内定榜。不写 score_v3。"""
from __future__ import annotations

import pandas as pd

from flag_needle_lens import ALL_NEEDLES
from flag_needle_train import (
    combo_cond_overlap,
    conds_conflict,
    expanding_folds,
    flag_meaning_ok,
    is_feasible,
    joint_mask,
    match_recipe,
    pick_feasible,
    recipe_id,
    search_flag_feasible,
    search_flag_joint,
    two_holdouts,
)


def test_combo_cond_overlap_skips_same_needle():
    assert combo_cond_overlap("buy", ("ADX",), "adx_up") is True
    assert combo_cond_overlap("ex", ("MACD_Trend",), "hist_buy_macd_not_buy") is True
    assert combo_cond_overlap("buy", ("Momentum",), "near_ma20") is False
    assert combo_cond_overlap("buy", ("Momentum",), "adx_chop") is False
    assert combo_cond_overlap("ex", ("MACD",), "hist_buy_macd_not_buy") is False
    assert combo_cond_overlap("buy", ("MACD",), "hist_buy_macd_not_buy") is True


def test_recipe_id_stable():
    assert recipe_id("buy", ("Momentum",), "near_ma20") == "buy:Momentum|near_ma20"


def test_joint_mask_is_and():
    df = pd.DataFrame(
        {
            "Momentum": ["buy", "buy", "sell"],
            "bias_ma20": [-0.02, 0.12, -0.01],
        }
    )
    m = joint_mask(df, "buy", ("Momentum",), "near_ma20")
    assert m.tolist() == [True, False, False]


def test_search_flag_joint_ranks_by_is():
    rows = []
    for i, d in enumerate(pd.bdate_range("2026-01-02", periods=80)):
        early = i < 40
        rec = {col: "sell" for col in ALL_NEEDLES}
        rec.update(
            {
                "trade_date": d.strftime("%Y-%m-%d"),
                "v3_washout_setup": True,
                "fwd_5d": 0.09 if early else -0.03,
                "Momentum": "buy",
                "ADX": "sell",
                "bias_ma20": -0.02 if early else 0.12,
                "ret_20d": 0.00,
            }
        )
        rows.append(rec)
    df = pd.DataFrame(rows)
    days = [r["trade_date"] for r in rows]
    is_d, oos_d = set(days[:56]), set(days[56:])
    found = search_flag_joint(df, "v3_washout_setup", is_dates=is_d, oos_dates=oos_d)
    assert found
    assert found[0]["gap_is"] is not None
    gaps = [r["gap_is"] for r in found]
    assert gaps == sorted(gaps, reverse=True)
    top = found[0]
    assert top["needles"] == ["Momentum"]
    assert top["cond_id"] == "near_ma20"
    assert top["kind"] in ("buy", "ex")
    assert all(r.get("stands") is False for r in found)


def test_stands_needs_positive_oos_and_enough_n():
    rows = []
    for i, d in enumerate(pd.bdate_range("2026-01-02", periods=140)):
        near = i % 2 == 0
        rec = {col: "sell" for col in ALL_NEEDLES}
        rec.update(
            {
                "trade_date": d.strftime("%Y-%m-%d"),
                "v3_washout_setup": True,
                "fwd_5d": 0.09 if near else 0.00,
                "Momentum": "buy",
                "ADX": "sell",
                "bias_ma20": -0.02 if near else 0.12,
                "ret_20d": 0.00,
            }
        )
        rows.append(rec)
    df = pd.DataFrame(rows)
    days = [r["trade_date"] for r in rows]
    is_d, oos_d = set(days[:98]), set(days[98:])
    found = search_flag_joint(df, "v3_washout_setup", is_dates=is_d, oos_dates=oos_d)
    stood = [r for r in found if r.get("stands")]
    assert stood
    top = stood[0]
    assert top["needles"] == ["Momentum"]
    assert top["cond_id"] in ("near_ma20", "below_ma20")
    assert (top.get("mean_oos") or 0) > 0
    assert (top.get("n_oos") or 0) >= 20
    assert (top.get("gap_is") or 0) > 0


def test_match_recipe_on_live_row():
    rec = {
        "kind": "buy",
        "needles": ["Momentum"],
        "cond_id": "near_ma20",
    }
    hit = pd.DataFrame(
        {"Momentum": ["buy"], "bias_ma20": [-0.02], "v3_washout_setup": [True]}
    )
    miss = pd.DataFrame(
        {"Momentum": ["buy"], "bias_ma20": [0.12], "v3_washout_setup": [True]}
    )
    assert match_recipe(hit, rec) is True
    assert match_recipe(miss, rec) is False


def test_flag_meaning_rejects_prewave_adx_up_and_below_ma20():
    assert flag_meaning_ok("v3_prewave_setup", ["adx_dn"]) is True
    assert flag_meaning_ok("v3_prewave_setup", ["adx_up"]) is False
    assert flag_meaning_ok("v3_prewave_hard", ["below_ma20"]) is False
    assert flag_meaning_ok("v3_washout_setup", ["below_ma20", "ret20_down"]) is True


def test_conds_conflict_opposites():
    assert conds_conflict(("adx_up", "adx_dn")) is True
    assert conds_conflict(("below_ma20", "above_ma20")) is True
    assert conds_conflict(("adx_dn", "ret20_down")) is False


def test_expanding_folds_are_time_ordered():
    days = pd.bdate_range("2026-01-02", periods=40).strftime("%Y-%m-%d").tolist()
    folds = expanding_folds(days)
    assert len(folds) == 3
    for is_d, oos_d in folds:
        assert is_d
        assert oos_d
        assert max(is_d) < min(oos_d)


def test_two_holdouts_are_ordered():
    days = pd.bdate_range("2026-01-02", periods=40).strftime("%Y-%m-%d").tolist()
    is_d, oos1, oos2 = two_holdouts(days)
    assert is_d and oos1 and oos2
    assert max(is_d) < min(oos1)
    assert max(oos1) < min(oos2)
    assert not (is_d & (oos1 | oos2))


def test_pick_feasible_prefers_simpler_unless_oos_adds_one_pp():
    simple = {
        "feasible": True,
        "needles": ["OBV"],
        "cond_ids": ["ret20_down"],
        "mean_oos": 0.04,
        "n_oos": 80,
    }
    nested = {
        "feasible": True,
        "needles": ["OBV"],
        "cond_ids": ["ret20_down", "adx_dn"],
        "mean_oos": 0.045,
        "n_oos": 40,
    }
    extra = {
        "feasible": True,
        "needles": ["OBV"],
        "cond_ids": ["ret20_down", "hist_buy"],
        "mean_oos": 0.06,
        "n_oos": 30,
    }
    kept = pick_feasible([nested, extra, simple])
    ids = [(tuple(r["needles"]), tuple(r["cond_ids"])) for r in kept]
    assert (("OBV",), ("ret20_down",)) in ids
    assert (("OBV",), ("ret20_down", "adx_dn")) not in ids
    assert (("OBV",), ("ret20_down", "hist_buy")) in ids


def test_pick_feasible_keeps_buy_when_exclude_is_identical():
    shared = {
        "feasible": True,
        "needles": ["MACD"],
        "cond_ids": ["ret20_down"],
        "mean_oos": 0.0538,
        "n_oos": 335,
    }
    kept = pick_feasible([{**shared, "kind": "ex"}, {**shared, "kind": "buy"}])
    assert len(kept) == 1
    assert kept[0]["kind"] == "buy"


def test_search_flag_feasible_needs_both_holdouts():
    rows = []
    for i, d in enumerate(pd.bdate_range("2026-01-02", periods=200)):
        near = i % 2 == 0
        rec = {col: "sell" for col in ALL_NEEDLES}
        rec.update(
            {
                "trade_date": d.strftime("%Y-%m-%d"),
                "v3_washout_setup": True,
                "fwd_5d": 0.09 if near else 0.00,
                "Momentum": "buy",
                "ADX": "sell" if near else "buy",
                "bias_ma20": -0.02 if near else 0.12,
                "ret_20d": -0.20 if near else 0.05,
            }
        )
        rows.append(rec)
    df = pd.DataFrame(rows)
    days = [r["trade_date"] for r in rows]
    is_d, oos1, oos2 = two_holdouts(days)
    found = search_flag_feasible(
        df,
        "v3_washout_setup",
        is_dates=is_d,
        oos_dates=oos1 | oos2,
        folds=[(is_d, oos1), (is_d, oos2)],
    )
    ok = [r for r in found if r.get("feasible")]
    assert ok
    top = ok[0]
    assert top["kind"] in ("buy", "ex")
    assert (top.get("mean_oos") or 0) >= 0.01
    assert top.get("wf_ok") is True
    assert "adx_up" not in (top.get("cond_ids") or [])


def test_search_flag_feasible_rejects_failed_second_holdout():
    rows = []
    days = pd.bdate_range("2026-01-02", periods=200).strftime("%Y-%m-%d").tolist()
    is_d, oos1, oos2 = two_holdouts(days)
    for i, d in enumerate(days):
        near = i % 2 == 0
        rec = {col: "sell" for col in ALL_NEEDLES}
        late = d in oos2
        rec.update(
            {
                "trade_date": d,
                "v3_washout_setup": True,
                "fwd_5d": ((-0.04 if late else 0.09) if near else 0.00),
                "Momentum": "buy",
                "ADX": "sell" if near else "buy",
                "bias_ma20": -0.02 if near else 0.12,
                "ret_20d": -0.20 if near else 0.05,
            }
        )
        rows.append(rec)
    df = pd.DataFrame(rows)
    found = search_flag_feasible(
        df,
        "v3_washout_setup",
        is_dates=is_d,
        oos_dates=oos1 | oos2,
        folds=[(is_d, oos1), (is_d, oos2)],
    )
    assert not [r for r in found if r.get("feasible")]


def test_is_feasible_needs_one_pct_oos_and_meaning():
    base = {
        "flag": "v3_washout_setup",
        "stands": True,
        "mean_oos": 0.02,
        "n_oos": 40,
        "gap_oos": 0.01,
        "gap_is": 0.02,
        "cond_ids": ["ret20_down"],
        "wf_ok": True,
    }
    assert is_feasible(base) is True
    assert is_feasible({**base, "mean_oos": 0.004}) is False
    assert is_feasible({**base, "flag": "v3_prewave_setup", "cond_ids": ["adx_up"]}) is False
    assert is_feasible({**base, "wf_ok": False}) is False
    missing = dict(base)
    missing.pop("wf_ok")
    assert is_feasible(missing) is False
