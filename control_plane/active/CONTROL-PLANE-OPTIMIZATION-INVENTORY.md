# control_plane 待优化模块清单

| 模块 | 现状 | 风险 | 建议动作 | 优先级 |
|---|---|---|---|---|
| runtime / polaris_dashboard | Dashboard 已完成本地 slot selection、静态渲染和 inspector 重绘，但 runtime 扩展位仍存在 placeholder / future adapter 语义。 | 上层交互已可用，但 future adapter、investment workspace 与数据新鲜度视图仍未落成真实数据面，容易形成“能切换但内容半占位”的产品落差。 | 继续补完只读 runtime 面板：先落 investment workspace、data freshness、future adapter schema 映射；保持不写回生产状态。 | P1 |
| agent_slots schema | 派生状态里仍出现 “Agent slot schema definition for Perplexity, Hermes, Pi Agent, Cursor, and future adapters” 作为待交付项。 | slot UI 已能切换，但如果 schema 不收口，不同 agent 的 capability / inspector / evidence 结构会持续漂移。 | 固定 slot 最小契约：display_name、role、status、current_task、handoff、capabilities、evidence、inspector、updated_at；补 schema source 与校验。 | P1 |
| queue / task lifecycle governance | 派生状态仍含多个 PENDING 任务，并有待交付项要求明确 pending/running/completed/awaiting_approval/failed 的允许迁移、终态条件、谁可写入及改派规则，且标注为未应用建议。 | 生命周期不正式化会让 inbox/ready/running/completed 与任务 JSON 中 status 字段长期存在双轨漂移。 | 形成正式状态机治理文档，并让 queue 目录语义、task status、handoff 规则、approval gate 一致。 | P1 |
| runtime vision / IA delta | 愿景文档已将 Polaris 定位为统一视觉操作面，覆盖 control-plane、agent panes、runtime architecture、trading-system views、data freshness 与 extension slots。 | 如果 IA 愿景长期大于实际实现，后续 patch 会不断堆在 dashboard 上而缺少阶段边界。 | 把 Vision/IA delta 拆成 v1-C、v1-D 的可执行 backlog，并显式标注哪些是已实现、哪些是 future。 | P2 |
| queue inbox / active docs | 多个 active 与 inbox 文档存在 stub 命中，反映有一批治理和验收文档仍以模板或半成品形态存在。 | 文档过多且状态不统一，会降低控制面的可审计性并增加重复任务风险。 | 对 active / inbox / ready 文档做去重、归档、状态标准化；保留 authority 文档，压缩模板残留。 | P2 |
| runtime derived artifacts hygiene | runtime 目录下已有 state.json、health.json、static.html、pid、log 等派生产物。 | 若缺少明确的刷新、归档和生命周期规则，运行态文件会逐渐混杂历史与当前状态。 | 为 runtime 产物补生命周期说明：谁生成、何时重建、何时可删除、哪些属于 authority 之外的派生物。 | P2 |
| future adapter / investment linkage | 派生状态中 investment workspace slot 仍显示保留型 placeholder，inspector 也明确写成 later Polaris phases。 | 交易/投资视图迟迟不接入，会让 control_plane 与真实业务工作区继续分离。 | 先做只读链接层，把 investment workspace 的核心路径、状态摘要与 freshness 接进 slot inspector。 | P2 |
| backup / baseline sprawl | control_plane/backups、baselines、runtime/backups 下存在较多历史快照。 | 快照过多而未分层，会增加审计成本并模糊当前 authoritative baseline。 | 统一备份命名、保留策略与索引说明，区分基线、热备、迁移快照和实验快照。 | P3 |
