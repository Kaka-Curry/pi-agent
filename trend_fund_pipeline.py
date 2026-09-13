# -*- coding: utf-8 -*-
"""
趋势×财务象限：每日确保 pool 财务 + trend_fund_matrix 完整，并做一致性校验。

在 signal_demo 之后、持仓计划 / 复盘引用象限之前调用 ensure_trend_fund_matrix()。
"""

from __future__ import annotations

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


def ensure_pool_fundamentals(*, force_refresh: bool = False) -> pd.DataFrame:
    from fetch_pool_fundamentals import (
        CSV_PATH,
        calc_fundamental_score,
        fetch_one_stock,
        init_pro,
    )

    _restore_fundamentals_from_archive()
    required = collect_required_ts_codes()
    OUTPUT.mkdir(parents=True, exist_ok=True)

    rows_by_code: dict[str, dict] = {}
    if CSV_PATH.exists() and not force_refresh:
        old = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
        old.columns = [c.lstrip("\ufeff") for c in old.columns]
        for _, r in old.iterrows():
            rows_by_code[str(r["ts_code"])] = r.to_dict()

    def _needs_fetch(code: str) -> bool:
        if force_refresh or code not in rows_by_code:
            return True
        row = rows_by_code[code]
        if not row.get("latest_report_period"):
            return True
        if pd.isna(row.get("fundamental_score")):
            return True
        return False

    missing = [c for c in required if _needs_fetch(c)]
    if missing:
        print(f"财务池缺失/待刷新 {len(missing)} 只，开始 Tushare 抓取 …")
        pro = init_pro()
        for i, code in enumerate(missing, 1):
            print(f"  [{i}/{len(missing)}] {code}")
            try:
                rows_by_code[code] = fetch_one_stock(pro, code)
            except Exception as exc:
                print(f"    warning: {code} 抓取失败: {exc}")
                if code not in rows_by_code:
                    from universe import STOCK_NAME_MAP

                    rows_by_code[code] = {
                        "ts_code": code,
                        "name": STOCK_NAME_MAP.get(code, ""),
                    }

    ordered = [rows_by_code[c] for c in required if c in rows_by_code]
    df = pd.DataFrame(ordered)
    if df.empty:
        raise RuntimeError("pool_fundamentals 为空，无法构建象限矩阵")

    df["fundamental_score"] = df.apply(
        lambda s: calc_fundamental_score(s.to_dict()), axis=1
    )
    df = df.sort_values("fundamental_score", ascending=False)
    df.to_csv(CSV_PATH, index=False, encoding="utf-8-sig")
    print(f"财务池已写入 {CSV_PATH}（{len(df)} 只，required={len(required)}）")
    return df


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
        trend_side,
    )

    issues: list[str] = []
    in_matrix = set(matrix["ts_code"].astype(str))
    for code in sorted(must_have):
        if code not in in_matrix:
            issues.append(f"{code}: 不在 trend_fund_matrix（缺 signal 或财务）")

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

        exp_q = assign_quadrant(float(trend), float(fs))
        act_q = str(row.get("quadrant_label") or "")
        if act_q != exp_q:
            issues.append(f"{code}: quadrant_label {act_q!r} != 期望 {exp_q!r}")

        exp_t = trend_side(float(trend))
        if str(row.get("trend_side") or "") != exp_t:
            issues.append(f"{code}: trend_side 不一致")

        exp_f = fund_side(float(fs))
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
        if strict:
            raise RuntimeError(
                f"trend_fund_matrix 仍缺 {len(missing_must)} 只必覆盖标的；"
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

    return MATRIX_CSV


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
