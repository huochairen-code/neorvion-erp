# V17：业务 Task 与任务级短期记忆

日期：2026-12-16。仓库：`D:\learn\myProject\neorvion-erp`。

本文是 V17 的**实现说明与验收记录**。学习向导见 [v17-learning-guide.md](v17-learning-guide.md)。问题记录：[questions/0013-business-task-short-term-memory.md](questions/0013-business-task-short-term-memory.md)。

审查原文仍在 [agent-memory-and-context-management.md](../architecture/agent-memory-and-context-management.md)；V16 结论不覆盖。仓库根目录**没有** `AGENTS.md`，也没有 `docs/architecture/agent-memory-evolution-roadmap.md`；版本节奏以 [roadmap.md](roadmap.md) 为准。

**本轮只改 Copilot。** Knowledge 没有引入 Task。未实施 V18 ContextEnvelope / tokenizer / 摘要 / Query Rewrite，未实施长期 Memory 微服务，未给普通 Chat 加节点级崩溃恢复。

---

## 验收结论

| 问题 | 结论 |
|---|---|
| V17 实际完成了什么？ | 业务 Task 表、TaskResolver、任务级历史过滤、PreparedExecutionContext 任务快照、Chat/SSE/前端最小接入。 |
| PostgreSQL 是否权威？ | 是。任务状态、参数、焦点都在 `copilot_business_tasks`。未新增 Redis 任务缓存。 |
| 默认 Chat 路径是否接入？ | 是。持久化 Chat 在 `_prepare_with_intent` **先**跑 TaskResolver，不依赖 `intent_v15_mode`。未改部署配置。 |
| 一次 Run 完成是否结束 Task？ | 否。只记录 `last_agent_run_id`；用户关闭或显式取消才进入 `CANCELLED`。 |
| 切焦点是否取消旧任务？ | 否。`NEW_TASK`/`SWITCH_TASK` 把旧开放任务挂起为 `SUSPENDED`。 |
| 真实环境是否验收？ | **没有。** 本机 Copilot pytest 286 passed / 17 skipped；前端 91 passed；`tsc -b` 通过。真实 PostgreSQL 升级、Redis、LLM、ERP、浏览器 E2E 均为 BLOCKED。 |

---

## 1. 修改前后

### 修改前

同一会话里「查订单 A」之后「查它的库存」，历史、售后 IntentContext、Skill Pending 都按**整段会话**恢复最近等待。完整的新订单排名问题会被旧售后 Pending 抢走；「继续刚才那个」在多个目标并存时静默猜一个。

`AgentTaskRun.task_id` 只是一次 AgentRun 里的专业子任务（如 `sales_agent-1`），不是用户业务目标。

### 修改后

| ID | 含义 |
|---|---|
| `conversation_id` | 聊天容器 |
| `business_task_id` | 跨多轮的用户业务目标 |
| `agent_run_id` | 一次执行 |
| `AgentTaskRun.task_id` | 该次执行内部子任务，语义不变 |

一个 Conversation 可有多个业务 Task；一个 Task 可有多次 AgentRun。`active_task_id` 只表示当前焦点。

---

## 2. 调用顺序（源码）

持久化 Chat（`POST /api/v1/conversations/{id}/messages` 与 `POST /api/v1/chat` 在有 `conversation_id` 且存在 `PersistentTurn` 时）：

1. `PersistentChatService.prepare` — 幂等、会话锁、写用户/助手占位。重复 `client_request_id` 直接回放，**不再创建 Task**。
2. `_prepare_with_intent` — `BusinessTaskService.resolve_and_apply`
3. `TaskResolver.resolve` — 确定性规则；仅 `AMBIGUOUS` 且 `intent_llm_allowed()` 才调用 `maybe_llm_fallback`
4. `PersistentChatService.rebuild_task_history` — 按选定 Task 过滤；LEGACY 重试只取 `business_task_id IS NULL`
5. `resume_after_sale` / `resume_after_sale_from_task` — 仅 CONTINUE / SUPPLEMENT / UPDATE / SWITCH
6. `resolve_chat_intent`（V15，受 `intent_v15_mode` 控制）
7. `request_after_sale_time` — 仅 `NEW_TASK` 或尚无 relation
8. `prepare_chat_skill` — `allow_pending_resume` 仅对 CONTINUE / SUPPLEMENT / UPDATE / SWITCH
9. HTTP 捕获 `PreparedExecutionContext`（`schema_version=v17`，含 `business_task_id` / `task_version`）
10. 后台独立 Session 重建 Runtime；`begin_agent_run(..., business_task_id, task_version)`
11. 成功后 `_remember_task_run`：版本不匹配则忽略

