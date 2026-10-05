# -*- coding: utf-8 -*-
"""回归：财务池「报告期陈旧度」判据（铁律 88：判「有没有」≠ 判「新不新」）。

2026-09-15 修的病：
  `trend_fund_pipeline._needs_fetch` 原先只判「记录存在」（报告期非空 + 分数非空），
  ⇒ 任何票只要进过一次 CSV 就**永久免刷**。实测 182/193 只报告期长期卡在 Q1
  （4/21 披露），而中报 8/26 早已披露。表现得极隐蔽：
  CSV 每天重写、mtime 每天是新的、行数完整、分数非 NaN、逐票验收器 0 issues ——
  **只有「报告期」这一个字段是旧的**。

这些测试同时钉住两件事：
  ① 应披露期的推算（法定披露截止 4/30 · 8/31 · 10/31）；
  ② 四态判据（missing / stale / cooldown / fresh），特别是「陈旧但刚试过 ⇒ 冷却」
     这条防止修复本身变成「每天重打 193 只 API」。
"""

import pandas as pd
import pytest

from fetch_pool_fundamentals import (
    REFRESH_RETRY_DAYS,
    _norm_period,
    expected_report_period,
    is_report_period_stale,
    parse_date_loose,
    refresh_decision,
)


@pytest.mark.parametrize(
    "as_of, exp",
    [
        ("2026-09-15", "20260630"),  # 中报截止 8/31 已过
        ("2026-08-31", "20260630"),  # 截止当日
        ("2026-08-30", "20260331"),  # 截止前一日
        ("2026-04-30", "20260331"),  # 一季报截止当日
        ("2026-04-29", "20250930"),  # 一季报截止前 ⇒ 上年三季报
        ("2026-10-31", "20260930"),
        ("2026-10-30", "20260630"),
        ("2027-01-15", "20260930"),  # 次年初，年报尚未强制披露
    ],
)
def test_expected_report_period(as_of, exp):
    assert expected_report_period(as_of) == exp


def test_stale_flags_old_period_only():
    assert is_report_period_stale("20260331", "2026-09-15") is True
    assert is_report_period_stale("20260630", "2026-09-15") is False
    assert is_report_period_stale("20260930", "2026-09-15") is False  # 提前披露不误判
    assert is_report_period_stale(None, "2026-09-15") is True


def test_refresh_decision_four_states():
    as_of = "2026-09-15"
    # 记录期本身缺失/不可解析 ⇒ missing（哪怕刚抓过）
    assert refresh_decision(None, "2026-09-15", as_of) == "missing"
    assert refresh_decision("2026Q2", "2026-09-15", as_of) == "missing"
    # 陈旧 + 从没抓过 ⇒ stale
    assert refresh_decision("20260331", None, as_of) == "stale"
    # 陈旧 + 刚抓过 ⇒ cooldown（防止修复变成每天重打全池 API）
    assert refresh_decision("20260331", "2026-09-15", as_of) == "cooldown"
    assert refresh_decision("20260331", "2026-09-12", as_of) == "cooldown"
    # 陈旧 + 超过重试间隔 ⇒ stale
    assert refresh_decision("20260331", "2026-09-08", as_of) == "stale"
    # 已最新 ⇒ fresh（无论 fetch_date 多旧甚至缺失）
    assert refresh_decision("20260630", None, as_of) == "fresh"
    assert refresh_decision("20260630", "2020-01-01", as_of) == "fresh"


def test_cooldown_boundary_is_exact():
    as_of = "2026-09-15"
    at_limit = (pd.Timestamp(as_of) - pd.Timedelta(days=REFRESH_RETRY_DAYS)).strftime("%Y-%m-%d")
    before = (pd.Timestamp(as_of) - pd.Timedelta(days=REFRESH_RETRY_DAYS - 1)).strftime("%Y-%m-%d")
    assert refresh_decision("20260331", at_limit, as_of) == "stale"  # 恰好到期 ⇒ 重抓
    assert refresh_decision("20260331", before, as_of) == "cooldown"


def test_norm_period_and_loose_date():
    assert _norm_period(20260630.0) == "20260630"
    assert _norm_period("20260630") == "20260630"
    assert _norm_period(float("nan")) is None
    assert _norm_period(None) is None
    assert _norm_period("2026Q2") is None
    assert parse_date_loose("20260915") == pd.Timestamp("2026-09-15")
    assert parse_date_loose("2026-09-15") == pd.Timestamp("2026-09-15")
    assert parse_date_loose(None) is None


def test_bug_regression_old_judgement_never_refreshed():
    """钉住 bug 本身：旧口径对「有记录但陈旧」的票恒判「不抓」。

    182/193 只卡在 Q1 就是这个机制 —— 断言新判据必须把它们判为待抓，
    否则本条修复等于没做（这正是回归防线）。
    """
    for period in ("20260331", "20251231", "20250930"):
        assert refresh_decision(period, None, "2026-09-15") == "stale"


def test_expected_report_period_falls_back_loudly_on_bad_as_of(capsys):
    """as_of 不可解析 ⇒ 回退系统日期**并出声**（兜底不得"看起来正常"）。"""
    got = expected_report_period(pd.NaT)
    assert got is not None
    assert "[SILENT-FAIL]" in capsys.readouterr().out


