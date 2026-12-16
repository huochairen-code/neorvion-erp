# V17 学习指南：业务任务隔离与任务级短期记忆

配套实现说明：[v17-business-task-memory.md](v17-business-task-memory.md)  
问题记录：[questions/0013-business-task-short-term-memory.md](questions/0013-business-task-short-term-memory.md)

本文按一条真实问题把架构讲完。不要按「第几天学哪一章」拆开读。

贯穿场景：**用户先说「查订单 SO2026000004」，再说「查它的库存」。**

代码以当前仓库为准。V16 执行可靠性见 [v16-execution-reliability.md](v16-execution-reliability.md)。V17 不替代 V16。

---

# 第一层：必学内容

## 1. V17 解决什么问题

企业里一次会话很少只办一件事。同一窗口里可能先查订单、再分析售后、再问库存。如果短期记忆按「整段聊天最近 20 条」塞给模型：

1. 售后还在等「最近 30 天」时，用户突然问「哪个销售订单金额最大」，旧 Pending 会把新问题当成补参。
2. 「查它的库存」找不到「它」是哪张订单，或把售后时间范围当成库存条件。
3. 页面上的焦点任务和真正在跑的 AgentRun 被当成同一件事：等待输入被显示成仍在生成。

V17 收成一句话：**先判定这轮在办哪一件业务事，再按这件事过滤历史、继承已确认实体、交接执行快照。**

它不负责「用户以后默认人民币」（长期记忆），也不负责「进程死了从半截 Graph 接着想」（Checkpoint）。

## 2. 修改前会怎样

还是「查订单 SO2026000004」然后「查它的库存」：

- 历史按会话窗口进入 Prompt，售后补参、订单结论、工具协议混在一起。
- `IntentContext` 和 Skill Pending 各自恢复「最近一次等待」。
- `AgentTaskRun.task_id` 看起来像任务 ID，其实只在一次 AgentRun 内有效。

## 3. 修改后怎么走（通俗）

先记住四个词：

- **Conversation**：聊天容器，可以装多件事。
- **Business Task**：用户要办的一件事，例如「查这张订单及其库存」。
- **AgentRun**：这件事上的一次执行。跑完不等于这件事结束。
- **焦点 `active_task_id`**：当前 UI 盯着哪件事。切焦点不取消旧事。

```mermaid
flowchart TD
    U["用户：查订单 SO2026000004"] --> FE["Copilot 前端 streamChat"]
    FE --> HTTP["HTTP：锁会话、写消息占位"]
    HTTP --> TR["TaskResolver：NEW_TASK"]
    TR --> PG["PostgreSQL 写入 copilot_business_tasks"]
    PG --> RUN1["第一次 AgentRun：查订单"]
    RUN1 --> U2["用户：查它的库存"]
    U2 --> TR2["TaskResolver：CONTINUE_TASK 继承订单号"]
    TR2 --> HIST["只取该 Task 的历史"]
    HIST --> RUN2["第二次 AgentRun：重新查库存"]
    RUN2 --> AUTH["工具执行前重新鉴权"]
```

```mermaid
flowchart TD
    subgraph http [HTTP 预检]
    A["chat_stream / chat"] --> B["PersistentChatService.prepare"]
    B --> C["_prepare_with_intent"]
    C --> D["BusinessTaskService.resolve_and_apply"]
    D --> E["TaskResolver.resolve"]
    E --> F["rebuild_task_history"]
    F --> G["resume_after_sale 或 request_after_sale_time"]
    G --> H["resolve_chat_intent"]
    H --> I["prepare_chat_skill"]
    I --> J["PreparedExecutionContext"]
    end
    subgraph bg [后台]
    J --> K["start_persistent_run"]
    K --> L["open_run_session"]
    L --> M["apply_constraint_intersection"]
    M --> N["begin_agent_run 带 business_task_id"]
    N --> O["_remember_task_run 按 task_version"]
    end
```

## 4. 三个地方各记什么

| 位置 | 记什么 | 进程重启后 |
|---|---|---|
| TaskResolver 候选摘要 | 判定归属用的 goal/status/实体，**不**整段进执行 Prompt | 每轮从 PG 重读 |
| PostgreSQL Task | 目标、状态、已确认参数、缺失参数、实体引用、version | **还在，这是权威** |
| Redis | 仍是 V16 的租约/SSE/取消 | 按 TTL 过期；**没有**任务状态缓存 |

## 5. 必学边界

- 继承订单号/SKU，不继承旧库存金额、旧审批授权。
- 「取消刚才的订单查询」取消 Copilot 任务；「如何取消订单申请」是业务讨论。
- 界面取消等待任务 ≠ 取消正在 RUNNING 的生成。后者仍走 V16 消息取消。
- 已完成任务可以追问（`reopen`）；关闭任务同样可以显式再打开。不会自动复活过期 Pending 去抢新问题。

---

# 第二层：核心实现

## 2.1 数据模型

表：`copilot_business_tasks`（不是规划名 `copilot_tasks`）。

