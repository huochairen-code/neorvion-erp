# V22 学习指南：Agent Harness 与统一执行契约

配套实现说明：[v22-agent-harness.md](v22-agent-harness.md)

贯穿场景：**用户说「查询 ERP 中金额最大的订单，然后查询相关商品库存并给出分析」。系统走现有 Copilot 对话 Runtime，而不是一套新的 Agent Framework。**

V16 见 [v16-learning-guide.md](v16-learning-guide.md)，V18 见 [v18-learning-guide.md](v18-learning-guide.md)，V21 见 [v21-learning-guide.md](v21-learning-guide.md)。V22 不替代它们。

代码以当前仓库为准。确定性单测已覆盖契约、策略求交、预算恢复和 Replay 映射。真实 PostgreSQL 升级、真实 LLM、浏览器 E2E、生产验收仍为 BLOCKED。

---

# 第一层：必学内容

## 1. 什么是 Agent Harness

用一句话：**Harness 是 Agent 真正开始跑之前和跑完之后的安全带与仪表盘，不是引擎。**

引擎是 LangGraph：模型调用、工具循环、Multi-Agent 路由。  
安全带是：验身份、准备上下文、套上次数和超时限制、记下 Run、处理取消、把结果和 Trace 关联起来。

企业里同一个 Agent 能力会从好几个门进来：对话、Skill、评测回放、以后还可能有定时任务。如果每个门自己写一遍「怎么启动、怎么限流、怎么算失败」，权限和预算就会被绕开。Harness 的工作是让这些门走同一份执行契约。

它**不是**：

- 新的工作流 DSL
- LangGraph 替代品
- 分布式调度平台
- 记忆中台或评测中台

## 2. Harness、LangGraph、Agent Framework 的区别

| | 负责什么 | 本仓库对应 |
|---|---|---|
| Agent Framework | 图、状态、节点循环 | LangGraph + `CopilotWorkflow` / `MultiAgentWorkflow` |
| Agent Runtime | 这一轮内存里的工作台：工具、白名单、已消耗次数 | `AgentRuntime` |
| Agent Harness | 请求进图之前、结果出图之后的协调 | `app/harness/` + 已有 `chat_run.py` |
| Platform | 跨服务观测、评测报表、安全治理 | `services/platform` 通过 Copilot 内部导出拉取 |

关系：HTTP/评测 → **Harness 协调** → 已验证身份 + Prepared 契约 + Policy → **LangGraph Runtime** → 事件落库 / SSE → Harness 映射结果。  
Platform 不执行 Agent，只消费 `run_id` / `task_id` / `trace_id`。

## 3. 为什么需要统一执行契约

V1～V21 已经能跑对话，但契约分散：

1. 对话 SSE 有 `PreparedExecutionContext`，评测回放没有。
2. Chat SSE 的 `run_id` 是 `message_id`，Platform 导出的 `run_id` 经常是 `AgentRun.id`。
3. 预检白名单在交接对象里，租户治理在 `RuntimeGovernance` 里，恢复时次数可能从 0 再数。
4. Multi-Agent 路由曾把全局工具上限写成 `settings.tool_max_calls`，可能放宽租户治理。

没有统一契约，面试时也说不清：「入口不同，安全策略是否相同？」

V22 收成五类语义（名称以代码为准）：

1. `ExecutionRequest`：这次要跑什么，**不含身份声明**。
2. `PreparedExecutionContext`：可序列化执行上下文（沿用 V16/V18，扩展来源和已消耗次数）。
3. `ExecutionPolicy`：白名单、次数、超时；必须落到 Graph/Executor。
4. SSE / Trace 事件：对外仍用 `run_start`、`tool_end`、`done`；内部可映射 `RUN_STARTED`。
5. `ExecutionResult`：终态、输出、次数、Token；未知是 `null`，不是 `0`。

## 4. V1～V21 哪些已有能力属于 Harness

已经属于 Harness（V22 直接复用）：

- V16：HTTP 预检 / 后台执行 / SSE 订阅解耦、Lease、Heartbeat、幂等 `client_request_id`
- V16：`PreparedExecutionContext`、后台重建 Runtime、权限求交
- V8：Multi-Agent Trace（`copilot_agent_runs`）
- V6/V11：ToolPolicy、治理白名单、配额预留
- Graph 内：`max_model_calls`、`max_tool_calls` 的真实拦截
- V20：对话完成后异步记忆提取（Harness 不自己提取）

被 Harness 调用、不在 Harness 类里实现：

