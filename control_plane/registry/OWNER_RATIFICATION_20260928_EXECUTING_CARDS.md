# 主人追认授权件 — executing 桶 3 张卡（2026-09-28 · 乙类）

**性质**：主人**授权记录**（追认既有执行授权）+ 逐字依据留证。本件**不新增权限范围**、**不扩 `allowed_paths`／`allowed_actions`**、**不改 `prohibited_*`**、**不改卡状态**。

## 一、主人依据（逐字）

> **追认授权**

上下文：助手就卡治理 clarify 得到的甲类裁定**明确把授权性字段留出**——原文逐字：

> 甲：授权按提案修——P-1 修 E1 桶位（pending→awaiting_approval）+ P-3 收窄 autofix 禁写授权性字段 + P-4 补 id/回执，**但不动 E2/E3/E4 的授权性字段（交由乙类裁定）**

即：3 张 `executing` 桶卡内 `task_mode=PROPOSAL_ONLY` / `execution_authorized=false` 与卡内既有授权痕迹矛盾，扫描器判 error `execution_state_without_auth`（共 3 条）。助手问「要不要追认授权？」，主人答上句 ⇒ **乙类＝追认授权**。

## 二、落地对象（3 张 · 改前逐卡备份）

| 卡 | 桶 | 卡内既有授权痕迹（取证） |
|---|---|---|
| `20260926_polaris_control_panel_v1c_agent_slots.json` | executing | `execution_notes`: 「Kaka explicitly authorized Perplexity to execute v1-C within allowed_paths.」 |
| `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json` | executing | `status_authority`: `kaka.execution_authorization`；`status_reason`: 「Execution started after explicit user instruction…」 |
| `POLARIS-P1-EXECUTOR-ADAPTERS-V0.json` | executing | `status_authority`／`status_reason` 同族（执行已启动） |

备份：`control_plane/backups/owner_ratification_20260928/`（3 张 · 改前原样）。

## 三、写入范围（明示 · 最小面）

逐卡仅 4 处：

1. `task_mode`: `PROPOSAL_ONLY` → `EXECUTION_AUTHORIZED`
2. `execution_authorized`: `false` → `true`
3. `authorization_updated_at`: `2026-09-28T23:20:00+08:00`
4. `authorization_record`（新增对象）：`granted_by`=kaka (owner)｜`granted_at`｜`basis_verbatim`=「追认授权」｜`decision_class`=乙类｜`recorded_by`=Hermes (小7, 受权代执行)｜`record`=本件路径｜`scope`=不扩权声明｜`prior_evidence`=卡内既有授权痕迹

**未动**：`status`（仍 `executing`）、`status_history`、`status_authority`、`status_reason`、`allowed_paths`、`allowed_actions`、`prohibited_domains`、`prohibited_actions`、`required_deliverables`、`acceptance`。

## 四、与 P-3 收窄的分工（防呆）

`control_plane/runtime/queue_lifecycle_metadata_correction.py` 的 `apply_fix()` 已按甲收窄为**永不写授权性字段**（落 `authorization_write: forbidden_by_owner_decision_20260928`）⇒ 该工具**造不出**授权声明。

故本次授权写入由**独立一次性落地器**执行：`~/.hermes/cache/scratch/ta_full_run/ratify_executing_cards_20260928.py`（受权代执行 · 只改上述 4 处 + 先备份）。

## 五、效果（只读复算）

- 改前：有 issue 卡 9（error 4 = 1 `bucket_field_mismatch` + 3 `execution_state_without_auth`）、warn 12
- E1 桶位按甲已修（pending→awaiting_approval）；本件修余下 3 条 `execution_state_without_auth`
- 改后复算值见 `control_plane/reports/POLARIS_WRAPUP_BOARD_20260928.md` §8 追加行

## 六、提交留证

- 第 10 笔：本件 + 3 张追认卡 + 3 张备份 + `OWNER_DECISIONS_20260928_NON_PPX_WRAPUP.md §7` + 看板 `§9` 一并提交
- `e202a9b78ecef7803a1034d7862f61571f618ed6`（短 `e202a9b`，9 files / +569 −6；9 件全在 `control_plane/`，**未 push**——`main` 无 upstream）

## 七、边界重申

- 本件为**授权记录**，非交易、非持仓、非评分、非生产调度动作。
- 执行人＝Hermes（2026-09-27 主人授权「交 Hermes 代执行（至 10/2）」）。
- 授权有效期按既有口径：**7 天**（`2026-10-04T23:59:59+08:00`）。
- Jev **未启用**（本轮 D-4 未启用，PPX 上轮裁「3甲：不启用」）。