职责：TaskResolver 只判断「这轮在处理哪件事」。不授权、不代替工具能力。用户传入的 `business_task_id` 必须 `get_owned`，不能信任客户端 ID。

---

## 3. 状态机

### 业务 Task

`ACTIVE` → `WAITING_INPUT`（Skill/售后缺参）→ `ACTIVE`（补齐）  
`ACTIVE`/`WAITING_INPUT` → `SUSPENDED`（被新任务或切换挂起，**不取消**）  
`WAITING_INPUT` 过期 → `EXPIRED`（在 `candidates()` 读取时标记）  
显式取消/关闭 → `CANCELLED`  
追问已完成/已取消/已过期任务 → 重新 `ACTIVE`（`reopen`）

**没有**在 AgentRun 成功时自动 `COMPLETED`。这是有意的：一次查询完成不代表用户目标结束。

### AgentRun

仍是 V16：`RUNNING` / `SUCCEEDED` / `FAILED` / `CANCELLED` / `DEGRADED` / `INTERRUPTED` / `TIMED_OUT`。  
Task `WAITING_INPUT` **不是** Run 仍在执行。澄清/补参走 `complete_without_run`，不建虚假 RUNNING Run。

### Pending

`COLLECTING_INPUT` / `READY` / `CANCELLED` / `EXPIRED`。参数权威在 Task 的 `confirmed_params` / `missing_params`。Pending 是 Skill Schema 投影，按 `business_task_id` 过滤；每个 Task 最多一个 COLLECTING；`business_task_id IS NULL` 的遗留 Pending 仍按会话唯一。

---

## 4. 数据库

增量迁移：`services/copilot/alembic/versions/20261216_0021_v17_business_tasks.py`  
`revision=20261216_0021`，`down_revision=20261210_0020`。**未改已发布历史 Migration。**

表名是 `copilot_business_tasks`，避免与 `AgentTaskRun.task_id` 混淆。原规划名 `copilot_tasks` 未采用。

### 升级前只读审计（不得擅自删除）

```sql
SELECT COUNT(*) FROM copilot_messages;
SELECT COUNT(*) FROM copilot_pending_skill_invocations WHERE status = 'COLLECTING_INPUT';
SELECT COUNT(*) FROM copilot_intent_contexts WHERE status = 'COLLECTING';
SELECT tenant_id, user_id, conversation_id, COUNT(*)
FROM copilot_pending_skill_invocations
WHERE status = 'COLLECTING_INPUT'
GROUP BY 1, 2, 3
HAVING COUNT(*) > 1;
```

### 回退

`alembic downgrade 20261210_0020` 删除本版列、约束和 `copilot_business_tasks`。不删除历史消息。历史 `business_task_id` 本就可为空。

### 并发

`BusinessTask.version` 乐观锁。`update_if_version` 不匹配返回 False → `AppError` 40986。迟到 Run 的 `remember_run` 使用预检时的 `task_version`，对不上则忽略。客户端可带 `expected_task_version`。

---

## 5. Redis

**未新增任务状态 Key。** 继续复用 V16：Chat lease、SSE Stream、取消旗标。故障行为与 PostgreSQL 一致性见 [v16-execution-reliability.md](v16-execution-reliability.md)。Task 不以 Redis 为权威。

---

## 6. 前端最小接入