| 字段 | 作用 |
|---|---|
| tenant_id / user_id / conversation_id | 归属；复合 FK 到会话 |
| origin_message_id | 根用户消息，可空 |
| status | ACTIVE / WAITING_INPUT / SUSPENDED / COMPLETED / CANCELLED / EXPIRED |
| goal | 用户目标原文截断 |
| task_type | 如 `sales_order.query`、`inventory.query`、`after_sale.analysis` |
| confirmed_params / missing_params | 参数权威 |
| entity_refs | 已确认定位实体 |
| constraints | 预留约束 JSON，当前几乎不用 |
| version | 乐观锁，从 1 起 |
| expires_at | 仅 WAITING_INPUT 有意义 |
| last_agent_run_id | 最近一次 Run 引用，无 FK（避免与 AgentRun 循环） |

关联：

- `copilot_conversations.active_task_id`（use_alter，切焦点 SET NULL）
- `copilot_messages.business_task_id` 可空
- `copilot_agent_runs.business_task_id` + `task_version`
- `copilot_intent_contexts.business_task_id`
- `copilot_pending_skill_invocations.business_task_id`

部分唯一索引：每个 Task 最多一个 `COLLECTING_INPUT` Pending；`business_task_id IS NULL` 的遗留 Pending 仍按会话唯一。

迁移：`20261216_0021_v17_business_tasks.py`。升级前审计 SQL 见实现说明。失败则整次 migration 回滚。downgrade 不删历史消息。

事务：判定与落库在 HTTP Session；后台 Run 用独立 Session。切焦点只 UPDATE `active_task_id`，不改已开始 Run 的 `business_task_id`。

## 2.2 TaskResolver

文件：`services/copilot/app/business_tasks/resolver.py`  
类：`TaskResolver`  
入口：`resolve(TaskResolveRequest) -> TaskResolution`

判定顺序（不是无限关键词 if/return 堆砌，而是固定阶段）：

1. 重试：原消息所属 Task；无归属则 `NEW_TASK` + `retry_legacy_unassigned`
2. 显式 `business_task_id` / `reply_to_message_id`：先校验候选列表（即已过滤归属）
3. 显式取消 / 关闭口令
4. 文本规则：切换、补参、过期孤立参数、指代、同域继续、完整新查询
5. 仍 `AMBIGUOUS` 且 V15 LLM 允许：`maybe_llm_fallback`；失败保持澄清

关系：`NEW_TASK` / `CONTINUE_TASK` / `SUPPLEMENT_INPUT` / `SWITCH_TASK` / `UPDATE_TASK` / `CANCEL_TASK` / `AMBIGUOUS`。

与 V15 的顺序：**Task 在前，Intent 在后。** 避免循环：Intent 不再自己决定「最近任务」。`intent_v15_mode` 默认 DISABLED 未改；TaskResolver 在持久化路径上始终运行。

## 2.3 历史隔离

`ConversationRepository.recent_completed_messages(..., business_task_id=, extra_message_ids=, legacy_unassigned=)`  
`PersistentChatService.rebuild_task_history`

- 选定 Task：只取该 Task 消息；显式引用可通过 `extra_message_ids` 带入，并保留来源。
- LEGACY 重试：只取 `business_task_id IS NULL`。
- 新 Task 第一轮：几乎只有本轮用户句。
- V16 的 `historical_observation`、权限重验、tool 协议成对仍然有效。

TaskResolver 读取的候选 goal/status **不会**因此全部进入执行模型。

## 2.4 执行交接

`PreparedExecutionContext` `schema_version` 默认 `v17`，增加：

- `business_task_id`
- `task_version`
- `task_relation`
- `inherit_entity_refs`

后台 `apply_constraint_intersection` 写回 Runtime。后续切焦点不能改写这次 Run 的目标。

## 2.5 前端

`apps/copilot/src/pages/CopilotPage.tsx` 顶栏显示当前任务；下拉 `focusConversationTask`；关闭 `cancelConversationTask`。  
`apps/copilot/src/api/chat.ts` `streamChat` 带任务字段；重试省略这些字段。  
`IntentStatusCard` 渲染候选按钮。

---

# 第三层：深入研究

## 3.1 精选文件（建议阅读顺序）

1. `services/copilot/app/business_tasks/resolver.py` — 先看 `resolve`、`_from_text`、`_anaphora`。为什么先规则后模型：归属错误比漏调用一次 LLM 更贵。
2. `services/copilot/app/business_tasks/service.py` — `resolve_and_apply`、`apply`、`remember_run`。为什么 NEW_TASK 只挂起不取消。
3. `services/copilot/app/api/v1/chat.py` — `_prepare_with_intent`。这是真正接入点。
4. `services/copilot/app/services/persistent_chat.py` — `rebuild_task_history`、`begin_agent_run`、`_remember_task_run`。
5. `services/copilot/app/execution/context.py` — 任务快照如何进后台。

