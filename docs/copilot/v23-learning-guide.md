# V23 学习指南：Harness 执行控制与故障恢复

配套实现说明：[v23-execution-control.md](v23-execution-control.md)

贯穿场景：**用户说「查询 ERP 中金额最大的销售订单，分析相关商品库存，并给出建议」。Agent 必须在额度内查、卡住时能停、取消后后台真的停，而不是配置里写了上限、图还在空转。**

V16 见 [v16-learning-guide.md](v16-learning-guide.md)，V22 见 [v22-learning-guide.md](v22-learning-guide.md)。V23 不替代它们。

代码以当前仓库为准。确定性单测覆盖预算、循环、重试、恢复、取消、并发占用和熔断。真实 PostgreSQL 升级、真实 LLM、浏览器 E2E、生产验收仍为 BLOCKED。

---

# 第一层：必学内容

## 1. V23 解决了什么业务问题

对话 Agent 一旦开始「思考 → 调工具 → 再思考」，就会遇到企业里最常见的几类事故：

1. 模型反复查同一张订单列表，费用和时间被烧光。
2. ERP 偶尔超时，系统要么立刻放弃，要么盲目连打三次造成重复操作。
3. 用户点了停止，页面转圈停了，后台还在继续调模型和查库。
4. 服务重启后，次数统计从 0 再数，等于给失控的任务又发了一份额度。

V23 要做的不是新引擎，而是给已经在跑的 Copilot 装上**可执行的刹车**：次数、时间、循环、重试分类、取消和恢复时的额度连续性。

## 2. V22 和 V23 的关系

V22 把「怎么启动一次 Agent」收成统一契约：请求、预检上下文、策略、事件、结果。  
V23 把这份策略**真正按到调用点上**，并补上 V22 明确没做的循环检测、安全重试和熔断。

一句话：V22 是安全带的卡扣规格，V23 是安全带在急刹时真的勒住。

没有 V22 的 `ExecutionPolicy` / `bind_runtime`，限制会对不齐入口。没有 V23，普通 Chat 的 12 次模型上限仍然只出现在金额预留公式里，Graph 里拦不住。

## 3. Agent 死循环如何产生

典型 ReAct 循环：

1. 模型决定调用 `list_sales_orders`。
2. 结果回来了，模型不满意，再用**同一组业务参数**调一次。
3. 或者在两个工具之间来回：查订单 → 查库存 → 再查同一页订单。

LangGraph 的 `recursion_limit` 只能挡住「节点跳太多次」，看不懂「同一查询在空转」。工具轮数上限会停，但停得晚，而且不会告诉用户「因为重复查询」。

正常行为不能当死循环：翻页（`page` 变了）、临时故障重试、数据变了再查、用户明确说「再检查一次」（那是新的一轮用户消息，新的 Run）。

## 4. 执行预算的通俗解释

把一次任务看成一顿饭的餐券：

- **硬票**：模型调用次数、工具调用次数、图步数、委派次数、重试次数、任务截止时间。没票就不能再点菜。
- **软账本**：Token 和费用。厨师（模型供应商）没给小票时，不能假装吃了 0 卡路里，也不能按估算直接赶人走。

并行几个专业 Agent 等于几个人共用一张餐券。谁先伸手谁扣一张，不能两个人同时花同一张。

## 5. 超时、重试、熔断、恢复的区别

| | 回答的问题 | 本项目怎么用 |
|---|---|---|
| 超时 | 这次还要不要继续等？ | Run 截止 > 单次模型/工具/HTTP |
| 重试 | 这次失败能不能再打一次？ | 只读临时故障可以；写操作、权限、取消不行 |
| 熔断 | 下游是不是已经连续挂了？ | 进程内 LLM 连续 5xx/超时后暂停 |
| 恢复 | 进程挂了之后能不能接着跑？ | 次数从 usage 读回来；Graph 节点仍不能续跑 |

审批等待时间**不是**模型运行时间。用户在等领导点同意时，不应当成 Agent 超时。

## 6. 任务取消的实际含义

取消 = 停止后续调度，**不是**回滚已经创建的订单或库存。

已经打到 ERP 且结果未知的请求，本地协程取消后远端不一定停。系统只能：不再发新请求、记下未知、走查询或人工确认。

前端点停止必须打 `POST .../cancel`。只 abort SSE 不会停后台，这是 V16 就定下的。

## 7. 通俗竖向流程