- 会话详情返回 `tasks` / `active_task`；F5 后 `getConversation` 恢复焦点与等待状态。
- `streamChat` 可带 `business_task_id` / `reply_to_message_id` / `task_action` / `expected_task_version`；旧客户端可省略。
- 重试**不**携带当前焦点 Task。
- SSE `task_resolved`；澄清时 `IntentStatusCard` 列出候选。
- 下拉切换焦点调用 `POST .../tasks/{id}/focus`，不取消旧任务，不把旧 Run 重连到新任务。
- 「关闭任务」调用 `POST .../tasks/{id}/cancel`。已发生的 ERP 操作不会被撤销。

会话消息列表仍按 Conversation 展示，不按 Task 隐藏历史。隔离发生在**模型执行上下文**，不是独立任务管理后台。

---

## 7. 场景 A–L（实现 vs 验证）

| 场景 | 源码策略 | 本轮验证 |
|---|---|---|
| A 订单 → 它的库存 | 指代 + 已确认实体继承；库存重新查询 | 单元：`test_order_then_inventory_continues_same_task` |
| B 售后等待 vs 完整订单排名 | 完整新查询 → `NEW_TASK`，不 resume 旧 Pending | 单元 + HTTP 排名入口（旧会话 Pending 不再被取消，而是留在挂起任务上） |
| C 回到售后并补时间 | `SWITCH` + `resume_after_sale_from_task`；无按单列售后则能力不足说明 | 单元：from_task；真工具能力仍走 `list_after_sales`，**不编造按订单售后分析** |
| D 「继续刚才那个」 | 多个开放任务 → `AMBIGUOUS` | 单元 |
| E Pending 过期 | 完整新问题 → NEW_TASK；孤立「最近30天」→ 澄清 | 单元 |
| F 刷新 / 认证重放 | 详情恢复焦点；`client_request_id` 幂等 | 前端单测覆盖刷新契约；真浏览器 BLOCKED |
| G 跨租户/用户/会话 | `get_owned`；显式 ID 40486 | Postgres 集成测试已写，环境 skip |
| H 并发 / 迟到 Run / 切焦点 | version；Run 快照 `task_version` | 单元 + 集成测试已写，PG skip |
| I 取消等待 vs 取消执行 | Task CANCELLED ≠ Message/Run 取消；ERP 不回滚 | 单元文本取消；真取消链路沿用 V16 |
| J 重试旧任务消息 | `retry_source_task_id`，不用当前焦点 | 单元 |
| K 重启 | Task 在 PG；普通 Chat Run 按 V16 标 INTERRUPTED，不续跑 Graph | 未做崩溃实验 |
| L LLM/工具/DB 失败 | `fail_before_run` / V16 终态收敛 | 沿用 V16 单测；本轮未复测真故障 |

---

## 8. 测试证据（本轮实测，不沿用历史数字）

| 层 | 结果 |
|---|---|
| 已实现 | 是。默认持久化 Chat 已接入。 |
| 单元 / HTTP | Copilot `uv run pytest`：**286 passed，17 skipped**（2026-12-16 本机）。含 `tests/test_v17_business_tasks.py`。 |
| 数据库集成 | `tests/test_v17_postgres_integration.py` 在未配置 `COPILOT_TEST_DATABASE_URL`（库名须 `_test` 结尾）时 **skip**。**BLOCKED**。 |
| 真实模型 | **BLOCKED**。未调用 DeepSeek/百炼。 |
| 浏览器 E2E | **BLOCKED**。未打开 Shell/Copilot 页面。前端 vitest **91 passed**；`tsc -b` 通过。不得写成 E2E 通过。 |
| 生产验收 | **未做**。未执行 Alembic upgrade、未连真实 `neorvion_copilot`。 |

Mock / 替身 HTTP 通过 ≠ 真实联调通过。

---

## 9. 能力边界（明确不做）

- 不把历史消息用 LLM 批量猜测 `business_task_id`。
- 不开放同会话并行生成。
- 不撤销已发生的 ERP 写操作。
- IntentContext 仍是**会话级一行**；切走售后任务后补参以 Task.missing_params 为权威。
- 没有按销售订单号列出售后记录的专用工具；不能编造该分析。
- Knowledge Chat 无 Task。
- 普通 Chat 仍无 PostgresSaver。