- Intent、Skill Selector/Loader、Context Builder、Memory Gateway、ERP Tool、LangGraph

尚未统一或未实现：

- 普通 Chat 的 Graph Checkpoint 续跑
- Insight / 定时任务 / Ecosystem Skill 强行迁入 Harness
- 把 AgentRun 状态改成「等待审批」（审批仍在 Proposal 表）
- 生产环境验收

## 5. 通俗竖向流程

```mermaid
flowchart TD
    U["用户：金额最大的订单，再看相关库存"] --> FE["Copilot 前端 streamChat"]
    FE --> HTTP["HTTP 预检：锁会话、写占位"]
    HTTP --> AUTH["已验证 TenantContext，不信请求体身份"]
    AUTH --> CTX["Context Builder + Intent + Skill"]
    CTX --> PREP["PreparedExecutionContext"]
    PREP --> H["AgentHarness 盖上来源和策略"]
    H --> BG["后台：新 Session、新 Runtime"]
    BG --> POL["白名单求交，恢复已消耗次数"]
    POL --> G["LangGraph：sales_agent / inventory_agent"]
    G --> T["list_sales_orders → get_inventory"]
    T --> EV["SSE + PostgreSQL Trace"]
    EV --> DONE["SUCCEEDED 后异步 V20 提取"]
    DONE --> PL["Platform 用 request_id 关联"]
```

## 6. 修改前与修改后

```mermaid
flowchart TD
    subgraph before [修改前]
    A1["对话 SSE 有交接契约"] --> A2["评测回放自己一套结果 dict"]
    A3["治理上限"] --> A4["Multi-Agent 可能写回 settings.tool_max_calls"]
    A5["恢复 Runtime"] --> A6["model_calls 从 0 开始"]
    end
    subgraph after [修改后]
    B1["五类契约"] --> B2["对话与 Replay 都能映射"]
    B3["ExecutionPolicy 求交"] --> B4["只能更严"]
    B5["consumed_* 写回 Runtime"] --> B6["恢复不重置累计次数"]
    end
```

修改前：每个入口自己启动 Graph；评测和对话对不上；恢复可能把预算清零。  
修改后：对话 SSE 仍走 V16 后台任务；Harness 只在边界盖契约和策略。SSE 事件名不变。浏览器刷新照样只订阅，不取消后台。

## 7. 完整真实业务案例

问句：**查询 ERP 中金额最大的订单，然后查询相关商品库存并给出分析。**

确认存在的能力（不是虚构）：

| 能力 | 代码位置 |
|---|---|
| 工具 `list_sales_orders` | `app/tools/registry.py`，只读 ERP 销售订单列表 |
| 工具 `get_inventory` | 同上，只读库存 |
| Agent `sales_agent` | `app/agents/registry.py`，允许订单类工具 |
| Agent `inventory_agent` | 允许 `get_inventory` / `get_product` |
| 排名意图 | `describe_query` 把「金额最大」识别为 RANK + `total_amount` + DESC |

当前 Parallel Multi-Agent **不会**自动把销售结果里的未知 SKU 传给库存 Agent。若模型先查出订单再带真实 `sku_code` 调 `get_inventory`，这是单 Agent 多步工具循环，真实存在。不要假设库存 Agent 能「看见」销售 Agent 的内存。

Skill：AUTO 模式下「金额最大」通常 **SKIP Skill**，走报表/排名工具，而不是订单审查 Skill 的参数补全。这是已有回归：`test_auto_chat_entry_rejects_wrong_skill_and_executes_rank_tool`。

写工具：`adjust_inventory` 等不在本问句路径。Replay 评测禁止调用它们。

## 8. 实际操作与验证

开发机（`MODEL_PROVIDER=mock` 可先看协议，真实分析需要真实模型）：

1. 打开 Copilot 会话，发送上述问句。
2. 网络里应看到 `POST /api/v1/conversations/{id}/messages`，body 含 `client_request_id`。
3. SSE：`run_start` → `model_call_start` → `tool_start`（`list_sales_orders`）→ 可能再有 `get_inventory` → `done`。
4. 生成中关掉标签页，任务应继续；点取消才会停。
5. 同一 `client_request_id` 重放不应新建一轮。

只读核对：

```sql
SELECT id, status, request_id, usage
FROM copilot_agent_runs
WHERE conversation_id = :id
ORDER BY id;
```

`usage` 里可以有 `model_calls` / `tool_calls` / `execution_source`。没有 Token 时不要把空值当成 0。

自动化：