```mermaid
flowchart TD
    U["用户：最大金额订单，再看库存给建议"] --> FE["Copilot 对话页"]
    FE --> PREP["预检：验身份、写占位任务"]
    PREP --> TICKET["给这次任务发餐券：次数和时间"]
    TICKET --> THINK["模型思考"]
    THINK --> CHECK{"还剩次数和时间吗？有没有点停止？"}
    CHECK -->|没有| STOP["说明原因并保存已查到的证据"]
    CHECK -->|有| TOOL["查询 ERP 订单或库存"]
    TOOL --> LOOP{"是不是同一查询在空转？"}
    LOOP -->|是| STOP
    LOOP -->|否| THINK
    STOP --> UI["运行详情显示已用次数和停止原因"]
```

## 8. 修改前与修改后

```mermaid
flowchart TD
    subgraph before [修改前]
    A1["普通对话没有模型次数硬限制"] --> A2["靠工具轮数和 recursion_limit 碰运气停"]
    A3["工具超时交回模型再想"] --> A4["写操作超时也可能被再打一次"]
    A5["取消只在下一节点看一眼"] --> A6["补偿可能把已取消标成中断"]
    end
    subgraph after [修改后]
    B1["12 次模型上限真正进 Graph"] --> B2["相同工具参数第三次直接停"]
    B3["只读临时故障退避重试"] --> B4["草稿/MCP 超时不重试"]
    B5["模型流式输出中也看取消"] --> B6["重启后仍遵守已记录的取消"]
    end
```

修改前：限制写在配置和金额预留里，循环靠轮数耗尽。  
修改后：每次模型/工具调用前检查共享预算、截止时间和循环指纹；失败写入 `usage`，补偿不再把用户取消误判成 Worker 丢失。

## 9. 实际业务操作与验证

问句：**查询 ERP 中金额最大的销售订单，分析相关商品库存，并给出建议。**

真实工具：`list_sales_orders`、`get_inventory`。不要假设库存 Agent 自动看见销售 Agent 的内存。

开发机（`MODEL_PROVIDER=mock` 只能看协议）：

1. 发上述问句，SSE 应有 `model_call_start` / `tool_start`。
2. 运行详情应出现 `模型 n/12`、`工具 n/8`。
3. 生成中点停止：随后不应再出现新的 `model_call_start` / `tool_start`。
4. 关掉标签页：任务应继续，截止时间不应因 SSE 重连而重置。

只读核对：

```sql
SELECT id, status, error_code, interrupt_reason, usage
FROM copilot_agent_runs
WHERE conversation_id = :id
ORDER BY id;
```

`usage.stop_reason` 可能是 `BUDGET_EXCEEDED` / `LOOP_DETECTED` / `CANCELLED` 等。没有 Token 时 `tokens_source` 为 `UNKNOWN`，不要把空值当成 0。

自动化：

```text
cd services/copilot
uv run pytest tests/test_v23_execution_control.py tests/test_v22_agent_harness.py tests/test_tools.py tests/test_multi_agent.py -q
```

```text
cd apps/copilot
npm test -- src/components/AgentExecutionPanel.test.tsx
```

---

# 第二层：核心实现

## 2.1 真实源码调用链

生产对话（会话 SSE）在 V22 链上多了控制点：

| 步 | 文件 | 函数 | 限制在这里执行 |
|---|---|---|---|
| 1–9 | 同 V22 | 预检、`bind_runtime` | 策略求交、默认 12 次模型上限、挂上 `ExecutionControl` |
| 10 | `persistent_chat.py` | `events` | `begin_agent_run`；失败时把 usage 一并落库 |
| 11 | `graph/workflow.py` | `_agent_node` | 取消、截止、熔断、模型次数、图步数、只读重试、流中取消 |
| 12 | `tools/executor.py` | `execute` | 循环预览、工具次数、只读重试、写操作不重试 |
| 13 | `graph/multi_agent.py` | `_run_specialist` | 委派次数；子 Agent 共用父预算 |
| 14 | `chat_run.py` | `owned_heartbeat` | 把累计预算写入 `AgentRun.usage` |
| 15 | `chat_reconcile.py` | `settle_running_message` | 已取消则 CANCELLED，不是 INTERRUPTED |

Replay Evaluation 仍不进 Graph。

## 2.2 限制落地位置

