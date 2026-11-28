# -*- coding: utf-8 -*-
"""
趋势×财务象限：每日确保 pool 财务 + trend_fund_matrix 完整，并做一致性校验。

在 signal_demo 之后、持仓计划 / 复盘引用象限之前调用 ensure_trend_fund_matrix()。
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
SIGNAL_CSV = OUTPUT / "signal_demo_all.csv"
FUND_CSV = OUTPUT / "pool_fundamentals_latest.csv"
MATRIX_CSV = OUTPUT / "trend_fund_matrix.csv"
ARCHIVE_FUND = OUTPUT / "_archive/root/pool_fundamentals_latest.csv"


def collect_required_ts_codes(*, include_signal: bool = True) -> list[str]:
    from universe import CANDIDATE_TS_CODES

    codes: set[str] = set(CANDIDATE_TS_CODES)
    try:
        from holdings_loader import load_holdings

        codes.update(str(h["ts_code"]) for h in load_holdings())
    except Exception as exc:
        # 2026-09-03 修正（第 6 波静默失效治理）：原 `except Exception: pass` 静默。
        # 持仓没被并入必需代码集 → **持仓可能不出现在 trend_fund / 评分输出里**，
        # 表现为"这票今天没数据"，而非"持仓同步失败"，排查方向被带偏。
        print(f"[trend_fund] ⚠️ 持仓并入必需代码集失败"
              f"（{type(exc).__name__}: {exc}）→ 本轮只覆盖候选池 "
              f"{len(codes)} 只，**持仓可能缺失**，请先修复 holdings_loader")
    if include_signal and SIGNAL_CSV.exists():
        sig = pd.read_csv(SIGNAL_CSV)
        if "ts_code" in sig.columns:
            codes.update(sig["ts_code"].astype(str))
    return sorted(codes)


def collect_must_have_codes() -> set[str]:
    """持仓 + 当日 signal 池：象限缺失时视为失败。"""
    must: set[str] = set()
    try:
        from holdings_loader import load_holdings

        must.update(str(h["ts_code"]) for h in load_holdings())
    except Exception:
        from holdings_config import HOLDINGS

        must.update(str(h["ts_code"]) for h in HOLDINGS)
    if SIGNAL_CSV.exists():
        sig = pd.read_csv(SIGNAL_CSV)
        if "ts_code" in sig.columns:
            must.update(sig["ts_code"].astype(str))
    return must


def _restore_fundamentals_from_archive() -> None:
    if FUND_CSV.exists() or not ARCHIVE_FUND.exists():
        return
    OUTPUT.mkdir(parents=True, exist_ok=True)
    FUND_CSV.write_bytes(ARCHIVE_FUND.read_bytes())
    print(f"已从归档恢复 {FUND_CSV.name}")


def _as_of_date() -> tuple[pd.Timestamp, str]:
    """数据日：优先 signal 表的 trade_date，读不到回退系统日期。

    陈旧度判据必须绑**数据日**而不是「跑的时刻」——主链会补跑历史日，
    拿系统日期去比披露节奏会误判（数据日是周五、跑的时刻是周日）。
    """
    if SIGNAL_CSV.exists():
        try:
            sig = pd.read_csv(SIGNAL_CSV, usecols=["trade_date"])
            return pd.Timestamp(sig["trade_date"].max()).normalize(), "signal"
        except Exception as exc:
            print(
                f"[trend_fund] ⚠️ 读 signal 数据日失败（{type(exc).__name__}: {exc}）"
                f"→ 回退系统日期，陈旧度判据可能偏一日"
            )
    return pd.Timestamp.now().normalize(), "system"


def ensure_pool_fundamentals(*, force_refresh: bool = False) -> pd.DataFrame:
    from fetch_pool_fundamentals import (
        CSV_PATH,
        REFRESH_RETRY_DAYS,
        calc_fundamental_score,
        fetch_one_stock,
        init_pro,
        refresh_decision,
    )

    _restore_fundamentals_from_archive()
    required = collect_required_ts_codes()
    OUTPUT.mkdir(parents=True, exist_ok=True)

    as_of, as_of_src = _as_of_date()
    as_of_str = as_of.strftime("%Y-%m-%d")

    rows_by_code: dict[str, dict] = {}
    if CSV_PATH.exists() and not force_refresh:
        old = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
        old.columns = [c.lstrip("\ufeff") for c in old.columns]
        for _, r in old.iterrows():
            rows_by_code[str(r["ts_code"])] = r.to_dict()

    # ★ 2026-09-15（铁律 88）：原判据只判「记录存在」，不判「记录新鲜」⇒ 建档即永久冻结
    #   （182/193 只报告期长期卡在 Q1，而中报早已披露）。
    #   现补陈旧度：记录报告期 < 按 as_of 应披露的最新期，且距上次尝试 ≥ 重试间隔 ⇒ 重抓。
    stats = {"missing": 0, "stale": 0, "cooldown": 0}

    def _needs_fetch(code: str) -> bool:
        if force_refresh or code not in rows_by_code:
            stats["missing"] += 1
            return True
        row = rows_by_code[code]
        if pd.isna(row.get("fundamental_score")):
            stats["missing"] += 1
            return True
        # 新鲜度判据的唯一实现（fetch_pool_fundamentals.refresh_decision）——
        # 不在此处复写一份，避免两处判据漂移。
        decision = refresh_decision(
            row.get("latest_report_period"), row.get("fundamentals_fetch_date"), as_of
        )
        if decision == "cooldown":
            # 已判定陈旧但刚试过（多为尚未披露）⇒ 冷却期内不重复打 API
            stats["cooldown"] += 1
            return False
        if decision != "fresh":
            stats[decision] += 1
            return True
        return False

    missing = [c for c in required if _needs_fetch(c)]
    if stats["stale"] or stats["cooldown"]:
        print(
            f"财务池陈旧度（数据日 {as_of_str}，来源 {as_of_src}）："
            f"待重抓 {stats['stale']} 只 · 冷却期内跳过 {stats['cooldown']} 只"
            f"（重试间隔 {REFRESH_RETRY_DAYS} 天）"
        )
    if missing:
        print(f"财务池缺失/待刷新 {len(missing)} 只（其中陈旧重抓 {stats['stale']} 只），"
              f"开始 Tushare 抓取 …")
        pro = init_pro()
        failed = 0
        for i, code in enumerate(missing, 1):
            try:
                rows_by_code[code] = fetch_one_stock(pro, code)
            except Exception as exc:
                failed += 1
                print(f"    warning: {code} 抓取失败: {exc}")
                if code not in rows_by_code:
                    from universe import STOCK_NAME_MAP

                    rows_by_code[code] = {
                        "ts_code": code,
                        "name": STOCK_NAME_MAP.get(code, ""),
                    }
            # ★ 无论成败都回写「本次尝试日」：否则失败的票会被每天重复打 API。
            #   失败不会因此静默 —— 上面已逐条出声，且冷却期一到会自动重试。
            rows_by_code[code]["fundamentals_fetch_date"] = as_of_str
            if i % 20 == 0 or i == len(missing):
                print(f"  [{i}/{len(missing)}] 完成")
        if failed:
            print(
                f"  ⚠️ 本轮抓取失败 {failed}/{len(missing)} 只（见上），"
                f"这些票的报告期可能仍滞后 —— 不是「已刷新」"
            )

    ordered = [rows_by_code[c] for c in required if c in rows_by_code]
    df = pd.DataFrame(ordered)
    if df.empty:
        raise RuntimeError("pool_fundamentals 为空，无法构建象限矩阵")

    df["fundamental_score"] = df.apply(
        lambda s: calc_fundamental_score(s.to_dict()), axis=1
    )
    _print_report_period_summary(df, as_of)
    df = df.sort_values("fundamental_score", ascending=False)
    df.to_csv(CSV_PATH, index=False, encoding="utf-8-sig")
    print(f"财务池已写入 {CSV_PATH}（{len(df)} 只，required={len(required)}）")
    _write_fundamentals_report(df)
    return df


def _print_report_period_summary(df: pd.DataFrame, as_of: pd.Timestamp) -> None:
    """打印报告期分布与滞后只数 —— 陈旧度判据的唯一可见出口（纯展示）。

    之前没有任何一行输出会提到「报告期」，所以整列冻结无人察觉。
    """
    from fetch_pool_fundamentals import expected_report_period

    exp = expected_report_period(as_of)
    s = (
        df["latest_report_period"]
        .astype(str)
        .str.replace(r"\.0$", "", regex=True)
        .str.strip()
    )
    s = s.where(s.str.fullmatch(r"\d{8}"))
    dist = {str(k): int(v) for k, v in s.value_counts(dropna=False).items()}
    print(f"  报告期分布（应已披露最新期 = {exp or '—'}）：{dist}")
    if exp:
        lag = int((s.notna() & (s < exp)).sum()) + int(s.isna().sum())
        if lag:
            print(
                f"  ⚠️ {lag}/{len(df)} 只报告期滞后于 {exp}"
                f"（抓取失败或尚未披露；下一轮会按重试间隔自动再试）"
            )


def _write_fundamentals_report(df: pd.DataFrame) -> None:
    """写财务体检报告（纯展示，2026-09-15）。

    由来：该报告此前**只在 fetch_pool_fundamentals.main() 里写**，而生产链走
    ensure_pool_fundamentals ⇒ output/pool_fundamentals_report.md 长期未产出（铁律 86 同款）。
    失败必须出声，不静默。
    """
    md_path = OUTPUT / "pool_fundamentals_report.md"
    try:
        from fetch_pool_fundamentals import build_markdown

        md_path.write_text(build_markdown(df), encoding="utf-8")
    except Exception as exc:
        print(
            f"[trend_fund] ⚠️ [SILENT-FAIL] 财务体检报告未产出"
            f"（{type(exc).__name__}: {exc}）→ 请检查 fetch_pool_fundamentals.build_markdown"
        )
        return
    print(f"财务体检报告已写入 {md_path}")


def validate_fundamentals_df(df: pd.DataFrame) -> list[str]:
    from fetch_pool_fundamentals import calc_fundamental_score

    issues: list[str] = []
    for _, row in df.iterrows():
        code = str(row["ts_code"])
        expected = calc_fundamental_score(row.to_dict())
        actual = row.get("fundamental_score")
        if pd.isna(actual):
            issues.append(f"{code}: fundamental_score 缺失")
            continue
        if abs(float(actual) - expected) > 0.05:
            issues.append(
                f"{code}: fundamental_score 不一致 stored={actual} recomputed={expected}"
            )
    return issues


def validate_matrix_df(matrix: pd.DataFrame, must_have: set[str]) -> list[str]:
    from build_trend_fundamental_matrix import (
        assign_quadrant,
        fund_side,
        thresholds_from_frame,
        trend_side,
    )

    issues: list[str] = []
    in_matrix = set(matrix["ts_code"].astype(str))
    for code in sorted(must_have):
        if code not in in_matrix:
            issues.append(f"{code}: 不在 trend_fund_matrix（缺 signal 或财务）")

    # ★ 2026-09-15：切点必须与**打标签时**是同一把尺，否则逐票重算必然全线报「不一致」。
    #   2026-09-15 起生产口径为「当日池内 p80/p40」，切点随矩阵一起产出；这里从矩阵取回，
    #   取不到时会打印 [SILENT-FAIL] 并回退常量（那时不一致告警就是真信号，别忽略）。
    thr = thresholds_from_frame(matrix)

    for _, row in matrix.iterrows():
        code = str(row["ts_code"])
        sv2 = row.get("score_v2")
        fs = row.get("fundamental_score")
        trend = row.get("trend_score") if "trend_score" in row.index else sv2
        if pd.isna(trend):
            trend = sv2
        if pd.isna(trend) or pd.isna(fs):
            if code in must_have:
                issues.append(f"{code}: matrix 行 trend_score/fundamental_score 有空值")
            continue

        exp_q = assign_quadrant(float(trend), float(fs), None, thr)
        act_q = str(row.get("quadrant_label") or "")
        if act_q != exp_q:
            issues.append(f"{code}: quadrant_label {act_q!r} != 期望 {exp_q!r}")

        exp_t = trend_side(float(trend), None, thr)
        if str(row.get("trend_side") or "") != exp_t:
            issues.append(f"{code}: trend_side 不一致")

        exp_f = fund_side(float(fs), thr)
        if str(row.get("fund_side") or "") != exp_f:
            issues.append(f"{code}: fund_side 不一致")

    return issues


def ensure_trend_fund_matrix(
    *,
    force_fundamentals: bool = False,
    strict: bool = True,
) -> Path:
    from build_trend_fundamental_matrix import build_matrix, load_inputs

    if not SIGNAL_CSV.exists():
        raise FileNotFoundError(f"缺少 {SIGNAL_CSV}，请先运行 signal_demo")

    fund_df = ensure_pool_fundamentals(force_refresh=force_fundamentals)
    fund_issues = validate_fundamentals_df(fund_df)
    if fund_issues:
        print(f"⚠️ 财务分校验 {len(fund_issues)} 条（展示前 5）:")
        for line in fund_issues[:5]:
            print(f"  {line}")

    sig, fund = load_inputs()
    matrix = build_matrix(sig, fund)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    matrix.to_csv(MATRIX_CSV, index=False, encoding="utf-8-sig")
    print(f"象限矩阵已写入 {MATRIX_CSV}（{len(matrix)} 行）")

    must = collect_must_have_codes()
    matrix_issues = validate_matrix_df(matrix, must)
    missing_must = [i for i in matrix_issues if "不在 trend_fund_matrix" in i]
    logic_issues = [i for i in matrix_issues if i not in missing_must]

    if logic_issues:
        print(f"⚠️ 矩阵逻辑校验 {len(logic_issues)} 条:")
        for line in logic_issues[:8]:
            print(f"  {line}")

    if missing_must:
        print(f"⚠️ 矩阵覆盖缺口 {len(missing_must)} 条（展示前 10）:")
        for line in missing_must[:10]:
            print(f"  {line}")

        # 2026-09-29 修正：把「必覆盖缺口」拆成两类，避免**池外**持仓（无行情源，
        # 结构上不可能进 trend_fund_matrix）把整条主链打挂。
        #   A) 池内（universe）标的缺失 → 真信号（数据/接口/join 出错），strict 下致命。
        #   B) 仅持仓、不在运行池 → 无行情 ⇒ 象限只能显示 —；大声告警但不致命，
        #      可用 TREND_FUND_STRICT_HOLDINGS=1 恢复致命。
        # 治理背景：池 = 195（pool_hash 锁定）；持仓 300238.SZ 未走
        #   pool_from_holdings.sync_holdings_to_universe，故一直不在池内。
        from universe import CANDIDATE_TS_CODES

        pool = set(CANDIDATE_TS_CODES)
        missing_codes = [line.split(":", 1)[0].strip() for line in missing_must]
        off_pool = [c for c in missing_codes if c not in pool]
        in_pool = [c for c in missing_codes if c in pool]
        strict_holdings = os.environ.get("TREND_FUND_STRICT_HOLDINGS", "0") == "1"

        if off_pool:
            print(
                f"  ⚠️ 其中 {len(off_pool)} 只仅持仓、不在 {len(pool)} 运行池"
                f"（无行情源，象限将显示 —）: {off_pool[:8]}"
            )
            print(
                "     处置：① 纳入覆盖 → pool_from_holdings.sync_holdings_to_universe"
                "（会变更池成员，需 owner 授权）；② 池外遗留仓 → 忽略本告警。"
                "TREND_FUND_STRICT_HOLDINGS=1 可恢复致命。"
            )

        fatal_codes = in_pool + (off_pool if strict_holdings else [])
        if strict and fatal_codes:
            raise RuntimeError(
                f"trend_fund_matrix 仍缺 {len(fatal_codes)} 只必覆盖标的"
                f"（池内 {len(in_pool)} / 池外持仓 {len(off_pool)}）；"
                "请检查 Tushare 财务接口或 signal/财务 inner join"
            )

    sig_codes = set(sig["ts_code"].astype(str))
    fund_codes = set(fund["ts_code"].astype(str))
    only_sig = sorted(sig_codes - fund_codes)
    if only_sig:
        print(
            f"warning: {len(only_sig)} 只在 signal、无财务（不进矩阵）: "
            f"{only_sig[:8]}{'…' if len(only_sig) > 8 else ''}"
        )

    # 2026-09-15 新增（P0）：产出象限报告（含分档实际命中率与标定样本）并打印一行摘要。
    _write_quadrant_report(matrix)

    # 2026-09-15 新增（P0）：权威切点文件也必须由生产路径落盘。
    _write_thresholds(matrix)

    return MATRIX_CSV


def _write_thresholds(matrix: pd.DataFrame) -> None:
    """把当日象限切点落盘（JSON 快照 + 历史累积），与矩阵同源。

    由来（2026-09-15 实测）：`quadrant_thresholds.json` 此前只有
      `build_trend_fundamental_matrix.__main__` 会写，而生产走本模块
      ⇒ 财务池刷新把切点从 75/54 推到 85/59 后，**矩阵已更新、权威切点文件仍停在旧值**
      （实测：矩阵 85/59 @19:03 vs JSON 75/54 @09:19，同源自相矛盾）。
      与铁律 86（报告长期未产出）、铁律 88（财务池建档即冻结）同类：**生产者与消费者不同路径**。
    ⚠️ 只补落盘，**不改任何阈值 / 象限判定 / 选股逻辑**；失败必须出声，不静默。
    """
    try:
        from build_trend_fundamental_matrix import write_thresholds

        thr = write_thresholds(matrix)
        print(
            f"[trend_fund] 切点已落盘 quadrant_thresholds.json"
            f"（source={thr.source} 趋势 {thr.trend_high:.4f}/{thr.trend_mid:.4f}"
            f" 业绩 {thr.fund_strong:.0f}/{thr.fund_mid:.0f}）"
        )
    except Exception as exc:
        print(
            f"[trend_fund] ⚠️ [SILENT-FAIL] 切点未落盘"
            f"（{type(exc).__name__}: {exc}）→ quadrant_thresholds.json 将停留在旧值，"
            f"下游读到的切点与实际矩阵不一致"
        )


def _write_quadrant_report(matrix: pd.DataFrame) -> None:
    """写象限报告 + 打印命中率摘要（纯展示，2026-09-15 P0）。

    由来：象限趋势轴阈值 9/15 重标（0.70/0.50 → 0.48/0.37），但**标称分位 ≠ 本池命中率**
      （名义 high 20%，实测 34.7%）—— 这类刻度漂移此前完全不可见。
    另已核实：该报告此前只有 build_trend_fundamental_matrix.__main__ 会写，而生产走本模块
      ⇒ output/trend_fund_matrix_report.md **长期未产出**。本次把产出挪到生产路径上。
    ⚠️ 只新增展示文件，**不改任何阈值 / 象限判定 / 选股逻辑**；失败必须出声，不静默。
    """
    report_path = OUTPUT / "trend_fund_matrix_report.md"
    try:
        from build_trend_fundamental_matrix import build_markdown, hit_rate_summary

        report_path.write_text(build_markdown(matrix), encoding="utf-8")
        summary = hit_rate_summary(matrix)
    except Exception as exc:
        print(
            f"[trend_fund] ⚠️ [SILENT-FAIL] 象限报告未产出"
            f"（{type(exc).__name__}: {exc}）→ 本池命中率漂移本轮不可见，请检查渲染器"
        )
        return

    print(f"象限报告已写入 {report_path}（含分档实际命中率与标定样本）")
    if summary:
        print(f"  {summary}")


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="确保趋势×财务象限矩阵完整并校验")
    parser.add_argument("--force-fundamentals", action="store_true")
    parser.add_argument("--no-strict", action="store_true")
    args = parser.parse_args()
    ensure_trend_fund_matrix(
        force_fundamentals=args.force_fundamentals,
        strict=not args.no_strict,
    )


if __name__ == "__main__":
    main()