```text
cd services/copilot
uv run pytest tests/test_v22_agent_harness.py tests/test_chat_api.py tests/test_evaluations.py -q
```

```text
cd apps/copilot
npm test -- src/components/AgentExecutionPanel.test.tsx
```

---

# 第二层：核心实现

## 2.1 真实源码调用链

生产对话（会话 SSE）：

| 步 | 文件 | 函数 | 做什么 |
|---|---|---|---|
| 1 | `apps/copilot/src/api/chat.ts` | `streamChat` | 发消息 |
| 2 | `api/v1/conversations.py` | `send_conversation_message` | 转到 `chat_stream` |
| 3 | `api/v1/chat.py` | `PersistentChatService.prepare` | 锁会话、幂等、占位 |
| 4 | `services/chat_run.py` | `ensure_live_run` | Hub + Redis 租约，phase=preparing |
| 5 | `api/v1/chat.py` | `_prepare_with_intent` | Task / Intent / Skill，Harness 不自己做 |
| 6 | `execution/context.py` | `capture_prepared_context` | 可序列化契约 |
| 7 | `harness/coordinator.py` | `request_from_verified` + `stamp_prepared` | 来源、Task、策略标记 |
| 8 | `chat_run.py` | `start_persistent_run` | 生产 `create_task(_execute)` |
| 9 | `chat_run.py` | `_execute` | 新 Session、新 Runtime、`bind_runtime` |
| 10 | `persistent_chat.py` | `events` | `begin_agent_run` + `workflow.stream` |
| 11 | `graph/workflow.py` | `_agent_node` / `_tool_node` | 次数上限在这里真拦 |
| 12 | `memory/scheduler.py` | `schedule_after_completed_turn` | 成功后异步提取 |
| 13 | HTTP | `subscribe` | 与执行解耦 |

Replay Evaluation：

`evaluation_worker` → `ReplayEvaluationRunner.execute` → `case_result` 读 Fixture → `AgentHarness.wrap_replay_case` → `evaluate_case`。**不**调用 `workflow.stream`。

## 2.2 五类契约实际数据示例

**ExecutionRequest**（身份不在此对象）：

```json
{
  "request_id": "a1b2c3",
  "client_request_id": "ui-uuid-1",
  "source": "CHAT",
  "mode": "PERSISTENT_STREAM",
  "conversation_id": 18,
  "task_id": 4,
  "user_input": "查询金额最大的订单并分析库存",
  "skill_mode": "AUTO",
  "explicit_skill_key": null
}
```

客户端若再传 `tenant_id=999`，`request_from_verified` 会丢弃。租户来自 JWT + IAM 快照。

**ExecutionContext**：仍是 `PreparedExecutionContext`。Session、HTTP Client、Access Token **不进 dump**。`consumed_model_calls` 是已消耗次数，不是限额。

**ExecutionPolicy**：

```json
{
  "allowed_tools": ["list_sales_orders", "get_inventory"],
  "max_model_calls": 4,
  "max_tool_calls": 8,
  "max_execution_seconds": 120,
  "forbid_write_tools": false,
  "consumed_model_calls": 1,
  "consumed_tool_calls": 0,
  "wall_clock_enforced": true,
  "notes": {
    "graph_checkpoint_resume": "普通 Chat 无 PostgresSaver"
  }
}
```

**ExecutionEvent**：SSE 仍叫 `tool_end`。payload 增加 `trace_id`（= `request_id`）、`task_id`、`run_id`（message_id）。密钥和记忆正文会被 redact。

**ExecutionResult**：

```json
{
  "run_id": 90,
  "agent_run_id": 55,
  "status": "SUCCEEDED",
  "model_calls": 2,
  "tool_calls": 2,
  "prompt_tokens": 120,
  "completion_tokens": 40,
  "source": "CHAT",
  "invoked_runtime": true
}
```

Replay 的 `invoked_runtime` 为 false；缺 Token 时字段为 null。

## 2.3 生命周期

不新增数据库状态。用现有 `Message.status` / `AgentRun.status` / `ChatLiveRun.phase` 表达：

| 阶段 | 现有表达 |
|---|---|
| 请求已接收 / 上下文准备 | `ChatLiveRun.phase=preparing`，消息 RUNNING |
| 正在执行 | `phase=running`，AgentRun RUNNING |
| 等待补参 | `complete_without_run`，无 AgentRun |
| 完成 / 失败 / 取消 / 超时 / 中断 | Message 与 AgentRun 终态 |