| 限制 | 硬/软 | 位置 |
|---|---|---|
| `max_model_calls` | 硬 | `_agent_node` + 共享 `ExecutionBudget` |
| `max_tool_calls` | 硬 | `ToolExecutor` 本地 + 共享预算 |
| `max_graph_steps` | 硬 | 每次模型/工具前 `consume_graph_step`；`GraphRecursionError` → 42974 |
| `max_execution_seconds` | 硬（非 test 或 Prepared 显式） | 墙钟 `deadline_at` + `chat_run` 空闲超时 |
| `max_retry_attempts` | 硬 | `RetryPolicy.run` 额外次数 |
| `max_agent_delegations` | 硬 | 启动子 Agent 前 |
| Token / 费用 | 软 / 事后 | Provider usage 结算；入口配额仍管金额 |
| 循环 | 硬 | 工具调用前预览、调用后观察 |
| 单次模型/工具超时 | 硬 | `min(配置, Run 剩余时间)` |
| 审批 TTL | 已有 | Proposal / confirmation，不计入模型墙钟 |

逻辑 Tool Call：模型发起的一次工具。  
实际尝试：含重试的每一次下游请求。逻辑调用扣 1 次工具预算；额外重试扣 `retry_attempts`。失败的逻辑调用**不退回**工具次数。

## 2.3 模型及工具如何统计消耗

1. 调用前同步 `consume_*`（asyncio 单线程下对并行子 Agent 原子）。
2. 模型返回后按 `model_call_id` 幂等结算 Token；重复 ID 不二次累加。
3. 未知 usage 保持 `null`，`tokens_source=UNKNOWN`。
4. 心跳每约 10 秒把快照写入 `AgentRun.usage`，带 `worker_instance_id` 围栏。
5. 成功/失败终态再次写入，避免只在成功时才有次数。

## 2.4 数据库实际保存哪些数据

无新表。复用：

- `copilot_agent_runs.usage`：累计预算、循环指纹、截止时间、终止原因
- `copilot_messages.status`：CANCELLED / TIMED_OUT / FAILED
- `copilot_agent_runs.interrupt_reason`：`cancel_requested` / `user_cancel` / `worker_lost`
- `copilot_model_calls`：逐次模型 usage（V9 已有）

```mermaid
erDiagram
    copilot_messages ||--|| copilot_agent_runs : "tenant+message"
    copilot_agent_runs ||--o{ copilot_agent_task_runs : "parent"
    copilot_agent_runs ||--o{ copilot_model_calls : "run"
    copilot_agent_runs {
        jsonb usage "预算权威数据"
        string interrupt_reason
        string worker_instance_id
        timestamptz lease_until
    }
```

## 2.5 Redis

无新增。继续只用 V16：

| Key | 类型 | TTL | 用途 |
|---|---|---|---|
| `copilot:chat-lease:{tenant}:{message}` | STRING | `chat_lease_seconds` | Worker 租约 |
| `copilot:chat-events:{tenant}:{message}` | STREAM | 与租约同级 | SSE 回放 |
| `copilot:chat-cancel:{tenant}:{message}` | STRING | 短 TTL | 在线取消旗标 |

取消权威在 PostgreSQL。Redis 不可用时：本进程 `live.cancel` 仍有效；跨进程旗标可能丢，补偿读 `interrupt_reason`。

## 2.6 运行状态和错误码

| stop_reason | code | 用户含义 |
|---|---|---|
| BUDGET_EXCEEDED | 42978 / 42972 / 42974 / 42975 / 42976 / 42979 | 额度用完 |
| LOOP_DETECTED | 42980 | 重复查询没有新进展 |
| RUN_TIMEOUT | 50482 | 整轮任务时间到 |
| MODEL_TIMEOUT | 50460–50462 | 模型超时 |
| TOOL_TIMEOUT | 50472 / 50470 / 50474 | 工具超时 |
| RETRY_EXHAUSTED | 42983 | 临时故障重试用尽 |
| CIRCUIT_OPEN | 50384 | 模型服务连续失败，暂时不打 |
| CANCELLED | 49900 | 已取消 |
| RECOVERY_BLOCKED | 40986 | 截止已过，不能安全恢复 |

前端运行详情把这些译成中文，不展示堆栈。

## 2.7 V16 恢复机制如何与 V23 协作

仍然有效：Lease、Heartbeat、SSE Replay、Worker 围栏、HTTP 与执行解耦。

V23 补上：

1. 心跳写入预算，失败终态也写 usage。
2. `restore_execution_from_usage` 把累计次数和循环指纹读回 Runtime。
3. 补偿时若 `interrupt_reason=cancel_requested` 或 Redis 取消旗标在，写成 CANCELLED。
4. **不会**把 SSE 重放当成 Agent 重跑。
5. **不会**默认从头执行整个任务。普通 Chat 仍无 PostgresSaver。