def test_ensure_pool_fundamentals_refresh_routing(monkeypatch, tmp_path):
    """端到端：三只票分别落在「已最新 / 陈旧但冷却 / 陈旧待抓」⇒ 只抓第三只。

    同时验证「抓取后回写尝试日」与「不写生产文件」（CSV/输出目录都指向 tmp）。
    """
    import fetch_pool_fundamentals as F
    import trend_fund_pipeline as T

    csv = tmp_path / "pool_fundamentals_latest.csv"
    csv.write_text(
        "ts_code,name,latest_report_period,fundamental_score,fundamentals_fetch_date\n"
        "688362.SH,甬矽电子,20260630,50.0,2026-09-15\n"
        "600176.SH,中国巨石,20260331,60.0,2026-09-15\n"
        "300408.SZ,三环集团,20260331,75.0,\n",
        encoding="utf-8-sig",
    )
    monkeypatch.setattr(F, "CSV_PATH", csv)
    monkeypatch.setattr(T, "OUTPUT", tmp_path)
    monkeypatch.setattr(
        T, "_as_of_date", lambda: (pd.Timestamp("2026-09-15"), "test")
    )
    monkeypatch.setattr(F, "init_pro", lambda: object())

    fetched: list[str] = []

    def fake_fetch(pro, code):
        fetched.append(code)
        return {"ts_code": code, "name": "x", "latest_report_period": "20260630"}

    monkeypatch.setattr(F, "fetch_one_stock", fake_fetch)
    df = T.ensure_pool_fundamentals()

    # required 是整个候选池：CSV 里没有的票一律按 missing 抓（这正是「建档即冻结」的反面）。
    # 关键断言：已最新者不抓、陈旧但今天试过者不抓（冷却）、陈旧且无尝试日者必抓。
    assert "300408.SZ" in fetched
    assert "688362.SH" not in fetched  # 报告期已最新
    assert "600176.SH" not in fetched  # 陈旧但 fetch_date = 今天 ⇒ 冷却
    out = df.set_index("ts_code")
    assert str(out.loc["300408.SZ", "fundamentals_fetch_date"])  # 回写尝试日
    assert str(out.loc["600176.SH", "fundamentals_fetch_date"]) == "2026-09-15"  # 旧值保留
    # 生产 CSV 未被本测试改写（写入的是 tmp 副本）
    assert csv.read_text(encoding="utf-8-sig").count("300408.SZ") == 1


def test_sanity_C11_pass_when_all_fresh(monkeypatch, tmp_path):
    """C11：全池报告期都不落后 ⇒ PASS。"""
    import daily_sanity_check as S

    fund = tmp_path / "pool_fundamentals_latest.csv"
    fund.write_text(
        "ts_code,latest_report_period\n688362.SH,20260630\n600176.SH,20260630\n",
        encoding="utf-8-sig",
    )
    sig = tmp_path / "signal_demo_all.csv"
    sig.write_text("ts_code,trade_date\n688362.SH,2026-09-14\n", encoding="utf-8-sig")
    monkeypatch.setattr(S, "FUND_CSV", fund)
    monkeypatch.setattr(S, "SIGNAL_DEMO", sig)

    ck = S.Check()
    S.check_fundamentals_report_period(ck)
    item = ck.items[-1]
    assert item["id"] == "C11"
    assert item["status"] == "PASS"


def test_sanity_C11_warns_when_stale_or_missing(monkeypatch, tmp_path):
    """C11：滞后 ⇒ WARN（不阻塞）；文件缺失 ⇒ WARN 且明说「结论为空 ≠ 没问题」。"""
    import daily_sanity_check as S

    fund = tmp_path / "pool_fundamentals_latest.csv"
    fund.write_text(
        "ts_code,latest_report_period\n688362.SH,20260331\n600176.SH,20260630\n",
        encoding="utf-8-sig",
    )
    monkeypatch.setattr(S, "FUND_CSV", fund)
    monkeypatch.setattr(S, "SIGNAL_DEMO", tmp_path / "nope.csv")

    ck = S.Check()
    S.check_fundamentals_report_period(ck)
    item = ck.items[-1]
    assert item["status"] == "WARN"
    assert "1/2" in item["detail"]

    ck2 = S.Check()
    monkeypatch.setattr(S, "FUND_CSV", tmp_path / "missing.csv")
    S.check_fundamentals_report_period(ck2)
    it2 = ck2.items[-1]
    assert it2["status"] == "WARN"
    assert "不等于没问题" in it2["evidence"]


def test_trend_fund_pipeline_smoke():
    """生产入口的两个展示函数可跑通（旧口径下它们不存在，也就没人会看到报告期）。"""
    from trend_fund_pipeline import _as_of_date, _print_report_period_summary

    as_of, src = _as_of_date()
    assert src in ("signal", "system")
    assert as_of == pd.Timestamp(as_of).normalize()

    df = pd.DataFrame(
        {"latest_report_period": ["20260331", "20260630", 20260630.0, None, "bad"]}
    )
    _print_report_period_summary(df, pd.Timestamp("2026-09-15"))  # 不得抛异常