谁改状态：`PersistentChatService` 与 `ConversationRepository` 条件 UPDATE。终态不能互转，避免取消与完成互相覆盖。

允许重试：失败类终态且没有已成功写工具。  
允许 Graph 续跑：**否**（`can_resume_graph()==False`）。  
重复 `client_request_id`：RUNNING 复用订阅，COMPLETED 回放答案，其它 409。

## 2.4 数据库与 ER

无新表。权威实体仍是：

```mermaid
erDiagram
    copilot_conversations ||--o{ copilot_messages : contains
    copilot_messages ||--o| copilot_agent_runs : "uq tenant+message"
    copilot_agent_runs ||--o{ copilot_agent_task_runs : subtasks
    copilot_business_tasks ||--o{ copilot_agent_runs : snapshot
    copilot_agent_evaluation_runs ||--o{ copilot_agent_evaluation_case_runs : cases
```

`AgentRun.usage` 可带 `execution_source` / `model_calls` / `tool_calls`。评测结果 dict 可带 `execution` 契约，不影响原有指标计算。

## 2.5 Redis

无新 Key。见 [v22-agent-harness.md](v22-agent-harness.md) 与 V16 租约设计。配额 Key 仍是 `copilot:quota:{tenant_id}:...`。记忆提取队列仍是 `copilot:memory-extractions:v1`。

## 2.6 V16 持久化与 Harness

Harness **不**改「SSE 断开不等于取消」。`start_persistent_run` 签名仍禁止 `bound_runtime`。后台必须重建 Runtime，再 `bind_runtime` 求交。

## 2.7 V18 Context Builder 与 Harness

Builder 仍在预检阶段装配 Envelope。Harness 不读历史、不改写 Query。记忆作为 Envelope 的个性化段注入，**不能**改 `allowed_tools`。

## 2.8 V19～V21 Memory 与 Harness

| 问题 | 答案 |
|---|---|
| 何时读长期记忆 | Context Builder `build_execution` → `load_memory_context` |
| 何时建任务上下文 | V17 Resolver 之后，V18 第二阶段 |
| 用户/租户/共享记忆 | V21 Policy；Harness 不另做授权 |
| 记忆来源 | Envelope `used_memory_ids` / `memory_source_services` |
| 完成后提取 | `schedule_after_completed_turn`，不阻塞 SSE |
| 记忆服务失败 | 返回空列表，问答继续 |
| 记忆扩大工具权限 | 禁止。提示词写明不能当 IAM/白名单 |

V19 在本仓库未单独落地，长期记忆从 V20 开始。

## 2.9 Harness 与 Platform

Copilot `/internal/platform/agent-runs` 导出 `trace_id=request_id`、`run_id=AgentRun.id`、`business_task_id`。Chat SSE 的 `run_id` 仍是 `message_id`。关联请用 `request_id`。本版不重做数据中台。

## 2.10 最值得学习的文件

1. `services/copilot/app/harness/coordinator.py` — 协调边界
2. `services/copilot/app/harness/policy.py` — 求交与预算恢复
3. `services/copilot/app/execution/context.py` — 可序列化上下文
4. `services/copilot/app/services/chat_run.py` — V16 执行器，Harness 接入点
5. `services/copilot/app/services/evaluations.py` — Replay 如何映射契约且不跑 Graph

推荐顺序：先读 `contracts.py` 五个模型 → `policy.py` → `coordinator.py` → `_execute` 里 `bind_runtime` → `wrap_replay_case`。

---

# 第三层：深入研究

## 3.1 重复执行与幂等

对话幂等键是 `client_request_id`，落在消息唯一约束上。Harness 不另做一层 ID。评测 Run 有自己的 `idempotency_key`。不能假设工具 exactly-once；写操作继续走 Proposal / nonce / 对账。

## 3.2 并发恢复与竞态

Lease 证明「我还活着」，不是互斥锁。PostgreSQL `worker_instance_id` 条件 UPDATE 才是围栏。取消与 `finish_message(COMPLETED)` 竞态时，已终态的行不会被写回 RUNNING。

## 3.3 Lease 与 Checkpoint

Lease：Worker 存活。Checkpoint：Graph 节点快照。本仓库普通 Chat **只有 Lease，没有可恢复 Checkpoint**。进程重启后 reconcile 把 RUNNING 收成 INTERRUPTED。

## 3.4 执行预算

限额分四层：单次请求治理、单次 Run 累计（`runtime.model_calls`）、Multi-Agent 共享 `shared_calls`、租户配额（Redis）。恢复时 `consumed_*` 写回 Runtime。测试环境不会把治理默认 30 秒墙钟套到全部 Chat 单测上；只有 Prepared 显式带 `max_execution_seconds` 才强制墙钟。