外部调用结果未知：只读可按分类重试；写操作（Proposal / MCP）超时进入「未知」，不重试。不能声称 exactly-once。

## 2.8 真实输入、输出及 Trace 示例

模型第三次要调同一查询时，工具前拦截：

```json
{
  "event": "error",
  "data": {
    "code": 42980,
    "message": "检测到重复查询且没有新进展，已停止以免空转。",
    "stop_reason": "LOOP_DETECTED",
    "run_id": 90,
    "trace_id": "req-1"
  }
}
```

`usage.loop.last_kind` 可能是 `identical_tool` / `periodic_cycle` / `no_progress`。工具摘要已去掉 request_id。

## 2.9 最值得学习的文件

1. `services/copilot/app/harness/control.py` — 一次 Run 的控制器，父/子 Agent 必须共享。
2. `services/copilot/app/harness/budget.py` — 同步占用额度、幂等结算 Token。
3. `services/copilot/app/graph/workflow.py` — 模型调用前真正刹车。
4. `services/copilot/app/tools/executor.py` — 循环预览、只读重试、写操作不重试。
5. `services/copilot/app/harness/retry.py` — 什么能重试、什么不能。

推荐阅读顺序：`errors.py` 终止原因 → `budget.py` → `loop.py` → `retry.py` → `control.py` → `_agent_node` / `execute` → `chat_run` 心跳写 usage。

第一轮不必读完所有 diff。`circuit.py` 是最小切片；`multi_agent.py` 委派共享预算可以第二轮再看。

---

# 第三层：深入研究

## 3.1 Multi-Agent 共享预算并发控制

专业 Agent 各自有 `max_model_calls=2` 的局部上限，但 `ExecutionBudget` 是父对象。  
`consume_model_call` 在两次 `await` 之间同步完成，asyncio 下不会出现「两人都看到剩余 1 次」。  
子 Agent `tools.calls` 仍从 0 计数，用于展示；共享真相在 `budget.consumed` 和 `shared_calls`。

## 3.2 资源预留及结算

次数：调用前占用，失败不退。  
Token：调用后按 `model_call_id` 结算；没有预估预留，因为当前适配器给不出可靠预估。  
金额：仍在 `reserve_chat_quota`，Graph 内不按元中断（`ExecutionPolicy.notes`）。

## 3.3 服务崩溃后的预算一致性

权威在 PostgreSQL usage。内存计数只服务当前 Worker。  
崩溃后 Chat **不能**从节点续跑，所以「恢复预算」主要用于：终态展示、若将来加 Checkpoint 时不要从 0 开始、单测证明 restore API。  
外部模型若已发出但进程已死：结果未知，不自动当成功，也不把 Token 写成 0。

## 3.4 工具操作结果未知

只读 GET 超时：可重试（幂等）。  
`propose_action` / MCP：超时视为未知，最多一次，提示去查询确认。幂等键跟 `source_message_id + call.id` 走，重试不得换新键。  
不能把「网络超时」理解成「一定没写成功」。

## 3.5 重试风暴和重试放大

本版约定：**HTTP Client 和模型 SDK 不重试，只有 Harness 重试。**  
若将来在 httpx 打开 RetryTransport，必须把 `RetryPolicy.max_attempts` 降为 0，否则 3×3=9。  
429 可重试，但不计入熔断（避免一个租户限流关掉全站模型）。

## 3.6 死循环检测的误判

指纹去掉 `request_id` / `timestamp` / `nonce`。分页字段保留。  
相同工具不同 `page` 不是循环。  
临时故障重试走 RetryPolicy，不记入无进展。  
阈值 3 次相同调用偏保守，可能挡住「连查三次确认」；需要时再加「用户要求复查」的显式标记，而不是放宽指纹。

本版**不允许**无限重新规划：`max_replan=0`，命中循环即停。

## 3.7 Lease 过期与旧 Worker 写入

心跳和 `finish_agent_run` 仍要求 `worker_instance_id` 匹配。失权后 `live.cancel.set()`。  
旧执行者不能把已取消/已完成的 Run 写回 RUNNING。

## 3.8 取消与完成之间的竞态

`finish_message` / `finish_agent_run` 只更新仍为 RUNNING 的行。  
模型已经吐完答案并写入 COMPLETED 时，迟到的取消保持完成态。  
取消发生在最后一次工具前：抛 49900，保存已有 Evidence。

## 3.9 现有方案的局限及扩展方向

