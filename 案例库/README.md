# 案例库（手法沉淀）

目的：把实盘里验证过的「可重复手法」沉淀成候选筛选决策，服务后续主升浪捕捉。

## 生命周期

| 状态 | 含义 | 动作 |
|------|------|------|
| `draft` | 结构已识别，二波/结果未确认 | 每日跟踪，禁止写入 SELECTION_ENGINE 硬规则 |
| `confirmed` | 触发条件达成（如放量过前高） | 升格正式案例，校准筛选 checklist |
| `failed` | 触发失败条件（如跌破止损结构） | 归档为反例，记录失败点 |
| `retired` | 过期或被更好模板替代 | 保留历史，不再参与扫描 |

## 现行跟踪

| 案例 ID | 手法 | 标的 | 状态 |
|---------|------|------|------|
| `deshi_trilogy_202607` | 主力三部曲（吸筹→放量突破→深V回接→二波） | 301158.SZ 德石股份 | draft |
| `jiangfeng_materials_focus_202607` | 半导体靶材重点关注（P0） | 300666.SZ 江丰电子 | review_active |
| `duofuduo_climax_cascade_202607` | 高潮派发→瀑布→恐慌底反抽（风控复盘） | 002407.SZ 多氟多 | review_active |

## 日更命令

重点关注名单：`data/focus_watchlist.json` → `output/guardian/focus_watch_status.md`

```bash
python3 track_pattern_cases.py          # 用因子最新日更新全部 draft
python3 track_pattern_cases.py 2026-07-28
```

流水线 `pipeline_dual_account_v13.py` 收尾也会顺带跑一次（失败不影响主流程）。

## 升格进选股引擎

仅当案例 `status=confirmed` 且 checklist 经人工确认后，才允许把规则写入 `SELECTION_ENGINE.md` / 扫描模块。草稿阶段只做观察与日志。