辅助：`entities.py`（实体抽取）、`models/business_task.py`、`alembic/versions/20261216_0021_v17_business_tasks.py`、`apps/copilot/src/pages/CopilotPage.tsx`。

## 3.2 完整操作教程（本机有服务时）

以下假设 Copilot 8013、已登录、已执行 `20261216_0021`。**本轮开发机未跑通真实服务，下列为操作剧本，不是已执行记录。**

1. 打开 Copilot 会话页，发送：`查订单 SO2026000004`（把编号换成租户里真实存在的订单）。
2. 预期：SSE 先 `task_resolved` `relation=NEW_TASK`，再工具查订单。顶栏出现当前任务。
3. 发送：`查它的库存`。
4. 预期：`CONTINUE_TASK`，Prompt 里有订单号，**库存工具重新打 ERP**，不复用上一轮金额。
5. SQL：

```sql
SELECT id, status, goal, task_type, version, entity_refs, last_agent_run_id
FROM copilot_business_tasks
WHERE conversation_id = :cid AND user_id = :uid;

SELECT id, role, left(content,80), business_task_id, status
FROM copilot_messages
WHERE conversation_id = :cid
ORDER BY id;

SELECT id, status, business_task_id, task_version
FROM copilot_agent_runs
WHERE conversation_id = :cid
ORDER BY id;
```

6. Redis：不应出现 `task:` 新前缀。仍只有 V16 lease/stream/cancel。
7. Trace/SSE：看 `task_resolved`、`intent_resolved`、`run_start`。`WAITING_INPUT` 时助手消息应已 COMPLETED，不是 RUNNING。
8. 断点：`TaskResolver.resolve`、`BusinessTaskService.apply`、`rebuild_task_history`、`capture_prepared_context`。

再测打断：发送「分析近期售后情况」→ 应 NEW_TASK 并等待时间，上一订单任务 SUSPENDED。再发「查询销售订单中金额最大的订单」→ 又一个 NEW_TASK，不应把「最大订单」写进售后 Pending。

## 3.3 异常

| 情况 | 行为 |
|---|---|
| 显式 task 不属于本会话 | 40486 或 AMBIGUOUS 澄清 |
| version 冲突 | 40986 |
| 多个开放任务 + 「刚才那个」 | AMBIGUOUS + 候选按钮 |
| 过期后只说「最近30天」 | 澄清，不复活 |
| LLM 兜底失败 | 保持 AMBIGUOUS |
| 预检失败 | `fail_before_run`，不永久 loading |
| 服务重启时 RUNNING | 按 V16 reconcile 为 INTERRUPTED |

## 3.4 测试证据

见 [v17-business-task-memory.md](v17-business-task-memory.md) 第 8 节。本轮：Copilot pytest 286 passed / 17 skipped；前端 91；tsc 通过。真实 PG/LLM/浏览器 BLOCKED。

## 3.5 未完成

- 真实库升级与回退演练
- 浏览器 F5 / 候选点击 E2E
- IntentContext 仍会话级一行，多售后任务并发等待时投影会互相覆盖；执行层用 Task 行兜底
- 无按订单号列出售后的工具
- Knowledge 无 Task
- V18 Token/摘要未做

---

# 面试题（结合本项目）

**1. Conversation、Business Task、AgentRun、AgentTaskRun.task_id 有什么区别？**  
会话是容器；Business Task 是用户要办的一件事，可以跨多轮、多次执行；AgentRun 是一次 Graph 执行；`AgentTaskRun.task_id` 只是该次执行里销售 Agent 的子步骤名，不能当业务主键。

**2. 为什么等待补参不能显示成还在生成？**  
Task `WAITING_INPUT` 走 `complete_without_run`，助手消息已经 COMPLETED。AgentRun 的 RUNNING 才表示生成中。两者状态机分开。

**3. 「查它的库存」如何既继承订单又重新鉴权？**  
TaskResolver 把已确认 `sales_order` 放进 `inherit_entities` 和 Runtime。历史工具结果仍标为历史观察。库存工具按当前 JWT 再查 ERP。

**4. 售后正在等时间，用户问金额最大的订单，为什么必须新 Task？**  
完整新查询且领域不同 → `NEW_TASK`。`allow_pending_resume` 为假。过期 Pending 不能抢占。否则会把排名问题当成日期补参。

**5. 切焦点会取消旧任务吗？会撤销 ERP 吗？**  
不会。只改 `active_task_id`，旧 Task 挂起。取消 Copilot 任务不调用 ERP 冲销。

**6. 重试旧消息为什么不能用当前焦点？**  
重试绑定原用户消息的 `business_task_id`。否则会把售后参数带进订单重试，或反过来。

**7. 参数会不会被迟到 Run 覆盖？**  
Task.version 乐观锁；Run 保存开始时的 `task_version`；`remember_run` 对不上就丢弃。HTTP 可带 `expected_task_version`。

**8. Redis 里有没有任务状态？**  
没有新增。Lease/SSE/取消仍是 V16。重启后读 PostgreSQL。普通 Chat 仍不能从 Graph 节点续跑。
