# V22：Agent Harness 整体架构与统一执行契约

日期：2026-12-21。仓库：`D:\learn\myProject\neorvion-erp`。

学习向导见 [v22-learning-guide.md](v22-learning-guide.md)。

V16 持久化执行、V17 业务 Task、V18 Context Envelope、V20/V21 记忆仍然有效。V22 **不**替换 LangGraph，**不**新建 `harness_runs` 表，**不**新增 Redis 队列。

---

## 验收结论

| 问题 | 结论 |
|---|---|
| 是否新写一套 Agent Framework？ | **没有。** `AgentHarness` 只协调已有 Runtime。 |
| 是否替换 LangGraph？ | **没有。** 执行面仍是 `MultiAgentWorkflow` / `CopilotWorkflow`。 |
| 普通对话 / AUTO / MANUAL Skill？ | 生产 SSE 路径已打上统一契约；Skill 与普通对话仍共用 Runtime。 |
| Replay Evaluation？ | `ReplayEvaluationRunner` 把 Fixture 映射为 `ExecutionRequest` / `ExecutionResult`，`invoked_runtime=false`。 |
| 主动洞察 / 定时任务 / Ecosystem Skill？ | **本版未强行迁入。** 见学习文档接入边界。 |
| 数据库 / Redis？ | **无新增表、无新 Key。** |
| 真实模型 / 浏览器 E2E / 生产验收？ | **BLOCKED。** |

---

## 1. 开发前审查

| 能力 | 是否已属 Harness | 依据 |
|---|---|---|
| HTTP 预检与后台执行解耦 | 是 | `ensure_live_run` + `start_persistent_run` + `subscribe` |
| PreparedExecutionContext | 是 | `execution/context.py` |
| Lease / Heartbeat / Replay SSE | 是 | `chat_run.py` |
| 模型/工具次数上限 | 是（边界在 Graph/Executor） | `CopilotWorkflow._agent_node`、`ToolExecutor.execute` |
| Intent / Skill / Memory | 被 Harness 调用，不是 Harness 自己实现 | `intent/`、`skills/`、`memory/` |
| Replay Evaluation | 旁路，不跑 Graph | `ReplayEvaluationRunner` |
| Insights / Scheduler | 旁路 | `InsightService.analyze` 直接调模型 |
| Graph Checkpoint 续跑 | **未实现** | 普通 Chat 无 PostgresSaver |
| 聊天墙钟超时绑定治理 | V22 补齐：预检显式写入时强制 | `PreparedExecutionContext.max_execution_seconds` |

重复逻辑仍存在、本版不强行合并：无会话 `/chat`、Ecosystem `SkillExecutionService`、Insight analyze 各自 `enforce_runtime_governance`。

---

## 2. 数据库与 Redis

**未增加迁移。** 原因：`copilot_agent_runs`、`copilot_messages`、评测表已能表达 Run 生命周期；策略快照和次数写入现有 `AgentRun.usage` JSON。

`usage` 额外键（Token 结算仍只读 `prompt_tokens` / `completion_tokens`）：

```json
{
  "prompt_tokens": 120,
  "completion_tokens": 40,
  "model_calls": 2,
  "tool_calls": 1,
  "execution_source": "CHAT"
}
```

Redis 继续只用 V16：

| Key | 类型 | TTL | 用途 |
|---|---|---|---|
| `copilot:chat-lease:{tenant_id}:{message_id}` | STRING | `chat_lease_seconds`（≥30） | Worker 租约 |
| `copilot:chat-events:{tenant_id}:{message_id}` | STREAM | 与租约同级 | SSE 回放 |
| `copilot:chat-cancel:{tenant_id}:{message_id}` | STRING | 短 TTL | 取消旗标 |

Redis 故障：`probe_lease` 返回 `unavailable`，不得误杀 RUNNING。权威状态在 PostgreSQL。

---

## 3. 发布与回滚

- 无 Alembic。回滚即回退本版代码。
- 旧 `PreparedExecutionContext` v16/v17/v18 仍可校验；新字段均有默认值。
- SSE 事件名未改。前端多出来的 `trace_id` / `task_id` 可忽略。
- **禁止自动对生产库执行迁移**（本版也没有迁移可执行）。
