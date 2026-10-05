# -*- coding: utf-8 -*-
"""行情/扩面/指数新鲜度门槛。落后就打出来，日链据此补拉。

调用：daily_core.run_pipeline（0a 之后）、daily_core.build_and_write_recap（约 514 行）。
Glob：adaptive_factor_search 无同名；script_0b / script_fetch_market_infra 负责拉数。
只读 CSV：input_data.csv、input_data_with_factors.csv、input_data_enriched.csv、enrichment_daily.csv、
index_000001_daily_full.csv、moneyflow_hsgt_daily.csv。
字段 trade_date, ts_code, net_mf_amount。hsgt 的 trade_date 为 YYYYMMDD。
用户：需要补跑，同时解决老是数据不是最更新的问题。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import logging

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
PRICE = DATA / "input_data.csv"
FACTORS = DATA / "input_data_with_factors.csv"
ENRICHED = DATA / "input_data_enriched.csv"
ENRICHMENT = DATA / "enrichment_daily.csv"
INDEX_SSE = DATA / "index_000001_daily_full.csv"
HSGT = DATA / "moneyflow_hsgt_daily.csv"
MF_MIN_COV = 0.50


def _max_date(path: Path, col: str = "trade_date") -> pd.Timestamp | None:
    if not path.exists():
        return None
    try:
        s = pd.read_csv(path, usecols=[col])[col]
    except Exception as exc:
        logging.warning("[SILENT-FAIL] 读取最大交易日失败: %s", exc)
        return None
    if s.empty:
        return None
    return pd.to_datetime(s.astype(str).str.replace(r"\.0$", "", regex=True), errors="coerce").max()


def _day_coverage(path: Path, asof: pd.Timestamp, col: str) -> float | None:
    if not path.exists() or asof is None:
        return None
    try:
        df = pd.read_csv(path, parse_dates=["trade_date"])
    except Exception as exc:
        logging.warning("[SILENT-FAIL] 读取日覆盖率失败: %s", exc)
        return None
    if col not in df.columns:
        return None
    day = df[pd.to_datetime(df["trade_date"]) == pd.Timestamp(asof)]
    if day.empty:
        return 0.0
    return float(pd.to_numeric(day[col], errors="coerce").notna().mean())


def freshness_report() -> dict[str, Any]:
    price_asof = _max_date(PRICE)
    payload: dict[str, Any] = {
        "price_asof": None if price_asof is None else str(price_asof.date()),
        "ok": True,
        "lags": [],
    }
    if price_asof is None:
        payload["ok"] = False
        payload["lags"].append("行情文件缺失")
        return payload

    checks = [
        ("factors", FACTORS),
        ("enriched", ENRICHED),
        ("enrichment", ENRICHMENT),
        ("sse_index", INDEX_SSE),
        ("hsgt", HSGT),
    ]
    for name, path in checks:
        d = _max_date(path)
        payload[f"{name}_asof"] = None if d is None else str(pd.Timestamp(d).date())
        if d is None or pd.Timestamp(d).normalize() < price_asof.normalize():
            payload["ok"] = False
            have = "无" if d is None else str(pd.Timestamp(d).date())
            payload["lags"].append(f"{name} {have} < 行情 {price_asof.date()}")

    cov = _day_coverage(FACTORS, price_asof, "net_mf_amount")
    if cov is None:
        cov = _day_coverage(ENRICHMENT, price_asof, "net_mf_amount")
    payload["net_mf_coverage"] = cov
    if cov is not None and cov < MF_MIN_COV:
        payload["ok"] = False
        payload["lags"].append(f"最新日 net_mf 覆盖 {cov:.0%} < {MF_MIN_COV:.0%}")
    return payload


def chain_output_health(market_date: str | None = None) -> dict[str, Any]:
    """日链产出日期对齐。落后就进 issues，未到期标签不算坏。"""
    md = market_date or market_data_date()
    md_digits = (md or "").replace("-", "")
    out = ROOT / "output"
    issues: list[str] = []
    checks: list[dict[str, Any]] = []

    def _add(name: str, have: str, ok: bool, note: str = "") -> None:
        checks.append({"name": name, "have": have, "ok": ok, "note": note})
        if not ok:
            issues.append(f"{name} {have or '无'} ≠ {md}" + (f"（{note}）" if note else ""))

    # paper_ab reco
    pab = out / "paper_ab_daily.csv"
    if pab.exists():
        reco = str(pd.to_datetime(pd.read_csv(pab, usecols=["reco_date"])["reco_date"], format="mixed").max().date())
        _add("paper_ab_daily", reco, reco == md)
    else:
        _add("paper_ab_daily", "", False, "缺失")

    # predeal cache
    cache = out / "guardian" / "predeal_bury_cache.csv"
    if cache.exists():
        mx = str(pd.read_csv(cache, usecols=["trade_date"])["trade_date"].astype(str).max())
        _add("predeal_bury_cache", mx, mx.replace("-", "") >= md_digits)
    else:
        _add("predeal_bury_cache", "", False, "缺失")

    # limitup lens
    lup = out / "limitup_continuation_lens.json"
    if lup.exists():
        obj = json.loads(lup.read_text(encoding="utf-8"))
        pred = str(obj.get("predict_date") or obj.get("asof") or "")
        pred_d = pred.replace("-", "")[:8]
        _add("limitup_continuation_lens", pred, pred_d == md_digits)
    else:
        _add("limitup_continuation_lens", "", False, "缺失")

    hermes = out / "hermes_eval_brief.md"
    _add("hermes_eval_brief.md", "有" if hermes.exists() else "", hermes.exists(), "被 cleanup 归档则缺")

    return {"market_date": md, "ok": not issues, "issues": issues, "checks": checks}


def print_freshness_report(report: dict[str, Any] | None = None) -> dict[str, Any]:
    r = report or freshness_report()
    status = "OK" if r.get("ok") else "STALE"
    print(f"数据新鲜度 [{status}] 行情={r.get('price_asof')}")
    for lag in r.get("lags") or []:
        print(f"  ⚠️ {lag}")
    if r.get("net_mf_coverage") is not None:
        print(f"  net_mf 覆盖={r['net_mf_coverage']:.0%}")
    try:
        ch = chain_output_health(r.get("price_asof"))
        print(f"日链产出 [{'OK' if ch['ok'] else 'GAP'}] 基准={ch.get('market_date')}")
        for issue in ch.get("issues") or []:
            print(f"  ⚠️ {issue}")
    except Exception as exc:
        print(f"  ⚠️ 日链产出检查失败: {exc}")
    return r


def enrichment_stale(report: dict[str, Any] | None = None) -> bool:
    r = report or freshness_report()
    return any("enrichment" in x or "net_mf" in x for x in (r.get("lags") or []))


def infra_stale(report: dict[str, Any] | None = None) -> bool:
    r = report or freshness_report()
    return any("sse_index" in x or "hsgt" in x for x in (r.get("lags") or []))


# ──────────────────────────────────────────────────────────────────────
# 产出 JSON 陈旧守卫（2026-09-03 建立 · 全项目唯一实现）
#
# 背景：data/ 下 23 份带日期的产出里，18 份停在 2026-08-14/15（20 天前），
# 格式完好、读取无报错。任何脚本 `json.load` 它们都会拿到旧数字，
# 而**没有任何机制提示这份数据是旧的**。这是「错误静默」的宏观形态：
# 不是数字算错，是**整份数据过期而不自知**——比算错更危险，因为算错还有
# 机会被反查发现，过期则连「该去反查」的提示都没有。
#
# 三个设计决定（都是踩坑得来的）：
#  1) 落后程度以「最新行情数据日」为基准，不用 today。
#     系统停跑一周时，today 会让所有产出显得「都过期 7 天」，噪声掩盖真信号；
#     用数据日比，落后量才是有意义且稳定的量。
#  2) 日期键名不唯一：as_of / asof / data_date / date 都要认。
#     实测 sector_momentum.json 用的是 asof+data_date，只认 as_of 会漏掉活产出。
#  3) 没法判定就不妄判：读不到日期时返回 unknown 并提示，不静默当新鲜。
# ──────────────────────────────────────────────────────────────────────

# 产出 JSON 里日期字段的可能键名（按优先级）
AS_OF_KEYS = (
    "as_of",
    "asof",
    "data_date",
    "date",
    "generated",
    "updated",
    "last_date",
    "as_of_input",
    "computed_at",
)

# 由每日决策链刷新的产出 —— 这些落后即故障。
# 维护方式：新增每日链写入的 data/*.json 时，把文件名加进来；
# 一次性分析产物**不要**加（加了会天天误报，反而淹没真告警）。
LIVE_OUTPUTS = frozenset({
    "pm_posture.json",          # pm_decision_engine
    "portfolio_real_pnl.json",  # portfolio_real_pnl
    "sector_momentum.json",     # refresh_sector_momentum
    "strategic_monitor.json",   # 战略监控
    "momentum_gate.json",       # 动量闸门
    "quotes_cache.json",        # refresh_prices → decision_journal 建仓价
    "wb_trend_watch_state.json",
})

# 落后多少「数据日」算陈旧。5 天 = 容纳一周内的停跑/长周末，超过就是真落后。
DEFAULT_MAX_LAG_DAYS = 5


def market_data_date() -> str | None:
    """最新行情数据日（YYYY-MM-DD）。产出陈旧度以它为基准，不用今天。"""
    d = _max_date(PRICE)
    return None if d is None else str(pd.Timestamp(d).date())


def _normalize_as_of(v) -> str | None:
    """把 as-of 收成 YYYY-MM-DD。认 ISO、YYYYMMDD、带时分的 generated。"""
    if v is None or isinstance(v, (dict, list, bool)):
        return None
    if isinstance(v, (int, float)):
        s = str(int(v))
    else:
        s = str(v).strip()
    if len(s) < 8 or not s[:4].isdigit():
        return None
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    digits = "".join(c for c in s[:8] if c.isdigit())
    if len(digits) == 8:
        y, m, d = digits[:4], digits[4:6], digits[6:8]
        try:
            if 1 <= int(m) <= 12 and 1 <= int(d) <= 31:
                return f"{y}-{m}-{d}"
        except ValueError:  # AUDIT-OK: _normalize_as_of 日期格式校验，非法日期返回 None 由调用方处理
            return None
    return None


def _pick_as_of(obj: dict) -> str | None:
    for k in AS_OF_KEYS:
        got = _normalize_as_of(obj.get(k))
        if got:
            return got
    return None


def json_as_of_lag(path: str | Path, market_date: str | None = None,
                   verbose: bool = False) -> dict:
    """核算一份产出 JSON 落后最新行情数据多少天。

    返回 {file, as_of, lag_days, market_date, status}
      status: fresh / stale / unknown（读不到日期）/ not_dated（非 dated 产出）
              / missing（文件不存在）

    verbose=True 时各失败分支会**打印**原因；默认安静，因为
    output_staleness_report 会对几十个文件批量调用它。但失败原因**永远**
    记在返回值的 status/reason 里，调用方拿得到 —— 不是静默丢弃。
    """
    p = Path(path)
    # market_date 先解析好，保证 unknown/not_dated 分支也能带出基准日
    md = market_date or market_data_date()
    out = {"file": p.name, "as_of": None, "lag_days": None,
           "market_date": md, "status": "missing"}
    if not p.exists():
        return out
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        out["status"] = "unknown"
        out["reason"] = f"解析失败 {type(e).__name__}"
        if verbose:
            print(f"⚠️ [fresh] {p.name} 解析失败（{type(e).__name__}: {e}）"
                  f"→ 新鲜度判为 unknown，不妄判新鲜也不妄判陈旧")
        return out
    if not isinstance(obj, dict):
        # 顶层是 list = 账本/配置类（如 holdings.json），结构上不可能带日期字段，
        # 不是「产出」，不报警（2026-09-03 自踩：按 unknown 报会把账本误报成旧数据）。
        out["status"] = "not_dated"
        out["reason"] = f"顶层是 {type(obj).__name__}，非 dated 产出"
        return out
    a = _pick_as_of(obj)
    out["as_of"] = a
    if a is None:
        out["status"] = "unknown"
        out["reason"] = f"无日期字段（试过 {AS_OF_KEYS}）"
        return out
    if md is None:
        out["status"] = "unknown"
        out["reason"] = "行情数据日不可得，无法判定落后"
        return out
    try:
        lag = (pd.Timestamp(md) - pd.Timestamp(a)).days
    except Exception:
        out["status"] = "unknown"
        out["reason"] = f"日期不可解析 as_of={a!r} market={md!r}"
        if verbose:
            print(f"⚠️ [fresh] {p.name} 的 as_of={a!r} 无法解析为日期"
                  f"→ 落后量算不出来，判为 unknown")
        return out
    out["lag_days"] = lag
    out["status"] = "fresh" if lag <= DEFAULT_MAX_LAG_DAYS else "stale"
    return out


def load_fresh_json(path: str | Path, default: Any = None,
                    max_lag_days: int = DEFAULT_MAX_LAG_DAYS,
                    strict: bool = False, verbose: bool = True) -> Any:
    """读产出 JSON，并在它落后于行情数据时喊出来。**代替裸 json.load。**

    这是「僵尸产出」的唯一防线：链上脚本读到 20 天前的文件时会当场报出
    「落后 N 个数据日」，而不是把旧数字当现价一路算下去。

    - 文件不存在 / 解析失败：返回 default 并告警（不静默）。
    - 无日期字段：返回数据 + 提示「无法判定新鲜度」（不妄判新鲜，也不阻塞）。
      顶层非 dict（账本/配置类）视为 not_dated，静默放行——它结构上不带日期。
    - lag > max_lag_days：告警；strict=True 时抛 RuntimeError 让调用方停。
    """
    p = Path(path)
    if not p.exists():
        if verbose:
            print(f"⚠️ [fresh] {p.name} 不存在 → 用默认值，调用方的结论缺这块输入")
        return default
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        if verbose:
            print(f"⚠️ [fresh] {p.name} 解析失败（{type(e).__name__}: {e}）→ 用默认值")
        return default

    info = json_as_of_lag(p, verbose=verbose)
    md = info["market_date"]
    if info["status"] == "unknown":
        if verbose:
            print(f"⚠️ [fresh] {p.name} 新鲜度**无法判定**（{info.get('reason')}）"
                  f"→ 当心它可能是旧数据；最新行情数据日为 {md}")
        return obj
    lag = info["lag_days"]
    if lag is not None and lag > max_lag_days:
        msg = (f"⚠️ [fresh] {p.name} 落后 {lag} 个数据日"
               f"（产出 {info['as_of']} vs 行情 {md}）→ 其中数字**不代表当前**，"
               f"先用产出脚本刷新再引用")
        if strict:
            raise RuntimeError(msg)
        if verbose:
            print(msg)
    return obj


def output_staleness_report(max_lag_days: int = DEFAULT_MAX_LAG_DAYS) -> dict:
    """扫 data/*.json 的日期字段，分成「活产出落后」与「僵尸产出清单」。

    只有 LIVE_OUTPUTS 里的落后才算**故障**（fail）；其余一次性分析产物
    计进 zombies 清单——它们不是 bug，但谁读到谁就有责任确认新鲜度。
    """
    md = market_data_date()
    fails: list[dict] = []
    zombies: list[dict] = []
    unknowns: list[dict] = []
    for p in sorted(DATA.glob("*.json")):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            # 解析失败的产出**必须**点名：它可能正是那个「格式坏掉却没人发现」的文件，
            # 静默 continue 会让扫描看起来正常（2026-09-03 自己写的第一版就是这个 bug）。
            print(f"⚠️ [fresh] {p.name} 解析失败（{type(e).__name__}: {e}）"
                  f"→ 未纳入陈旧扫描，请人工确认该文件是否还有效")
            continue
        if not isinstance(obj, dict) or _pick_as_of(obj) is None:
            continue          # 配置/账本类文件无日期字段，不是产出，跳过
        info = json_as_of_lag(p, md)
        if info["status"] == "unknown":
            unknowns.append(info)
        elif p.name in LIVE_OUTPUTS and (info["lag_days"] or 0) > max_lag_days:
            fails.append(info)
        elif (info["lag_days"] or 0) > max_lag_days:
            zombies.append(info)
    return {
        "market_date": md,
        "max_lag_days": max_lag_days,
        "fails": fails,
        "zombies": zombies,
        "unknowns": unknowns,
        "live_outputs": sorted(LIVE_OUTPUTS),
    }


if __name__ == "__main__":
    print_freshness_report()
    r = output_staleness_report()
    print(f"\n产出新鲜度（基准行情日 {r['market_date']}，阈值 {r['max_lag_days']} 天）")
    if r["fails"]:
        print(f"  🔴 活产出落后 {len(r['fails'])} 份：")
        for f in r["fails"]:
            print(f"     - {f['file']}：{f['as_of']} → 落后 {f['lag_days']} 天")
    else:
        print("  ✅ 活产出全部新鲜")
    if r["zombies"]:
        days = sorted({z["as_of"] for z in r["zombies"]})
        print(f"  🧟 僵尸产出 {len(r['zombies'])} 份（as_of 停在 {' / '.join(days)}）"
              f"—— 非故障，但读到它们的脚本须用 load_fresh_json 自检")
    if r["unknowns"]:
        print(f"  ❓ 无法判定 {len(r['unknowns'])} 份："
              f"{', '.join(u['file'] for u in r['unknowns'][:5])}")
