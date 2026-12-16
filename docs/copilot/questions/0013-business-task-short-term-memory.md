# 0013：业务 Task 归属、参数所有权与会话级 IntentContext（V17）

- 状态：V17 源码落地；真实 PG / 浏览器 / 模型仍 BLOCKED
- 日期：2026-12-16
- 范围：Copilot 业务 Task、TaskResolver、任务级历史、Pending/售后协调、前端焦点
- 关联：[0006](0006-context-memory-management.md)、[0009](0009-task-interruption-and-intent-clarification.md)、[0011](0011-pending-context-isolation-and-capability-matching.md)、[0012](0012-execution-context-memory-architecture.md)
- 版本文档：[v17-business-task-memory.md](../v17-business-task-memory.md)、[v17-learning-guide.md](../v17-learning-guide.md)

本次不实施 ContextEnvelope、统一 tokenizer、历史摘要、Query Rewrite、长期记忆微服务、普通 Chat PostgresSaver。

## 1. 为什么会出现这些问题

V16 把预检和后台执行拆开以后，短期记忆仍然按会话窗口组装。售后 IntentContext 与 Skill Pending 各自恢复「最近等待」，完整新查询会被抢走。`AgentTaskRun.task_id` 被误当成跨轮业务 ID。

用户传入的 task id、reply 消息 id 若直接信任，会串会话或串租户。

## 2. 本轮仍然存在的复杂点（以当前源码为准）

| 编号 | 问题 | 当前处理 | 剩余 |
|---|---|---|---|
| Q17-1 | IntentContext 仍是会话一行 | `business_task_id` 不匹配则不 resume；`resume_after_sale_from_task` 用 Task.missing_params | 两个售后 WAITING 并存时，会话行会被后一次覆盖 |
| Q17-2 | 无按订单号列出售后的工具 | 能力不足返回说明，不编造 | 产品缺口，不是 Task 模型能补的 |
| Q17-3 | 历史消息 `business_task_id` 为空 | 允许为空；禁止 LLM 回填 | LEGACY 重试只用无归属历史，可能偏短 |
| Q17-4 | 前端消息列表不按 Task 过滤 | 执行 Prompt 隔离；UI 仍展示整段会话 | 切任务后仍能看见旧气泡，这是最小接入 |
| Q17-5 | TaskResolver LLM 兜底绑在 `intent_llm_allowed()` | 默认 DISABLED 不额外打模型 | ENABLED 时 AMBIGUOUS 才可能多一次分类调用 |
| Q17-6 | `last_agent_run_id` 无 FK | 避免与 AgentRun 循环引用 | 需要应用层保证引用有效 |
| Q17-7 | 真实 PG 未 upgrade | 增量 migration 已写 | 生产/测试库 BLOCKED |

## 3. 参数所有权

- **Task** 拥有 `confirmed_params` / `missing_params` / `entity_refs`。
- **Pending** 拥有 Skill JSON Schema、固定 SkillVersion、collected_input 投影。
- **IntentContext** 拥有售后 origin_task 诊断快照，不是第二套参数源。
- 补参成功：`mark_ready` 写 Task；Pending 变 READY。不要两处各改一套互不等价的字段还不协调。

## 4. 实施结果

源码已按 V17 范围接入默认持久化 Chat。对照与测试见 [v17-business-task-memory.md](../v17-business-task-memory.md)。

不得把 286 条 pytest 或 91 条前端单测写成真实模型/浏览器/生产验收。
