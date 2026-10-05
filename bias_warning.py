# -*- coding: utf-8 -*-
"""已污染历史产物的只读警示（Universe 治理第 1 批 · D6=a）。

背景
----
2026-09-19 的 Universe 审计实证发现：以下产物把 **2026-08-28 才定型的
`CURRENT_193` 静态名单**原样套用到更早的历史时期：

| 产物 | 起始日 | 股票集 |
|---|---|---|
| `data/rec_backfill_topN.csv` | 2024-08-21 | 193（= 当前池） |
| `output/paper_ab_picks.csv` | 2025-05-30 | 193（= 当前池） |
| `output/ml_weight_scan_daily.csv` | — | 193（= 当前池） |
| `output/flag_needle_ledger.csv` | — | 193（= 当前池） |

而 `output/_archive/recap/*/daily_recap_*.md` 显示池规模 **2026-05-23 只有 63 只**，
2026-05-23 之前**连池记录都不存在**（占全 A 面板 1,143 个交易日的 92.7%）。

处置
----
**不删除、不改写原 CSV**。只在同级目录新增只读 `_BIAS_WARNING.md`。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

#: 需警示的产物（相对项目根）。
WARNED_ARTIFACTS: tuple[str, ...] = (
    "data/rec_backfill_topN.csv",
    "output/paper_ab_picks.csv",
    "output/ml_weight_scan_daily.csv",
    "output/flag_needle_ledger.csv",
)

WARNING_FILENAME = "_BIAS_WARNING.md"

#: ⚠️ 2026-09-20：池 193 → 195（新增 300661.SZ 圣邦股份、603156.SH 养元饮品）。下面两个 hash **各司其职，不可合并**：
#:   POOL_HASH_LIVE            —— 当前 universe.py md5（**生成新警示**时用）；2026-10-03 非成分改动后重钉
#:   POOL_HASH_FROZEN_WARNING  —— 2026-09-19 冻结的那两份 _BIAS_WARNING.md 里嵌入的历史 hash（**校验**用）
#: 注：`POOL_HASH_LIVE` 是**文件层**指纹（字节敏感）。成分层权威指纹是 `pool_snapshot.MANAGED_ROSTER_HASH`。
POOL_HASH_LIVE = "2611eea3595cd6cdae9288fba09731d3"
POOL_HASH_FROZEN_WARNING = "d68ea7bc304b2302ecad03a5abb0f9dd"
#: 向后兼容别名（语义 = live）
CURRENT_193_POOL_HASH = POOL_HASH_LIVE

#: 池定型日期。
POOL_KNOWN_AT = "2026-08-28"


def _body(dirname: str, artifacts: list[str]) -> str:
    files_md = "\n".join(f"- `{a}`" for a in artifacts)
    return f"""# ⚠️ 偏差警示 · 已污染的历史产物

> **本文件由 `bias_warning.py` 生成，只读放行。请勿删除本文件；也请勿删除或改写原 CSV。**
> 生成日：2026-09-19（Universe 治理第 1 批，用户决策 **D6=a**）

## 1. 本目录下受影响的产物

{files_md}

## 2. 污染事实

这些产物把 **`CURRENT_193` 静态名单**（于 **{POOL_KNOWN_AT}** 定型，`pool_hash = {POOL_HASH_LIVE}`）
原样套用到了**更早的历史时期**。

审计证据（`output/_archive/recap/<YYYYMMDD>/daily_recap_*.md`，共 74 个日期）：

| 日期 | 池规模 |
|---|---|
| 2026-05-23 | **63** |
| 2026-06-04 | 115 |
| 2026-07-21 | 158 |
| 2026-08-11 | 187 |
| **2026-08-28** | **193**（定型） |

- **2026-05-23 之前：完全无池记录**（占全 A 面板 1,143 个交易日的 **1,059 日 / 92.7%**）
- **2026-05-23 ~ 2026-08-18：只有规模、没有完整名单**（`INCOMPLETE_MEMBERSHIP`）
- **2026-08-19 起：才有逐日完整名单**（`output/_archive/dated/signal_demo_all_*.csv`）
- 池在 **3 个月内从 63 → 193（+130 只）**，且 **0 次移出**

## 3. 偏差清单（四类同时存在）

