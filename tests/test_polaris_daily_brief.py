from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import polaris_daily_brief as brief


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(obj, str):
        path.write_text(obj, encoding="utf-8")
    else:
        path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _fixture(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "root"
    research = tmp_path / "research"
    _write(
        root / "data" / "dual_account_holdings.json",
        {
            "asof": "20261030",
            "aggressive": {
                "holdings": [
                    {"ts_code": "AAA.SZ", "name": "甲", "market_value": 100},
                    {"ts_code": "BBB.SZ", "name": "乙", "market_value": 50},
                ]
            },
            "stable": {
                "holdings": [
                    {"ts_code": "CCC.SZ", "name": "丙", "market_value": 100},
                    {"ts_code": "DDD.SZ", "name": "丁", "market_value": 100},
                ]
            },
        },
    )
    _write(
        root / "data" / "holdings_sync_state.json",
        {"last_run": {"status": "IN_SYNC"}},
    )
    _write(
        root / "data" / "pm_posture.json",
        {
            "current_gross": 1.0,
            "current_cash_pct": 0.0,
            "target_gross": 1.0,
            "current_sector_exposure": {"SEMI": 0.4, "DEFENSE": 0.6},
            "price_source": "fixture.csv",
            "price_fresh": True,
            "price_n_stale": 0,
        },
    )
    _write(
        root / "output" / "sanity_check" / "sanity_20261030.json",
        {
            "n_fail": 0,
            "n_warn": 1,
            "items": [
                {"id": "C1", "title": "价格", "status": "WARN", "detail": "fixture warning"},
                {"id": "C17", "title": "三边", "status": "PASS", "detail": "dual=3 / pmt=3 / tickflow=3"},
            ],
        },
    )
    _write(
        root / "output" / "latest" / "latest_score_manifest.json",
        {"status": "SUCCESS", "as_of_date": "20261030", "published_at": "2026-10-30T23:00:00"},
    )
    _write(root / "output" / "guardian" / "guardian_20261030.json", {"traffic": "RED"})
    _write(root / "output" / "market_crisis_alert.json", {"level": "DEFCON1", "exposure_cap": 0.3, "up_ratio": 0.1})
    _write(root / "output" / "l1_market_timing.json", {"state": "CRASH"})
    _write(root / "output" / "signal_demo_top10.csv", "trade_date,ts_code\n")
    _write(root / "output" / "recap" / "daily_recap_latest.md", "软风控禁止新开（defcon1 TopN=0）\n")
    _write(
        root / "output" / "monday_e_plan.json",
        {"asof": "20261030", "override_is_stale": True},
    )

    rr = research / "output" / "orca_research"
    _write(
        rr / "STATUS.json",
        {
            "generated_at": "2026-10-30T20:00:00",
            "layers": {
                "2_task_execution": {"chains_ran": 1},
                "3_research_conclusion": {"status": "0 ANSWERED / 1 OPEN", "verified_conclusions": []},
                "4_blockers": {"blockers": []},
            },
        },
    )
    _write(rr / "TASK-coverage-funnel.json", {"summary": {"executable": {"min": 20}}, "generated_at": "2026-10-30T20:00:00"})
    _write(
        rr / "CHAIN-coverage-funnel-x.json",
        {"summary": {"executable": {"min": 0}}, "generated_at": "2026-10-30T20:01:00"},
    )
    _write(
        rr / "CHAIN-portfolio-spread_x.json",
        {"generated_at": "2026-10-30T20:00:00", "status": "EXPLORATORY", "line": "ΔR=-0.0023 (t=-0.805)"},
    )
    _write(
        research / "output" / "pmt_digest_latest.json",
        {"generated_at": "2026-10-18T15:38:32"},
    )
    return root, research


def test_source_uses_content_time_not_only_mtime(tmp_path: Path) -> None:
    path = tmp_path / "x.json"
    path.write_text(json.dumps({"generated_at": "2026-10-01T00:00:00"}), encoding="utf-8")
    spec = brief.SourceSpec("x", "x", path, "test", max_age_hours=48, daily=False)
    rec = brief.inspect_source(spec, asof="20261030", now=datetime.fromisoformat("2026-10-30T12:00:00+08:00"))
    assert rec["status"] == "STALE"
    assert "内容时间年龄" in rec["reason"]


def test_daily_brief_separates_global_and_account_concentration(tmp_path: Path) -> None:
    root, research = _fixture(tmp_path)
    out = brief.build_brief(
        asof="20261030",
        now=datetime.fromisoformat("2026-10-30T23:30:00+08:00"),
        root=root,
        research_root=research,
    )
    assert out["holdings"]["sync_status"] == "IN_SYNC"
    assert out["holdings"]["max_name"]["code"] == "AAA.SZ"
    assert round(out["holdings"]["max_name"]["portfolio_weight"] * 100, 1) == 28.6
    assert round(out["holdings"]["max_account_name"]["weight"] * 100, 1) == 66.7
    assert out["candidates"]["state"] == "ACTIVE_RISK_CLOSED"
    assert out["conflicts"][0]["values"][0]["value"] == 20
    assert out["conflicts"][0]["values"][1]["value"] == 0
    assert out["research"]["stale_digest"]["status"] == "STALE"
    assert any("2026-10-18T15:38:32" in step for step in out["next_steps"])
    assert not any("把 2026-10-18 的结论" in step for step in out["next_steps"])


def test_c4_step_labels_market_value_and_capital_denominators(tmp_path: Path) -> None:
    root, research = _fixture(tmp_path)
    _write(
        root / "output" / "sanity_check" / "sanity_20261030.json",
        {
            "n_fail": 0,
            "n_warn": 1,
            "items": [
                {
                    "id": "C4",
                    "title": "单票权重",
                    "status": "WARN",
                    "detail": "1 只 > 25% 上限",
                    "evidence": "丙 40.0%（stable）",
                }
            ],
        },
    )
    out = brief.build_brief(
        asof="20261030",
        now=datetime.fromisoformat("2026-10-30T23:30:00+08:00"),
        root=root,
        research_root=research,
    )
    c4_step = next(step for step in out["next_steps"] if "复核单票集中度" in step)
    assert "甲 在进取账户内市值占比 66.7%" in c4_step
    assert "按账户资本分母：丙 40.0%" in c4_step


def test_fresh_pmt_digest_is_marked_usable(tmp_path: Path) -> None:
    root, research = _fixture(tmp_path)
    _write(
        research / "output" / "pmt_digest_latest.json",
        {"generated_at": "2026-10-30T22:00:00", "anomalies": []},
    )
    out = brief.build_brief(
        asof="20261030",
        now=datetime.fromisoformat("2026-10-30T23:30:00+08:00"),
        root=root,
        research_root=research,
    )
    digest = out["research"]["stale_digest"]
    assert digest["status"] == "FRESH"
    assert digest["usable_as_today"] is True
    assert not any("摘要陈旧" in step or "陈旧摘要" in step for step in out["next_steps"])


def test_blocking_abc_sleeves_are_surfaced(tmp_path: Path) -> None:
    root, research = _fixture(tmp_path)
    _write(
        root / "output" / "monday_e_plan.json",
        {
            "asof": "20261030",
            "override_is_stale": False,
            "abc": {
                "sleeves_health": {
                    "status": "STALE",
                    "blocking": True,
                    "reason": "sleeve assignment is 53 days old (limit 30)",
                }
            },
        },
    )
    out = brief.build_brief(
        asof="20261030",
        now=datetime.fromisoformat("2026-10-30T23:30:00+08:00"),
        root=root,
        research_root=research,
    )
    assert any("A/B/C 袖仓已自动 fail-closed" in step for step in out["next_steps"])


def test_gross_uses_dual_capital_and_surfaces_posture_gap(tmp_path: Path) -> None:
    root, research = _fixture(tmp_path)
    dual = json.loads((root / "data" / "dual_account_holdings.json").read_text(encoding="utf-8"))
    dual["aggressive"]["capital"] = 100
    dual["stable"]["capital"] = 250
    _write(root / "data" / "dual_account_holdings.json", dual)
    posture = json.loads((root / "data" / "pm_posture.json").read_text(encoding="utf-8"))
    posture["current_gross"] = 0.5
    posture["current_cash_pct"] = 0.5
    _write(root / "data" / "pm_posture.json", posture)

    out = brief.build_brief(
        asof="20261030",
        now=datetime.fromisoformat("2026-10-30T23:30:00+08:00"),
        root=root,
        research_root=research,
    )
    h = out["holdings"]
    assert h["gross_source"] == "dual_account_holdings"
    assert h["gross_pct"] == 100.0
    assert h["cash_pct"] == 0.0
    assert h["gross_gap_pp"] == 50.0
    assert any("gross 口径分叉" in s for s in out["next_steps"])


def test_empty_candidate_without_risk_marker_is_failure(tmp_path: Path) -> None:
    root, research = _fixture(tmp_path)
    (root / "output" / "recap" / "daily_recap_latest.md").write_text("normal recap\n", encoding="utf-8")
    out = brief.build_brief(
        asof="20261030",
        now=datetime.fromisoformat("2026-10-30T23:30:00+08:00"),
        root=root,
        research_root=research,
    )
    assert out["candidates"]["state"] == "UNEXPECTED_EMPTY"


def test_html_is_self_contained_and_has_required_sections(tmp_path: Path) -> None:
    root, research = _fixture(tmp_path)
    out = brief.build_brief(
        asof="20261030",
        now=datetime.fromisoformat("2026-10-30T23:30:00+08:00"),
        root=root,
        research_root=research,
    )
    page = brief.render_html(out)
    assert "<!doctype html>" in page
    assert "今日系统做了什么" in page
    assert "研究出了什么" in page
    assert "卡在哪" in page
    assert "发现环 8f/8fv/8g" in page
    assert "https://" not in page
    assert "http://" not in page
    assert "强制交易" in page


def test_v4_paper_progress_counts_only_nonnull_picks(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _write(
        root / "output" / "paper_ab_picks.csv",
        "reco_date,arm,score_v4\n"
        "2026-10-29,experiment_v4_dynamic,0.8\n"
        "2026-10-29,experiment_v4_dynamic,0.7\n"
        "2026-10-30,experiment_v4_dynamic,nan\n"
        "2026-10-30,baseline,0.9\n",
    )
    progress = brief._v4_paper_progress(root=root, required=20)
    assert progress["days"] == 1
    assert progress["remaining"] == 19
    assert progress["status"] == "collecting"
    assert progress["owner_approval_required"] is False


def test_score_versions_use_canonical_statuses(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _write(
        root / "output" / "paper_ab_picks.csv",
        "reco_date,arm,score_v4,score_v3_8_contrarian\n"
        "2026-11-06,experiment_v4_dynamic,0.8,0.7\n"
        "2026-11-06,experiment_v3_8_contrarian,,0.6\n",
    )
    sources = {
        "v4_weights": {
            "data": {
                "deployment_since": "2026-11-01",
                "reference_metrics_2023_2026": {"all_years_positive": False},
                "portfolio": {"top_n": 20, "rebalance_days": 10},
            }
        }
    }
    versions = brief._score_version_metrics(sources, root=root)
    assert versions["production"]["status"] == "PRODUCTION_PRIMARY"
    assert versions["production"]["primary_column"] == "score_v4"
    assert versions["production"]["value_source"] == "score_v4"
    assert versions["paper"]["status"] == "VALIDATION_WINDOW"
    assert versions["legacy"]["status"] == "LEGACY_FALLBACK"
    assert versions["legacy"]["score_column"] == "score_v3"
    assert versions["v38"]["status"] == "PAPER_ONLY"
    assert versions["v38"]["paper_progress"]["rows"] == 1


def test_discovery_loop_missing_is_honest(tmp_path: Path) -> None:
    root, research = _fixture(tmp_path)
    out = brief.build_brief(
        asof="20261030",
        now=datetime.fromisoformat("2026-10-30T23:30:00+08:00"),
        root=root,
        research_root=research,
    )
    loop = out["discovery_loop"]
    assert loop["status"] == "MISSING"
    assert loop["missing"]
    assert loop["approved_all_false"] is None
    assert "发现环 8f/8fv/8g" in brief.render_markdown(out)


def test_discovery_loop_reads_chain_artifacts(tmp_path: Path) -> None:
    root, research = _fixture(tmp_path)
    _write(
        root / "output" / "daily_discovery" / "DISC-20261030.json",
        {
            "run_date": "20261030",
            "status": "OK",
            "ok_count": 33,
            "fail_count": 12,
            "registered_count": 16,
            "tests_consumed_this_run": 45,
            "tests_consumed_total": 94,
            "max_tests": 450,
            "finished_at": "2026-10-30T23:10:00+08:00",
        },
    )
    _write(
        root / "output" / "daily_discovery" / "VERIFY-20261030.md",
        "# 发现验证/WF 2026-10-30T23:20:00+08:00\n\n"
        "- candidates_in: 3\n"
        "- PROMOTE_PAPER_OBS: **1**\n\n"
        "| factor | decision | holdout IC |\n|---|---|---:|\n"
        "| DISC-A | PROMOTE_PAPER_OBS | 0.03 |\n"
        "| DISC-B | HOLD_SMALL_POOL | 0.04 |\n"
        "| DISC-C | REJECT_NOISE | 0.01 |\n",
    )
    _write(
        root / "output" / "disc_paper_shadow_last.json",
        {
            "at": "2026-10-30T23:30:00+08:00",
            "update": {
                "items": [
                    {"factor_id": "DISC-A", "days": 3, "approved": False},
                    {"factor_id": "DISC-B", "days": 1, "approved": False},
                ]
            },
            "refresh": {"daily_rows": 2},
            "production_score_untouched": True,
        },
    )
    _write(
        root / "research" / "discovery" / "budget.json",
        {
            "account": "H-DISC-COND-THEME-V1",
            "grid_id": "DISC-COND-THEME-V1",
            "status": "OPEN_RESEARCH",
            "tests_consumed": 100,
            "max_tests": 450,
            "nights_run": 2,
        },
    )
    out = brief.build_brief(
        asof="20261030",
        now=datetime.fromisoformat("2026-10-30T23:30:00+08:00"),
        root=root,
        research_root=research,
    )
    loop = out["discovery_loop"]
    assert loop["status"] == "READY"
    assert loop["disc"]["ok"] == 33
    assert loop["disc"]["registered"] == 16
    assert loop["verify"]["n_promote"] == 1
    assert loop["verify"]["n_hold_small_pool"] == 1
    assert loop["verify"]["n_reject"] == 1
    assert loop["shadow"]["arm_count"] == 2
    assert loop["shadow"]["max_days"] == 3
    assert loop["budget"]["remaining"] == 350
    assert loop["budget"]["pct_used"] == 22.2
    assert loop["approved_all_false"] is True
    assert "owner_approval.approved 仍为 false" in brief.render_markdown(out)


def test_discovery_loop_parses_disc_md_when_json_missing(tmp_path: Path) -> None:
    root, research = _fixture(tmp_path)
    _write(
        root / "output" / "daily_discovery" / "DISC-20261030.md",
        "# 日更发现 20261030\n\n"
        "- budget: consumed +45 (total 49/450)\n"
        "- cells: ok=33 fail/skip=12 registered=16\n"
        "- status: **OK**\n",
    )
    _write(
        root / "output" / "disc_paper_shadow_last.json",
        {"update": {"items": [{"factor_id": "DISC-A", "days": 1, "approved": False}]}},
    )
    _write(
        root / "research" / "discovery" / "budget.json",
        {"tests_consumed": 49, "max_tests": 450},
    )
    out = brief.build_brief(
        asof="20261030",
        now=datetime.fromisoformat("2026-10-30T23:30:00+08:00"),
        root=root,
        research_root=research,
    )
    disc = out["discovery_loop"]["disc"]
    assert disc["ok"] == 33
    assert disc["fail"] == 12
    assert disc["registered"] == 16
    assert disc["tests_consumed"] == 45