未强制（写在 `ExecutionPolicy.notes`）：按金额在 Graph 内中断、Checkpoint 续跑、把审批变成 AgentRun 状态。

## 3.5 Multi-Agent

子任务是同一 Graph 内的 `AgentTaskRun`，没有独立 HTTP Harness 入口。子 Agent 工具白名单仍按 AgentSpec ∩ 当前 Runtime。V22 修复：路由时 `global_call_limit` 只能收窄，共享计数从已消耗次数继续加。子任务生命周期仍随父 Run 结束。

## 3.6 有副作用工具的恢复

只读工具可安全重试。已成功的写工具默认禁止从同一用户句重试。Replay 评测不得调用 Proposal/ERP 写接口。不能把「Run 成功」理解成「下游单据 exactly-once」。

## 3.7 跨服务安全

身份只来自 IAM 校验后的 `TenantContext`。记忆、工具结果都是不可信数据。Platform 导出要内部 Key + 租户头。跨服务记忆仍要双 Token（V21）。

## 3.8 限制与后续

| 限制 | 后续 |
|---|---|
| Insight / 定时任务未进 Harness | 若要让后台 Agent 跑对话图，再包 `ExecutionRequest(source=BACKGROUND)`，且不要伪造用户会话 |
| Ecosystem Skill 独立 Runtime | 低成本可复用 `bind_runtime`，本版未改入口以免无调用者框架 |
| SSE `run_id` ≠ Platform `run_id` | 继续用 `request_id` 关联；不宜突然改前端协议 |
| 无 Graph Resume | 需要时再加 PostgresSaver，且必须处理写工具回放 |

---

## 面试题与项目化回答

**1. 什么是 Agent Harness？**  
企业 Agent 的执行控制面：验证身份、准备上下文、套策略、管生命周期、关联 Trace。它不是模型框架。我们的实现是 `AgentHarness` 加上已经存在的 V16 `chat_run`。

**2. Harness 和 LangGraph 有什么区别？**  
LangGraph 负责节点怎么循环。Harness 负责这次循环该不该开始、用哪份白名单、超时谁说了算、失败后状态落在哪。我们没有重写 Graph。

**3. 为什么需要统一执行契约？**  
对话、Skill、评测入口一旦各写各的，权限和预算会对不齐。五类契约让请求、上下文、策略、事件、结果能互相引用，并且身份不能出现在客户端 JSON 里。

**4. 如何防止 Agent 死循环？**  
模型次数在 `_agent_node` 检查 `max_model_calls`；工具次数在 `ToolExecutor`；另有空闲超时和可选墙钟超时。这些必须在真正调用处拦截，不能只写在配置文件。

**5. 如何统一管理 Agent 的生命周期？**  
复用 Message/AgentRun 状态机，不造 `harness_runs`。Harness 定义阶段映射、终态、谁允许转换。预检中的补参可以没有 AgentRun。

**6. 如何处理执行失败和断点恢复？**  
SSE 断开不取消。进程重启不能从 Graph 中间接着想，只能 INTERRUPTED 后按只读规则重试。Lease 防旧 Worker 覆盖。恢复不得把已消耗次数清零。

**7. 如何确保不同入口遵循相同安全策略？**  
所有进 Graph 的路径在重建 Runtime 后 `bind_runtime`：治理 ∩ 预检，只能更严。Replay 根本不进 Graph。请求体里的租户/权限声明无效。

**8. Harness 与评测中台、数据中台有什么关系？**  
Harness 产出可关联的 Run/事件。Platform 做集中观测和评测报表。Copilot 不把运行状态再抄一份到中台；中台用 `request_id` / `run_id` / `task_id` 拉取。评测回放走同一结果契约，但不跑真实写操作。

---

## 测试结果口径

| 项 | 口径 |
|---|---|
| `tests/test_v22_agent_harness.py` | 单元测试通过（Mock） |
| 对话 / Skill 回归 `test_chat_api` 等 | 单元/API Mock 通过 |
| Replay 契约映射 | Mock 通过；不调用写工具 |
| 前端 Agent 面板 | vitest 通过 |
| 真实模型 / 浏览器 E2E / 生产 | **BLOCKED** |
| Windows 下偶发 Redis 事件循环 / 套接字缓冲 | 环境问题，不记为本版功能验收 |

不得把上述单测写成「真实模型已验收」。