| 偏差 | 说明 | 方向 |
|---|---|---|
| **Survivorship（幸存者）** | 池内 **0 只**退市/长期停牌股；全 A 有 **192 只**最后交易日 < 2026-09-01 | 高估收益 |
| **Selection（选择）** | 池是回看式精选，3 个月 +206% 扩张，入选标准含「近期表现好」 | 高估收益 |
| **Industry concentration（行业集中）** | 前 4 行业占 **60%**（半导体 40%、CPO 22%）；池内行业数 31 vs 全 A 111 | 放大 beta |
| **Universe beta（宇宙 β）** | `output/recap/universe_debias_report.md`（2026-08-14）实测：187 只宇宙等权相对沪深300 累计超额 **+124.6pp**、年化 **+112.6pp** | 高估绝对收益 |

池 vs 全 A 截面偏离（2026-09-18）：流通市值中位 **404 亿 vs 50 亿（8.1×）**、
PE 中位 **112.3 vs 43.0（2.7×）**、PB **8.14 vs 2.69（3.1×）**、成交额 **15.9 亿 vs 1.0 亿（15.7×）**。

## 4. 🚫 禁止事项

- ❌ **禁止把绝对收益、Sharpe、累计收益、最大回撤解释为「可交易的 alpha」**
- ❌ 禁止用这些产物的 `2026-05-23` 之前分段做任何 PIT / 因子发现结论
- ❌ 禁止把 `in_pool` / `theme_tags` / `role_allowed` 当作历史训练特征（target leakage）
- ❌ 禁止删除或改写上述原 CSV 与本警示文件

## 5. ✅ 唯一允许的用法

仅可做**带 `bias_flag` / `pool_known_at` 标注的描述性研究**，或**中性化后的截面相对研究**：

- 必须使用 `CURRENT_193_BACKFILL` 作为 `universe_id`
- 必须带 `pool_known_at = "{POOL_KNOWN_AT}"`（或更晚）
- `bias_flags` 至少包含 `SURVIVORSHIP` / `SELECTION` / `INDUSTRY_CONCENTRATION` / `UNIVERSE_BETA`
- 按 **D2=b**：**只允许中性化后的截面相对结果，禁止绝对收益结论**
- 按 **D4=a**：行业口径为 `panel_long.industry`，所有输出必须标 **`INDUSTRY_NON_PIT`**

## 6. 后续实验的强制前置

任何引用这些产物的实验，**必须在 manifest 中同时引用**：

```json
{{
  "universe_id": "CURRENT_193_BACKFILL",
  "pool_hash": "{POOL_HASH_LIVE}",
  "pool_known_at": "{POOL_KNOWN_AT}",
  "bias_flags": ["SURVIVORSHIP", "SELECTION", "INDUSTRY_CONCENTRATION", "UNIVERSE_BETA", "INDUSTRY_NON_PIT"],
  "bias_warning_ref": "{dirname}/{WARNING_FILENAME}"
}}
```

并用 `python universe_guard.py --manifest <path>` 前置校验 —— **hash 不符或缺字段即非零退出**。

---