| 局限 | 后续 |
|---|---|
| Chat 无 Graph Checkpoint | V24 若做续跑，必须先处理写工具回放 |
| 熔断仅当前进程 | 需要时再加 Redis，按供应商而不是租户 |
| Token 非硬限制 | 有稳定 usage 后再考虑调用前预估 |
| 协同取消 | 模型流中可停调度，不能保证远端 HTTP 中止 |
| Insight / 定时任务未进控制面 | 与 V22 相同，不要假装已经套上 |

V24 计划处理 Harness 的 Trace、评测回归和 Platform 治理闭环，而不是再造调度平台。

---

## 面试题与项目化回答

**1. 如何防止 ReAct Agent 死循环？**  
需要这个能力，是因为模型会把「再查一次」当成思考。业务上就是反复拉同一页金额最大订单。本项目用工具指纹（工具名 + 去掉噪声后的参数）检测相同调用和 A→B→A→B，第三次拦住；并保留 LangGraph `recursion_limit` 和工具轮数。解决了空转烧钱。局限：阈值可能误伤「连查确认」，且不自动重新规划。

**2. 如何限制 Agent 的 Token、成本和工具调用？**  
企业要防止一次对话打爆预算。场景：分析最大订单时模型连问十几轮。次数和时间是硬限制，落在 `_agent_node` / `ToolExecutor`。Token 只在供应商返回真实 usage 后记账，未知保持 null。费用仍在入口配额预留。解决了「配置写了 12 次但 Graph 不拦」。局限：Token 不是硬中断。

**3. Multi-Agent 如何共享执行预算？**  
销售和库存 Agent 可能并行查库。父任务一张总餐券，子任务可以有更严的局部上限。实现是同一个 `ExecutionBudget` 对象，同步占用。子 Agent 不能突破父级，并行不会双花同一张。局限：子 `tools.calls` 展示从 0 计，看总量要看 usage。

**4. Agent 如何设计分层超时？**  
整轮任务有截止时间，单次模型/工具/HTTP 再取剩余时间的较小值。审批等待不和模型运行混用。场景：库存接口卡住 30 秒时，不应再让模型空等 45 秒总超时才用含糊的 502。本项目把 Multi-Agent 总超时映射为 50482。局限：取消本地等待后远端仍可能完成。

**5. 什么错误可以重试，什么错误不能重试？**  
可重试：连接失败、读超时、限流、5xx。不可重试：参数错误、权限、跨租户、预算耗尽、取消、循环、非幂等写、结果未知的写。401 走已有认证刷新，Harness 不自己登录。写操作超时一次都不多打。

**6. 超时、重试、熔断和降级有什么区别？**  
超时是「这次不等了」。重试是「这次再试一下」。熔断是「下游连续挂了，先别打，保护自己和其他租户」。降级是「没有模型也给一个保底回答」（本版不做新的降级文案，失败就明确失败）。4xx 业务错误不计入熔断。

**7. Agent 恢复时如何避免重复执行和预算重置？**  
SSE 重连只补事件，不重跑 Graph。进程重启仍不能从节点续跑，但 usage 里的次数不会丢，补偿也不会把取消改成中断。已成功的写工具禁止当新消息乱重试。局限：没有 Checkpoint 时，恢复等于结束本 Run，用户重试是新消息、新预算。

**8. 用户取消 Agent 任务后，如何保证后台正确停止？**  
停止按钮同时 abort SSE 和调用 cancel API。服务端写 Redis 旗标、`live.cancel`、`interrupt_reason=cancel_requested`。模型流的每个 delta 和每个工具前检查。父任务取消后子 Agent 用同一 `disconnected`。重启后补偿读取消记录。不能回滚已经提交的业务单据。

---

## 测试结果口径

| 项 | 口径 |
|---|---|
| `tests/test_v23_execution_control.py` | 单元 / Mock 通过：正常执行、循环、重试、预算、工具超时、恢复、取消、并发预算、写操作不重试、熔断 |
| `tests/test_v22_agent_harness.py` | 回归通过 |
| `tests/test_tools.py` `test_multi_agent.py` `test_chat_run_lifecycle.py` `test_v16_execution_reliability.py` `test_chat_api.py` | Mock 回归通过 |
| 前端 `AgentExecutionPanel.test.tsx` | vitest 通过 |
| 服务重启 Graph 续跑 | **未实现**（`can_resume_graph() is False`），只验证 usage 恢复 API |
| 真实模型 / 浏览器 E2E / 生产 | **BLOCKED** |

不得把上述单测写成「真实模型已验收」。