*本警示不修改任何原始数据；原始 CSV 的字节与 mtime 保持原样。*
"""


def target_dirs(root: Path | str) -> dict[Path, list[str]]:
    """`{目录: [受影响的产物相对路径]}`，按目录归并（同一目录只放一份警示）。"""
    r = Path(root).resolve()
    out: dict[Path, list[str]] = {}
    for rel in WARNED_ARTIFACTS:
        p = r / rel
        out.setdefault(p.parent, []).append(rel)
    return out


def write_bias_warnings(root: Path | str, *, dry_run: bool = False) -> dict:
    """生成缺失的警示文件。**已存在则不改写**（保持只读、幂等）。"""
    r = Path(root).resolve()
    created: list[str] = []
    existing: list[str] = []
    readonly_failures: list[str] = []
    for d, arts in sorted(target_dirs(r).items()):
        p = d / WARNING_FILENAME
        if p.exists():
            existing.append(str(p))
            continue
        if dry_run:
            created.append(str(p) + " (dry-run)")
            continue
        d.mkdir(parents=True, exist_ok=True)
        p.write_text(_body(str(d.relative_to(r)) if d != r else ".", sorted(arts)), encoding="utf-8")
        try:
            os.chmod(p, 0o444)
        except Exception as exc:  # pragma: no cover
            readonly_failures.append(f"{p}: {type(exc).__name__}: {exc}")
        created.append(str(p))
    return {
        "created": created,
        "existing": existing,
        "readonly_failures": readonly_failures,
        "warned_artifacts": list(WARNED_ARTIFACTS),
    }


def required_phrases() -> tuple[str, ...]:
    """测试与人工复核共用的「必须有」文本片段。"""
    return (
        "Survivorship",
        "Selection",
        "Industry concentration",
        "Universe beta",
        "124.6pp",
        "2026-08-28",
        POOL_HASH_FROZEN_WARNING,
        "禁止把绝对收益、Sharpe、累计收益",
        "pool_known_at",
        "bias_flags",
        "CURRENT_193_BACKFILL",
        "universe_guard.py",
        "禁止删除或改写上述原 CSV",
        "INDUSTRY_NON_PIT",
        "中性化后的截面相对",
    )


if __name__ == "__main__":
    import json
    import sys

    root = Path(__file__).resolve().parent
    dry = "--dry-run" in sys.argv
    print(json.dumps(write_bias_warnings(root, dry_run=dry), ensure_ascii=False, indent=2))


# ══════════════════════════════════════════════════════════════════════════
# 排序证据治理第 1 批（2026-09-19）：冻结冲突的 score_v3 历史来源
# ══════════════════════════════════════════════════════════════════════════

WARNING_FILENAME_SCORE_HISTORY = "SCORE_HISTORY_EVIDENCE_WARNING.md"

#: 被冻结的历史 score_v3 来源及其**冻结基线指纹**（写入警示文件，供后续校验）。
#:
#: 判据分层（2026-09-29，owner 授权「按你的建议进行」；举证见
#: ``output/dsh_20260929_frozen_artifacts_and_same_address_writers.md`` §1.4）：
#:   · 默认 ``mode="strict"``：整文件 size + mtime + md5 三者全等才算 intact —— 适用于**一次性回填件**。
#:   · ``mode="append_only"``：size 不减 + mtime 不早于冻结 + 表头逐字不变 才算 intact ——
#:     适用于**设计上逐日 append 的件**（对逐日 append 件整文件 md5 冻结，属判据与文件性质冲突，必然假警报）。
#: 注意：``append_only`` **不等于**字节级不可变 —— 冻结时字节已不可追溯（该件在冻结前即逐日追加），
#: 故返回项显式携带 ``verification_scope`` / ``residual_gap``，不暗示"已完全核验"。
FROZEN_SCORE_HISTORY: tuple[dict, ...] = (
    {
        "path": "data/rec_backfill_topN.csv",
        "size": 5_368_390,
        "mtime_ns": 1_789_306_715_240_673_585,
        "md5": "e7f520b586607794ad6e59747e7ab1d5",
        "note": "一次性回填（mtime 2026-09-13）；2024-08-21 ~ 2026-09-11 / 500 日 / 每日中位 184 行",
        "mode": "strict",
    },
    {
        "path": "output/paper_ab_picks.csv",
        "size": 16_969_634,
        "mtime_ns": 1_789_733_033_229_269_308,
        "md5": "e59253a0d8549991be279aa2e212aa09",
        "note": "逐日生成（mtime 2026-09-18）；2025-05-30 ~ 2026-09-18 / 306 日 / 20 arm 的 Top-N",
        "mode": "append_only",
        "expected_header": "reco_date,arm,rank,ts_code,name,score_v2,score_v2_factor,rank_today_v2,score_v3,score_v3_base,rank_today_v3,score_eligible_rank,ret_20d,ret_60d,score_pullback_20,score_trend_60,vol_factor,cta_sharpe,ret_1d,ret_3d,ret_5d,is_oracle_top10_3d,is_oracle_top10_5d",
        # 前缀指纹重新冻结（2026-09-29，owner 授权「按你的建议继续进行」）：
        # 原整文件 md5 只代表 09-18 冻结时刻；该件逐日 append 且冻结前字节不可追溯，
        # 故改由「前缀字节指纹」承保最早历史行的不可改写性（此后任何前缀改写都会被检出）。
        # 上方 size/mtime_ns/md5 为**原冻结记录**，保留不动（只增不改）。
        "prefix_bytes": 65_536,
        "prefix_md5": "f47f14f887074c596fba836d445539ed",
        "refrozen_at": "2026-09-29",
        "refrozen_basis": "以 2026-09-29 实测内容为锚（size=17_170_127 / mtime_ns=1_790_157_950_358_659_150）；09-19 冻结前字节不可追溯，属已知残留缺口",
    },
)

#: 引用这两个来源时**必须**同时携带的证据状态。
EVIDENCE_STATUS_NON_PIT = "NON_PIT_CONFLICTING_HISTORY"

#: 比对事实（可复现）：baseline arm 下同日同股 score_v3 仅约 1.3% 完全一致。
CONFLICT_FACTS = {
    "compared_arm": "baseline",
    "comparable_rows": 2775,
    "identical_pct": 1.3,
    "median_abs_diff": 0.018466,
    "max_abs_diff": 0.241674,
    "compared_span": "2025-05-30 ~ 2026-09-11（300 个重叠交易日）",
}


def _score_history_body() -> str:
    rows = "\n".join(
        f"| `{e['path']}` | {e['size']:,} | `{e['mtime_ns']}` | `{e['md5']}` | {e['note']} |"
        for e in FROZEN_SCORE_HISTORY
    )
    return f"""# ⛔ 排序证据警示 · 冲突的 score_v3 历史来源（冻结）

> **本文件只读、append-only。** 追加记录可以，**不得改写/删除本文件**，也不得改写/删除/移动/重新生成下表两个原文件。
> 生成日：2026-09-19（排序证据治理第 1 批）

## 1. 被冻结的来源

| 文件 | size (B) | mtime_ns | md5 | 说明 |
|---|---|---|---|---|
{rows}

## 2. 冻结基线（用于后续校验）

```json
{json.dumps(list(FROZEN_SCORE_HISTORY), ensure_ascii=False, indent=2)}
```

**校验**：任一文件的 `md5` / `size` / `mtime_ns` 与上表不符 → 说明该源已被改动，**必须停止一切引用并上报**。

## 3. 冲突事实

两份文件都含有历史 `score_v3`，但**结果互相矛盾**：

| 项 | 值 |
|---|---|
| 比对口径 | 同一 `arm=baseline`（即 `PRIMARY_SCORE_COL = score_v3`）同日同股 |
| 可比记录 | **{CONFLICT_FACTS['comparable_rows']:,}** 行 |
| **完全一致比例** | **约 {CONFLICT_FACTS['identical_pct']}%** |
| 中位绝对差 | **{CONFLICT_FACTS['median_abs_diff']}** |
| 最大绝对差 | **{CONFLICT_FACTS['max_abs_diff']}** |
| 重叠区间 | {CONFLICT_FACTS['compared_span']} |

**无法确认任何一份是「当时 PIT 真实生成」**：

- `data/rec_backfill_topN.csv` 的 mtime 为 **2026-09-13**，却在 `2024-08-21` 起就有完整截面 → 属**一次性回填**，
  且发生时 `CURRENT_193` 名单尚未定型（池规模 2026-05-23 才 63 只）。
- `output/paper_ab_picks.csv` 为逐日生成，但每日仅保存 20 个 arm 的 Top-N，**不是全截面**；
  且与前者在同一坐标上大面积不一致 → 至少有一方并非当时 PIT 结果。
- 结论：**两者都不能作为排序能力的证据。**

## 4. 🚫 禁止事项

- ❌ **禁止裁定**哪一份「更正确」
- ❌ **禁止拼接 / 择优**（不得按日期或按股票从两份里挑好的拼成一条序列）
- ❌ 禁止用任一版本重跑 **alpha / 因子 / 权重** 实验
- ❌ 禁止据此做任何**生产调整**（`score_v3` 权重、持仓、Decision Card）
- ❌ 禁止把两者之一当作「PIT 排序证据」

## 5. ✅ 唯一允许的用途

仅可作为 **「历史系统输出不一致」的审计证据**。

后续任何引用，**必须**同时携带：

```
evidence_status = {EVIDENCE_STATUS_NON_PIT}
```

并在实验 manifest 中显式声明该状态；`ranking_guard` 会在研究实验引用时**直接拒绝**。

## 6. 未来的合法排序证据

只有一种：

> 在信号日 **T 当时真实生成、可复现、绑定同日 PIT 池快照**、
> 且带输入 / 代码 / hash 证据的 **Ranking Snapshot**
> （`data/ranking_snapshots/RANKSNAP-YYYYMMDD.parquet`，
> `evidence_status = PIT_GENERATED`，见 `output/research/ranking_pit/`）。

在真实 PIT 排序快照积累至 **≥250 个交易日**之前：

- 只可做**描述性监控**；
- **禁止**声称排序 alpha；
- **禁止**据此调生产权重。

---

*本警示不修改任何原始数据；上表两个原文件的字节与 mtime 保持原样。*
"""


def score_history_targets(root: Path | str) -> list[Path]:
    """两份警示文件的落点（`data/` 与 `output/` 各一份，覆盖全部被冻结来源）。"""
    r = Path(root).resolve()
    dirs = {r / Path(e["path"]).parent for e in FROZEN_SCORE_HISTORY}
    return [d / WARNING_FILENAME_SCORE_HISTORY for d in sorted(dirs)]


def write_score_history_warnings(root: Path | str, *, dry_run: bool = False) -> dict:
    """生成缺失的 score-history 警示。**已存在则不改写**（保持只读、幂等）。"""
    r = Path(root).resolve()
    created: list[str] = []
    existing: list[str] = []
    readonly_failures: list[str] = []
    for p in score_history_targets(r):
        if p.exists():
            existing.append(str(p))
            continue
        if dry_run:
            created.append(str(p) + " (dry-run)")
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_score_history_body(), encoding="utf-8")
        try:
            os.chmod(p, 0o444)
        except Exception as exc:  # pragma: no cover
            readonly_failures.append(f"{p}: {type(exc).__name__}: {exc}")
        created.append(str(p))
    return {"created": created, "existing": existing, "readonly_failures": readonly_failures}


def score_history_fingerprints(root: Path | str) -> list[dict]:
    """重算两个被冻结来源的当前指纹（只读）。"""
    import hashlib

    r = Path(root).resolve()
    out = []
    for e in FROZEN_SCORE_HISTORY:
        p = r / e["path"]
        if not p.exists():
            out.append({**e, "present": False})
            continue
        st = p.stat()
        h = hashlib.md5()
        with open(p, "rb") as fh:
            for c in iter(lambda: fh.read(1 << 20), b""):
                h.update(c)

        mode = str(e.get("mode") or "strict")
        base = {"path": e["path"], "present": True, "size": st.st_size,
                "mtime_ns": st.st_mtime_ns, "md5": h.hexdigest(),
                "frozen_size": e["size"], "frozen_mtime_ns": e["mtime_ns"],
                "frozen_md5": e["md5"], "mode": mode}

        if mode == "append_only":
            # 逐日 append 件：验"历史未被截断/未回退 + 表头未变 + 前缀字节未被改写"
            header_ok: bool | None = None
            if e.get("expected_header"):
                try:
                    with open(p, "r", encoding="utf-8") as fh:
                        header_ok = fh.readline().lstrip("\ufeff").rstrip("\r\n") == e["expected_header"]
                except OSError:
                    header_ok = None
            size_ok = st.st_size >= int(e["size"])
            mtime_ok = st.st_mtime_ns >= int(e["mtime_ns"])
            # 前缀指纹（重新冻结后安装；未安装时为 None ⇒ 不假装核验过）
            prefix_md5 = None
            prefix_ok: bool | None = None
            if e.get("prefix_bytes"):
                h2 = hashlib.md5()
                with open(p, "rb") as fh:
                    h2.update(fh.read(int(e["prefix_bytes"])))
                prefix_md5 = h2.hexdigest()
                prefix_ok = prefix_md5 == e.get("prefix_md5")
            base.update({
                "header_unchanged": header_ok,
                "size_not_shrunk": size_ok,
                "mtime_not_earlier": mtime_ok,
                "prefix_bytes": e.get("prefix_bytes"),
                "prefix_md5": prefix_md5,
                "frozen_prefix_md5": e.get("prefix_md5"),
                "prefix_unchanged": prefix_ok,
                "verification_scope": ("append_only_monotonic+prefix_byte_equal"
                                       if prefix_ok is not None else "append_only_monotonic"),
                "residual_gap": ("仅前缀 %s 字节 + 表头 + 单调性受保；前缀之后的**历史段**若被改写且长度不缩，仍不可检出"
                                 "（09-19 冻结前字节不可追溯）" % e.get("prefix_bytes")) if prefix_ok is not None else
                                "冻结时字节不可追溯；字节级不可变需 owner 重新冻结后由前缀指纹承保",
                "unchanged": bool(size_ok and mtime_ok and header_ok is not False
                                  and (prefix_ok is not False)),
            })
        else:
            base.update({
                "verification_scope": "whole_file_byte_equal",
                "unchanged": (st.st_size == e["size"] and st.st_mtime_ns == e["mtime_ns"]
                              and h.hexdigest() == e["md5"]),
            })
        out.append(base)
    return out


def score_history_required_phrases() -> tuple[str, ...]:
    """测试与人工复核共用的「必须有」文本片段。"""
    return (
        "data/rec_backfill_topN.csv",
        "output/paper_ab_picks.csv",
        "e7f520b586607794ad6e59747e7ab1d5",
        "e59253a0d8549991be279aa2e212aa09",
        "5368390",
        "16969634",
        "1789306715240673585",
        "1789733033229269308",
        "互相矛盾",
        "1.3%",
        "无法确认任何一份是「当时 PIT 真实生成」",
        "禁止裁定",
        "禁止拼接",
        "禁止用任一版本重跑",
        "历史系统输出不一致",
        EVIDENCE_STATUS_NON_PIT,
        "不得改写",
        "RANKSNAP-YYYYMMDD.parquet",
        "PIT_GENERATED",
        "250 个交易日",
    )
