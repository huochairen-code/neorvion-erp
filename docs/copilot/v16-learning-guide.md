# V16 Final：企业级 Agent 持久化执行与可靠性

配套实现说明：[v16-execution-reliability.md](v16-execution-reliability.md)  
问题记录：[questions/0012-execution-context-memory-architecture.md](questions/0012-execution-context-memory-architecture.md)

本文按一条真实问题把架构讲完。不要按「第几天学哪一章」拆开读。

贯穿场景：**用户发送「查询 ERP 数据，哪个销售订单金额最大？」**

专题附录：[V16 持久化执行机制与任务恢复深入理解](#v16-持久化执行机制与任务恢复深入理解)（会话隔离、Checkpointer、SSE 断线、三种恢复能力）。

代码以当前仓库为准。V16 主体提交 `56f4223`（42 文件）。**最终验收与三层学习以 [v16-execution-reliability.md](v16-execution-reliability.md) 为准**（2026-12-15）。本文保留「哪个销售订单金额最大」调试向导与持久化恢复附录，不覆盖那份验收记录。

---

## 能力审查（按源码，不按类名）

| 能力 | 状态 | 依据 |
|---|---|---|
| HTTP 预检与后台执行解耦 | 已实现且已验证（单测） | `start_persistent_run` 无 `bound_runtime`；生产 `create_task(_execute)` |
| PreparedExecutionContext | 已实现且已验证 | `execution/context.py`；Token 不进 dump |
| RoutingPlan 随 Intent 交接 | 已实现但未验证（真模型） | 在 `intent_resolution.model_dump()` 内，无独立字段 |
| 后台重建 Runtime + Skill 按 ID 重载 | 已实现但未验证（真 PG 终态） | `reload_prepared_skill`；Postgres 集成常 skip |
| 独立后台 Session | 已实现且已验证（单测/源码） | `open_run_session` |
| 请求幂等 `client_request_id` | 已实现且已验证 | 唯一约束 + `prepare` 回放/409 |
| 同会话单活跃 | 已实现且已验证 | `40980`；Knowledge `40970` |
| Redis Lease + 独立心跳 | 已实现且已验证（真实 Redis CAS） | `touch_lease` Lua；`probe_lease` |
| 旧 Worker 覆盖租约 | 已实现且已验证 | CAS：外 worker 的 JSON 不会被 SET 掉 |
| Redis 故障误杀 RUNNING | 已实现且已验证（单测） | `unavailable` 不当成 dead |
| SSE 路由与快照游标 | 已实现但未验证（浏览器） | `subscribe_conversation_message`；`restoreSubscribeAfter` |
| 取消 ≠ 断开订阅 | 已实现且已验证 | `test_sse_unsubscribe_does_not_cancel_live_run` |
| 副作用安全重试 | 已实现且已验证 | `_can_retry` 白名单读工具 |
| 历史 tool 时效标记 | 已实现且已验证 | `historical_observation` |
| Knowledge cutoff / 幂等 | 已实现且已验证 | `test_v16_chat_session.py` |
| Graph 进程重启后续跑 | **未实现** | 普通 Chat 无 PostgresSaver |
| Business Task / Query Rewrite / 长期记忆 | **不属于 V16** | Task 见 [v17-business-task-memory.md](v17-business-task-memory.md)；Query Rewrite/长期记忆仍是后续 |
| 多 Worker 真进程竞争 | **未验证** | 无双进程 E2E |
| 真 LLM + ERP 本轮联调 | **BLOCKED** | 见文末 |
| `COPILOT_TEST_DATABASE_URL` PG 集成 | **BLOCKED** | 未配置 `_test` 库 |

---

# 第一层：必学

## V16 解决什么问题

企业里 Agent 不是「一次 HTTP 里把模型跑完」。用户问「哪个销售订单金额最大？」时：

1. 浏览器可能刷新、断网、Token 过期。
2. 预检（选不选 Skill、要不要补参）和真正调 ERP 工具不在同一阶段。
3. 进程可能被重启；另一个 Worker 可能同时看到这条 RUNNING 消息。

V16 把这件事收成一句话：**预检确认的输入变成可序列化契约，后台用自己的数据库 Session 重建执行环境；存活靠租约和心跳证明，权威状态在 PostgreSQL。**

它不负责「记住用户喜欢人民币」，也不负责「进程死了从半截 Graph 接着跑」。

## 修改前会怎样

还是这句话「哪个销售订单金额最大？」：

- 测试环境把 HTTP 上的 Runtime 传给后台，看起来选对了排名工具。
- 生产环境后台 `AgentRuntime()` 是空的，可能丢掉工具白名单或补参后的任务文本。
- SkillRun 对象还绑在已关闭的 HTTP Session 上，库里一直 RUNNING。
- 刷新页面用服务端「已经发到第 40 号事件」当游标，前缀对不上。
- GET `/events` 一度绑错函数，浏览器根本进不了真正的订阅。

## 修改后怎么走（通俗）

先记住三个词：

- **Runtime（运行时）**：这一轮 Agent 在 Python 内存里的工作台。上面有「当前任务文本」「能用哪些工具」。HTTP 结束它就消失，所以不能把它当快递箱子传给后台。
- **Lease（租约）**：Redis 里一张「我还活着」的条子，90 秒过期。它不是互斥锁，不能单靠它禁止别人进入。
- **Heartbeat（心跳）**：独立协程每约 10 秒续租约、写 PostgreSQL `heartbeat_at`。不能把心跳挂在「模型有没有吐 token」上。
- **Fencing（围栏）**：过期的执行者回来时，条件 UPDATE 对不上 `worker_instance_id` 就写不进去。
- **Snapshot（快照）**：隔几秒把已生成的答案前缀和对应事件序号写入消息行，供刷新恢复。
- **Replay（回放）**：重连时按序号把 Redis Stream 里还在的事件再发一遍。缺口就说缺口，不装连续。

```mermaid
flowchart TD
    U["用户：哪个销售订单金额最大？"] --> FE["Copilot 前端 streamChat"]
    FE --> HTTP["HTTP：锁会话、写用户+助手占位、预检"]
    HTTP --> CTX["生成 PreparedExecutionContext"]
    CTX --> BG["后台 Task：新 Session、新 Runtime"]
    BG --> RUN["创建 AgentRun，调排名工具"]
    RUN --> HB["并行：心跳续租约"]
    RUN --> SSE["并行：SSE 推给浏览器"]
    RUN --> PG["PostgreSQL 终态"]
```

```mermaid
flowchart TD
    subgraph before [V16 之前]
    A1["预检写在 HTTP Runtime"] --> A2{"测试?"}
    A2 -->|是| A3["传 bound_runtime"]
    A2 -->|否| A4["后台空 Runtime"]
    A4 --> A5["任务/白名单丢失"]
    end
    subgraph after [V16 之后]
    B1["预检"] --> B2["可序列化契约"]
    B2 --> B3["后台重建并与当前权限求交"]
    B3 --> B4["同一后台 Session 写终态"]
    end
```

## 三个地方各记什么

| 位置 | 记什么 | 进程重启后 |
|---|---|---|
| Python 内存 Hub | 本进程正在跑的 `ChatLiveRun`、SSE 等待队列 | **没了** |
| Redis | 租约、近期事件、取消旗标 | 按 TTL **过期** |
| PostgreSQL | 消息、AgentRun、工具、答案快照、终态 | **还在，这是权威** |

所以：刷新页面可以靠库里的快照和 Redis 回放把**已产生的字**找回来。进程杀掉再启动，**不会**从 LangGraph 中间节点接着想。那叫 Checkpoint 恢复，普通 Chat **没有**。

## 断网 / 刷新 / 取消 / 重启分别发生什么

还是同一句「哪个销售订单金额最大？」已经开始生成：

| 动作 | 执行还在跑吗 | 用户看到什么 |
|---|---|---|
| 短暂断网 | 是（后台 Task） | 自动重连，按 `after` 补事件 |
| F5 | 是 | URL `/chat/:id` → 详情里的 content + `snapshot_event_seq` 再订 SSE |
| 点取消 | 合作式停下，消息 CANCELLED | 不是关页面 |
| 关 SSE | **不**取消 Agent | 只结束订阅 |
| Copilot 进程重启 | Graph **中断**，不会续跑 | reconcile 把 RUNNING 收成 INTERRUPTED，允许安全重试 |
| Token 过期 | 前端同一 `client_request_id` 重放 | 命中同一助手，不新建一轮 |

前端次数用尽进入 `RECONNECT_FAILED`，文案是连接失败，不是永久 Loading。

## 亲手跑一遍（开发机）

1. 打开 Copilot 会话，发送：**查询 ERP 数据，哪个销售订单金额最大？**
2. 看网络：`POST /api/v1/conversations/{id}/messages`，body 含 `client_request_id`。
3. 生成中 F5，URL 应是 `/chat/{id}`，草稿应是已落库前缀。
4. 点取消，再发同一句话（新的 `client_request_id`）。

只读核对（把 ID 换成你的）：

```sql
SELECT id, role, status, left(content,80), client_request_id, snapshot_event_seq
FROM copilot_messages WHERE conversation_id = :id ORDER BY id;
SELECT id, status, worker_instance_id, heartbeat_at, lease_until, event_seq
FROM copilot_agent_runs WHERE message_id = :assistant_id;
```

```text
GET copilot:chat-lease:{tenant_id}:{message_id}
XRANGE copilot:chat-events:{tenant_id}:{message_id} - +
GET copilot:chat-cancel:{tenant_id}:{message_id}
```

---

# 第二层：核心实现

## 调用链（「金额最大」走 AUTO）

生产路径里，HTTP 协程和后台 Task **并行**：一边 `subscribe()`，一边 `_execute()`。

| 步 | 调用者 | 文件 | 方法 | 输入 | 输出 | 下一步 |
|---|---|---|---|---|---|---|
| 1 | 浏览器 | `apps/copilot/src/api/chat.ts` | `streamChat` | 会话 id、这句话、`clientRequestId` | SSE | HTTP |
| 2 | FastAPI | `api/v1/conversations.py` | `send_conversation_message` | body | 转 `chat_stream` | 预检 |
| 3 | `chat_stream` | `api/v1/chat.py` | `PersistentChatService.prepare` | 会话、幂等键 | 用户行 + RUNNING 助手 | Hub |
| 4 | 同上 | `chat_run.py` | `ensure_live_run` | message_id | Hub + Redis 租约 `phase=preparing` | Intent/Skill |
| 5 | 同上 | `chat.py` | `_prepare_with_intent` | 用户原文、最近历史 | 可能 Pending；AUTO 排名应走报表工具而不是订单审查 | 契约 |
| 6 | 同上 | `execution/context.py` | `capture_prepared_context` | Runtime、Skill 会话、Intent | `PreparedExecutionContext` | 后台 |
| 7 | 同上 | `chat_run.py` | `start_persistent_run` | 契约 | `create_task(_execute)` | 并行订阅 |
| 8 | 后台 Task | `chat_run.py` | `_execute` | 新 Session | 新 Runtime + 求交 + `reload_prepared_skill` | Graph |
| 9 | 后台 | `persistent_chat.py` | `events` | turn, runtime | `begin_agent_run` 后 `workflow.stream` | 心跳/SSE |
| 10 | 并行 Task | `owned_heartbeat` | 每 ≥1s | PG 心跳 + CAS 续租 | 丢所有权则 `cancel` | — |
| 11 | Graph 事件 | `save_answer_snapshot` | 约每 2–10s | content + seq | 消息快照 | F5 |
| 12 | HTTP | `subscribe` | after=0 | Hub log / Redis | SSE 帧 | 前端 |
| 13 | 结束 | `finish_message` + `finish_agent_run` | 条件 UPDATE | COMPLETED 等 | 权威终态 | — |

若预检认为缺参数：`complete_without_run`，**不创建 AgentRun**，直接 COMPLETED。排名问题一般不走这条。

Intent 的 `routing_plan` 在 `intent_resolution` JSON 里带过后台，后台 `skip_intent=True` **不再重跑**理解层，只 `apply_resolution_to_runtime` 和求交。

## 只精读这 5 个文件

| 顺序 | 文件 | 为什么 |
|---|---|---|
| 1 | `services/copilot/app/execution/context.py` | 契约长什么样，工具白名单如何求交 |
| 2 | `services/copilot/app/api/v1/chat.py` 的 `chat_stream` | HTTP 预检如何交给后台 |
| 3 | `services/copilot/app/services/chat_run.py` | Hub、租约、心跳、SSE、`_execute` |
| 4 | `services/copilot/app/services/persistent_chat.py` | 幂等、无 Run 完成、AgentRun、快照、历史 |
| 5 | `services/copilot/app/execution/reload.py` | 后台按 ID 重载 Skill，重新鉴权 |

选读：`chat_reconcile.py`、`history_context.py`、`CopilotPage.tsx`、Knowledge `services/chat.py`。

## PreparedExecutionContext 传了什么、没传什么

传：tenant/user/conversation/message、`original_message`、`effective_task`、Skill 主键与 run id、`allowed_tools`、预算、`preflight_events`、`intent_resolution`（含 RoutingPlan）、`history_cutoff_message_id`、`execution_generation`。

不传：Access Token、AsyncSession、ORM 实例、HTTP Request。Token 在 `_runtime_from_auth` 里用**当前** `auth.access_token` 重建。

`allowed_tools` 只能和当前治理做交集，不能授权新工具。

## 数据库（只列这一问会碰到的表）

```mermaid
erDiagram
    copilot_conversations ||--o{ copilot_messages : has
    copilot_messages ||--o| copilot_agent_runs : "uq tenant+message"
    copilot_messages ||--o{ copilot_tool_runs : tools
    copilot_messages ||--o{ copilot_evidences : evidence
    copilot_messages ||--o{ copilot_skill_runs : skill
    copilot_agent_runs ||--o{ copilot_agent_task_runs : tasks
    copilot_conversations ||--o| copilot_intent_contexts : intent_slot
    copilot_conversations ||--o{ copilot_pending_skill_invocations : pending
```

| 表 | 主键 | 本问关键字段 | 约束 |
|---|---|---|---|
| `copilot_conversations` | id | tenant_id, user_id | 会话 owner 复合唯一 |
| `copilot_messages` | id | status, client_request_id, retry_of_message_id, snapshot_event_seq, protocol_data | 幂等 `(tenant, conversation, client_request_id, role)`；retry FK |
| `copilot_agent_runs` | id | worker_instance_id, heartbeat_at, lease_until, event_seq | 一消息一行 `uq_copilot_agent_run_message` |
| `copilot_tool_runs` | id | tool_name, status | 复合 FK 到同一会话的消息 |
| `copilot_skill_runs` | id | skill_id, status, input_snapshot | 预检创建，后台按 id 重载 |
| `copilot_evidences` | id | source_type | 历史失权 Knowledge 用 |

消息状态：`RUNNING COMPLETED FAILED CANCELLED INTERRUPTED TIMED_OUT`。  
**没有** `PREPARING`。preparing 只是 `ChatLiveRun.phase`。

AgentRun 另有 `SUCCEEDED` / `DEGRADED`。不要和消息枚举混用。

事务边界：

1. HTTP `prepare`：短事务，commit 后释放行锁。
2. 后台 `begin_agent_run`：单独 commit，此时才有 Run。
3. 每个 tool/evidence 事件 commit 一次（失败可查到半截工具，而不是整轮消失）。
4. 终态：`finish_message WHERE status=RUNNING`，`finish_agent_run` 还要求 `worker_instance_id` 匹配。

## Redis

默认 URL：`workflow_redis_url=redis://127.0.0.1:6379/0`。心跳 10s，租约 90s（代码 `max(30, chat_lease_seconds)`）。

| Key | 类型 | Value | TTL | 谁写 | 何时删 |
|---|---|---|---|---|---|
| `copilot:chat-lease:{tenant}:{message}` | STRING | JSON：instance_id, request_id, seq, agent_run_id, execution_generation, phase, heartbeat_at | 90s | `touch_lease` CAS | TTL；无主动 DEL |
| `copilot:chat-events:{tenant}:{message}` | STREAM | seq / event / data | 90s×20 | `XADD` maxlen≈2000 | TTL 或裁剪 |
| `copilot:chat-cancel:{tenant}:{message}` | STRING | `"1"` | 90s×20 | 用户取消 | TTL |

示例：租户 7、助手消息 90 → `copilot:chat-lease:7:90`。

续约：Lua 仅当 Key 不存在或 JSON 含当前 `"instance_id": "<WORKER>"` 才 SET。别人的租约返回 0，心跳协程 `cancel`。

Redis 挂了：

- 续约函数返回 True（改信 PostgreSQL `lease_until` / Hub）。
- `probe_lease` = `unavailable`，补偿**不会**把任务当死。
- 事件回放失败则只靠进程内 Hub 和库快照。
- 权威仍是 PostgreSQL。Redis 不能单独证明「已经完成」。

## 幂等与取消（核心代码）

同一句「金额最大」、同一 `client_request_id`：

- RUNNING → 当重连，不新开执行。
- COMPLETED → 回放正文。
- 其他终态 → 40982，必须换新 id。
- 内容冲突走 IntegrityError → 40981。

用户点重试：新 id + `retry_of_message_id`。历史 `before_id=原助手 id` 写入 `history_cutoff_message_id`。若已有非白名单工具 SUCCEEDED，拒绝。

取消：`POST .../cancel` → Redis 旗标 + `live.cancel`。执行者还活着只返回 `CANCEL_REQUESTED`；已失活才直接写 CANCELLED。

## 断点顺序（4 个就够）

对「哪个销售订单金额最大？」：

1. `chat.py` `capture_prepared_context`：看 `effective_task`、`allowed_tools`、`intent_resolution.routing_plan`（若 V15 启用）。
2. `chat_run.py` `start_persistent_run`：确认走 `create_task`。再在 `_execute` 里下断点，否则 Step Over 看不到 Graph。
3. `persistent_chat.py` `begin_agent_run`：此时库里才有 `copilot_agent_runs`。
4. `touch_lease`：看 CAS 返回值；用另一个 Redis 值伪造 `other-worker` 可验证拒写。

开发机打断点会暂停心跳。Hub 仍认为活着；生产没有 Hub 就会按租约超时。不要用开发断点证明生产「永不回收」。

---

# 第三层：深入研究

不读这一层也能把第一、二层学完。

**多 Worker：** 同会话第二轮请求会被 `40980` 挡住，一般不会两个 Graph 打同一句话。危险窗口是：Lease 过期、补偿还没跑、旧进程又醒了。PG `worker_instance_id` + CAS 租约 + 工具事件前 `still_running` 一起围栏。没有 Redlock，也没有「抢到锁才执行」的互斥。

**Lease 过期：** Redis Key 没了只表示「现在没人续条」。ERP 调用不会因此回滚。补偿把消息标 INTERRUPTED。旧 Worker 再 `finish_agent_run` 会因 instance 不匹配直接 return。

**Redis vs PG：** Redis 是证据和缓冲。PG 是事实。两边都挂时，以库为准；Redis 单挂时禁止用「Key 不存在」杀死任务。

**SSE 丢事件：** Stream maxlen 2000。`after+1` 对不上就 `replay_gap`。快照不是逐 token，刷新可能少最近几秒字。

**不是任务队列：** 没有独立 Worker 从队列认领 Chat。执行就在处理该请求的 Copilot 进程里的 asyncio Task。重启 = 中断，不是 ack/retry 队列。

**不是 Checkpoint：** `copilot_action_graph_checkpoints` 给高风险动作工作流。普通 Chat 的 `PreparedExecutionContext` 只保证「下一阶段用对输入」，不保证「从工具循环第 3 步继续」。

**以后要变成 Harness：** Business Task 见 V17；统一 Context Envelope（V18）、独立执行 Worker + 可恢复 Checkpoint 仍未做。不要把 V18/Checkpoint 说成已经有了。

**Knowledge：** 持久问答有 `conversation_id` 和 `messages`。召回调优是无状态 HTTP，刷新页面结果在前端内存里消失是预期。不要给所有评测功能硬加会话。

---

# 面试题与回答模板

结合 Neorvion，不要背空概念。

**1. 为什么企业级 Agent 需要独立执行管理？**  
因为一次问答跨预检、模型、ERP、刷新和失败补偿。如果只存在 HTTP 栈里，刷新即丢、测试与生产行为不一致。V16 用契约 + 后台 Task + PG 终态把「跑」从「连」里拆出来。

**2. 为什么 HTTP 和后台要解耦？**  
预检要短事务；模型要几十秒。HTTP Session 不能拖那么久。后台 `open_run_session`，HTTP 只订阅 SSE。

**3. PreparedExecutionContext 解决什么？**  
把已确认的任务文本、Skill 版本 id、工具白名单变成 JSON。后台重建 Runtime 并求交。测试禁止再传 `bound_runtime`。

**4. 为什么要独立 Session？**  
SQLAlchemy 对象属于创建它的 Session。跨 Session 改 SkillRun 可能不落库。按 id SELECT 再改。

**5. Redis Lease 如何防止重复执行？**  
它主要证明存活，真正挡住同会话第二轮的是 PG 的 RUNNING 检查和幂等约束。Lease CAS 防止旧进程把新租约覆盖掉。不要说「我们用了分布式锁所以安全」。

**6. Lease 过期后旧 Worker 怎么防写脏？**  
`heartbeat_agent_run` / `finish_agent_run` 带 `worker_instance_id`。消息终态 `WHERE RUNNING`。工具事件先看 `still_running`。

**7. SSE 断线怎么重连？**  
三种序号：产生水位、快照序号、客户端 `after`。F5 用快照。Hub 没有就 XRANGE。缺口 `replay_gap`。断开订阅不取消 Agent。

**8. 请求幂等怎么设计？**  
`client_request_id` 表示一次用户意图。网络重试复用；用户重试换新。Token 刷新走同一 body。副作用工具成功后不能当安全重试。

**9. PG / Redis / 内存各干什么？**  
PG 权威终态；Redis 租约和短缓冲；Hub 本进程直播。重启只信 PG。

**10. 局限是什么？**  
无 Chat Graph 续跑；无业务 Task 表；无长期记忆；Redis 不是锁；开发断点与生产超时行为不同；V15 Intent 默认 DISABLED。

---

# 本轮测试与 BLOCKED

已跑：

| 命令 | 结果 |
|---|---|
| Copilot `pytest tests` | **265 passed, 16 skipped** |
| 真实 Redis `test_real_redis_lease_cas_keeps_foreign_owner` | **passed**（本机 `workflow_redis_url` ping True） |
| Knowledge `test_v16_chat_session` + rag/lifecycle | **22 passed** |
| Copilot vitest | **89 passed / 22 files** |

BLOCKED / 未做：

1. **PostgreSQL 官方集成测试**：未设置 `COPILOT_TEST_DATABASE_URL` 指向名称以 `_test` 结尾的库。禁止用开发库 `neorvion_copilot` 跑会建表/清数据的集成。复现：`$env:COPILOT_TEST_DATABASE_URL='postgresql+psycopg://.../neorvion_copilot_test'` 后 `uv run --directory services/copilot pytest tests/test_postgres_integration.py -q`。
2. **浏览器 F5 / 取消 E2E**：未用浏览器工具走通。
3. **多 Worker 两个进程**：未拉起第二份 Copilot。
4. **进程重启续跑**：按设计不支持，只能验证 INTERRUPTED。
5. **真 LLM + 真 ERP 本轮**：需要 IAM 登录、ERP 有订单数据、模型可用。本窗口未发真实聊天。
6. **跨租户失权 Knowledge Prompt**：单测有；真 IAM 收权未联调。
7. **Alembic upgrade**：本窗口未执行。本地若未升 `20261210_0020` / Knowledge `0013`，会缺 `snapshot_event_seq` 等列。

16 个 skip 主要是无 `_test` 库的 Postgres / live Skill 用例，**不能算通过**。

---

# V16 持久化执行机制与任务恢复深入理解

本专题审查当前仓库真实源码，回答「任务执行到哪了」「会话和任务怎么隔离」「重启后能不能继续跑」「LangGraph Checkpointer 到底管什么」「SSE 断了字会不会丢」。

原则：先说系统做了什么、为什么，再给文件、类、字段。未实现的能力标成未实现，不写成已上线。

---

## 第一层：必学内容

### 1. 一句话结论

Chat 这条路（用户在 Copilot 对话框里问 ERP / 知识库）**不保存 LangGraph 流程图，也不从 Graph 检查点续跑**。它保存的是：

- PostgreSQL 里这条 Assistant 消息和这次 AgentRun 的**业务终态**（进行中会把已生成文本写进 `copilot_messages.content`，并用 `snapshot_event_seq` 记住快照对应的事件序号）
- Redis 里这次运行的**租约、SSE 事件流、取消标志**
- 本进程内存 Hub（`ChatLiveRun.log`）里的**正在直播的事件**

高风险动作确认（创建采购单等）才走 **LangGraph Checkpointer**。那是另一条图，不是 Chat Graph。

所以：V16 真正支持的是「执行上下文 + 任务状态持久化 + SSE 重连」，不是「Chat Graph 从半截 LLM/工具循环恢复」。

### 2. 系统到底要不要保存完整流程图？

不需要。Chat 的流程定义写在代码里：`CopilotWorkflow` / `MultiAgentWorkflow` 每次进程启动都 `StateGraph.compile()`，**不带 checkpointer**。运行时进度靠消息状态、AgentRun 状态、工具记录和 SSE 事件判断「已经跑到哪一类阶段」，不靠一张可恢复的节点图。

动态 Agent 事先不知道会调几次工具。LangGraph 内存 State 里有 `pending_tool_calls`、`tool_rounds`，但这些只活在**这一次** `astream()` 调用里。进程一死，内存 State 没了。数据库里留下的是已经发生过的 `copilot_tool_runs` 和消息内容，不是「下一跳该进哪个节点」。

### 3. 四个容易混的东西各存什么

| 概念 | 实际存什么 | 本项目 Chat 有没有 |
|---|---|---|
| **流程定义** | 代码里的 `StateGraph` 节点和边 | 有，编译进进程，不入库 |
| **State** | 当前轮的 messages、answer、pending_tool_calls | 仅本次 `astream` 内存；Chat **不** checkpoint |
| **Checkpointer** | 官方 `checkpoints` 等表，按 `thread_id` 快照 | **Chat 未接入**。动作图 / 业务工作流图才接入 |
| **执行上下文** | `PreparedExecutionContext`：租户、授权、Skill、Intent、历史截止 | 每次请求重建；保证「下一阶段用对输入」，不保证「从工具第 3 步继续」 |

### 4. 三种恢复能力（先分清再往下读）

| # | 用户看到的事 | 当前实现 |
|---|---|---|
| 1 | Agent 还在跑，浏览器刷新，字接着往外冒 | **已实现**：Hub 直播 + Redis 事件重放 + PG 快照 |
| 2 | 服务器重启后，系统仍知道这条任务曾经 RUNNING | **已实现**：启动扫描 → 标 `INTERRUPTED`，**不续跑** |
| 3 | 服务器重启后，从安全检查点接着调工具 / 写 ERP | **Chat 未实现**。动作执行靠 `execution_key` + ERP Receipt 对账，不是 Chat Graph resume |

第三种复杂，是因为外部世界（ERP 单据）已经变了，Graph 内存还没来得及记下「这一步成功了」。光有 Checkpointer 不够，必须有幂等键和对账。

### 5. 核心术语（只记会在源码里出现的）

- **conversation_id**：会话。多条用户/助手消息共享。
- **message_id**：一条消息。SSE 的 `run_id` **就是** Assistant `message_id`，没有第二套 Chat Run 表。
- **run_id**：对外等于 `message_id`。`AgentRun.id` 是内部追踪行，前端一般不拿它当 SSE 游标。
- **thread_id**：LangGraph Checkpointer 的线程键。Chat **不生成**。动作图是 `action-execution:{id}`，业务工作流是 `business-workflow:{id}`。
- **Pending**：`copilot_pending_skill_invocations`，等用户补参。**还没有** AgentRun，也不是 RUNNING。
- **AgentRun**：真正开始生成后才插入，状态 `RUNNING / COMPLETED / FAILED / INTERRUPTED`。
- **Lease**：Redis `copilot:chat-lease:{tenant_id}:{message_id}` 证明哪个 Worker 实例还活着。丢失只说明执行者可能没了，不自动续跑。PostgreSQL `copilot_agent_runs.lease_until` 是第二份心跳。

### 6. 业务案例（必能口述）

**场景 A：补参时用户改口**

```
用户：分析近期订单情况
    → Skill 缺 start_date/end_date，写入 Pending，助手请补时间
用户：查询广州仓库存
    → pending_relation 看到「查询」→ NEW_TASK
    → 旧 Pending 标 CANCELLED，本轮按新任务选 Skill / Agent
    → 旧 Pending 不能把库存问题当成「订单时间范围」吃掉
```

**场景 B：后台还在生成，用户又发一条**

同一会话只允许一个活跃生成。`running_message` 只查 Copilot 助手消息 `status == RUNNING`（约束里没有 `STREAMING`；Knowledge 会话才用 STREAMING）。命中则 **40980**。不是排队，不是并发，是拒绝。

**场景 C：生成到一半点停止，再说话或要求继续**

停止走 `POST .../cancel` → `INTERRUPTED`。之后用户发的任何话都是**新用户消息 + 新助手消息 + 新 run_id**。没有「Resume 旧 Graph」。若要点同一条失败消息重试，走 retry API，仍是新一轮 `astream()`，并用 `history_cutoff_message_id` 避免把半截答案当历史。

### 7. 面试先问自己的三句话

1. Chat 的进度存在哪？消息状态 + AgentRun + Redis 事件，不在 Checkpointer。
2. 重启后会怎样？`reconcile_all` 把失去租约的 RUNNING 标 INTERRUPTED，不重新入队。
3. 为什么还要 V16？Checkpointer 管图快照；V16 管租户会话、SSE、租约、取消、409 互斥、ERP 幂等。

---

## 第二层：核心实现

### 8. 通俗业务架构

```mermaid
flowchart TD
  U[用户浏览器 Chat UI] --> API[Copilot API + IAM]
  API --> Conv[会话与消息 PostgreSQL]
  API --> Pend{已有 Pending 补参?}
  Pend -->|补参 / 取消 / 改口| SkillPend[PendingSkillService]
  Pend -->|新任务或无 Pending| Intent[V15 Intent 可选]
  Intent --> Skill[V14 Skill 选择与授权]
  Skill --> V16[V16 持久化执行管理]
  V16 --> Graph[LangGraph StateGraph 内存编译]
  Graph --> LLM[大模型]
  Graph --> Tools[ToolExecutor]
  Tools --> ERP[ERP / Knowledge]
  V16 --> Hub[本进程 SSE Hub]
  V16 --> Redis[(Redis 租约与短事件)]
  V16 --> PG[(PostgreSQL 消息与 Run 终态)]
  Hub --> SSE[SSE 推给浏览器]
  Redis --> SSE
  PG --> SSE
```

Copilot 自己做的：会话、Pending、Intent/Skill 门面、V16 Hub/租约/对账、IAM 鉴权、Tool 策略、SSE。  
LangGraph 提供的：节点调度、`astream`、（仅动作/工作流图）Checkpointer 与 `interrupt/resume`。  
LLM / ERP / Knowledge 是外部能力。

### 9. 真实源码调用链

```mermaid
flowchart TD
  FE["apps/copilot CopilotPage + runConnection"] --> POST["POST /conversations/{id}/messages"]
  POST --> Capture["chat.capture_chat_request"]
  Capture --> Events["GET .../messages/{id}/events"]
  Events --> PCS["PersistentChatService.events"]
  Capture --> Preflight["PersistentChatService 建 RUNNING 助手消息"]
  Preflight --> Start["start_persistent_run 后台任务"]
  Start --> BG["新 AsyncSession _execute"]
  BG --> PCS2["PersistentChatService.events 生产 Graph 事件"]
  PCS2 --> WF["CopilotWorkflow.stream / MultiAgentWorkflow.stream"]
  WF --> Compile["builder.compile 无 checkpointer"]
  Compile --> AStream["graph.astream 无 thread_id"]
  AStream --> TE["ToolExecutor"]
  PCS2 --> Rec["_record_event"]
  Rec --> Hub["ChatLiveRun.publish 内存 log"]
  Rec --> RStream["Redis XADD copilot:chat-events"]
  Rec --> Snap["定期把 content + snapshot_event_seq 写入 PG"]
  Events --> Sub["chat_run.subscribe"]
  Sub --> Hub
  Sub --> RStream
  Events --> Live["GET 会话详情 messages[].live"]
  Life["main.lifespan"] --> Loop["_chat_reconcile_loop"]
  Loop --> RecAll["chat_reconcile.reconcile_all"]
  RecAll --> PGRun["copilot_agent_runs / copilot_messages"]
  RecAll --> Probe["probe_lease Redis"]
```

动作确认是另一条链，不要画进 Chat：

`ActionExecutionService` → `ActionExecutionGraph.astream(config.configurable.thread_id=action-execution:{id})` → `AsyncPostgresSaver` → 官方 `checkpoints*` 表。

### 10. 最值得读的 5 个文件（按这个顺序）

| 顺序 | 文件 | 学什么 |
|---|---|---|
| 1 | `services/copilot/app/services/persistent_chat.py` | 建 RUNNING 消息、40980 互斥、生产 Graph 事件、周期快照、失败收口 |
| 2 | `services/copilot/app/services/chat_run.py` | Hub、`start_persistent_run`、Lease CAS、`subscribe` 重放、取消标志 |
| 3 | `services/copilot/app/api/v1/conversations.py` 与 `chat.py` | 前端 API：发消息、SSE（`Last-Event-ID` / `after`）、live、cancel |
| 4 | `services/copilot/app/graph/workflow.py` | Chat Graph **compile 不带 checkpointer**，`astream` 不带 `thread_id` |
| 5 | `services/copilot/app/services/chat_reconcile.py` | 启动后扫描未完成任务：只中断，不 Resume |

对照读（证明 Checkpointer 存在但不管 Chat）：`services/copilot/app/graph/action_execution.py`、`services/copilot/app/graph/business_workflow.py`。

Pending 隔离对照：`services/copilot/app/skills/pending.py`、`services/copilot/app/skills/applicability.py` 的 `pending_relation`。

### 11. 关键函数（谁调用、入参、做什么、为什么、返回、下一步）

**`PersistentChatService.prepare`**（40980 在同函数）  
- 谁调用：`app/api/v1/chat.py` 的会话流式入口。  
- 入参：会话、用户文本、`client_request_id`、可选 `retry_of_message_id`。  
- 做什么：同会话若已有 `status=RUNNING` 的助手消息则抛 **40980**；否则插入用户消息 + RUNNING 助手消息，组成 `PersistentTurn`。  
- 为什么：HTTP 必须先落下可订阅的 `message_id`，浏览器才能按同一 id 重连。  
- 返回：`PersistentTurn`。  
- 下一步：Intent/Skill 预检 → `capture_prepared_context` → `start_persistent_run`。

**`PersistentChatService.events`**  
- 谁调用：后台 `_execute`（`chat_run.py`），不是 SSE GET。  
- 入参：`PersistentTurn`、`AgentRuntime`、`disconnected`（此处实际传入 **`cancel_requested`**，不是浏览器断线）、可选 Skill 会话。  
- 做什么：`begin_agent_run` 插入 `copilot_agent_runs`；`workflow.stream` 消费 Graph；`_record_event` 落工具/用量；异常则 `FAILED`/`CANCELLED`/`TIMED_OUT`/`INTERRUPTED`。  
- 为什么：Graph 事件必须在后台会话里生产，寿命长于任意一条 SSE HTTP。  
- 返回：`run_start` / `message` / `done` 等字典。  
- 下一步：`_execute` 里 `ChatLiveRun.publish` + Redis `XADD`。

**`start_persistent_run`（`chat_run.py`）**  
- 谁调用：`chat.py` 会话流在预检通过后。  
- 入参：`PersistentTurn`、`ChatRunAuth`、`PreparedExecutionContext`、可选已有 `ChatLiveRun`。  
- 做什么：注册 Hub，`phase` 从 `preparing` 改为 `running`，用**新的**租户 `AsyncSession` 跑 `_execute`（测试路径可内联）。HTTP 断开不取消该 task。  
- 为什么：请求线程不能带着原来的 DB session 跑完 LLM。  
- 返回：`ChatLiveRun`。失败走 `complete_without_run` 或终态快照。  
- 下一步：`_execute` → `PersistentChatService.events`。

**`subscribe`（`chat_run.py`）**  
- 谁调用：`GET .../messages/{id}/events` → `iter_message_sse`；以及发消息后的首次 SSE。  
- 入参：`tenant_id`、`user_id`、`message_id`、客户端 `after`；可选 `disconnected`（**只结束本订阅**）。  
- 做什么：本进程有 Hub 则重放 `ChatLiveRun.log` 再跟直播队列；否则 `replay_redis_events`，序号空洞发 `replay_gap`（`reason=redis_stream_trimmed`），再 `XREAD` 或重新挂上 Hub。  
- 为什么：刷新时服务端可能已经生成 1300 字，不能让 LLM 再跑一遍，也不能从 0 重推导致重复。  
- 返回：`(seq, event, data)` 异步流。  
- 下一步：前端 `acceptsRunEvent` 按 `run_id`/`message_id` 追加文本。

**`execution_claimed` / `probe_lease` / `touch_lease`（`chat_run.py`）**  
- 谁调用：后台 run 心跳、`reconcile_all`、取消路径。  
- 入参：租户、message_id、本进程 `WORKER_INSTANCE_ID`；租约 JSON 还带 `execution_generation`（fencing，字段在 `PreparedExecutionContext` / `ChatLiveRun` 上，**不是** `copilot_agent_runs` 列；库表对应的是 `execution_attempt`、`worker_instance_id`、`lease_until`）。  
- 做什么：Lua CAS 只让租约主人续期；`probe_lease` 为 `alive` / `missing` / `unavailable`。`execution_claimed` 在 Hub、Redis 租约或 PG `lease_until` 任一有效时都不当孤儿。  
- 为什么：多实例不能两个人同时写同一条消息；也不能因为 Redis 抖动就把活人杀掉。  
- 返回：布尔或探测字符串。  
- 下一步：调和器据此决定是否 `INTERRUPTED`。

**`CopilotWorkflow.stream`（`workflow.py`）**  
- 谁调用：`PersistentChatService.events`。  
- 入参：消息列表、`AgentRuntime` 上下文。  
- 做什么：`graph.astream(initial, context=..., config={recursion_limit}, stream_mode="custom")`。**没有** `configurable.thread_id`，**没有** checkpointer。  
- 为什么：Chat 只要流式节点输出；持久化由 V16 做，不由 Graph Saver 做。  
- 返回：`delta` / `tool_call` / `done` 等字典。  
- 下一步：`_record_event`。

**`reconcile_all`（`chat_reconcile.py`，模块级函数，没有 `ChatReconcileService` 类）**  
- 谁调用：`main.lifespan` 启动的 `_chat_reconcile_loop`。  
- 入参：无；内部 `scan_orphan_runs` 扫全局 RUNNING 的 `copilot_agent_runs`。  
- 做什么：对每个失主 Run 调 `recover_agent_run` → `interrupt_run`（50081）；再 `recover_running_messages_without_run` 处理「RUNNING 消息但没有 AgentRun」。**不** `astream` 恢复，**不**把任务丢回队列。仓库里**没有**调和专用 Redis lock key。  
- 为什么：重启后必须让前端和 live 接口看到「这条已经没人跑了」，否则会一直转圈。  
- 返回：无（记日志）。  
- 下一步：用户若要答案，发新消息或点重试。

**`pending_relation`（`applicability.py`）**  
- 谁调用：`PendingSkillService` 处理新用户输入时。  
- 入参：用户文本、缺失字段、当前 `skill_key`。  
- 做什么：返回 `SUPPLEMENT` / `CANCEL` / `NEW_TASK` / `MODIFY` / `CONTINUE` / `AMBIGUOUS`。`NEW_TASK` 会把旧 Pending 标 `CANCELLED` 并返回 `None`，让本轮重新选 Skill。  
- 为什么：场景 A，「查询广州仓库存」不能被旧的「请补订单时间」吞掉。  
- 返回：关系字符串。  
- 下一步：补参则继续收集；新任务则进入 V14 选择。

**`ActionExecutionGraph` 的 `astream`（`action_execution.py`，对照）**  
- 谁调用：动作确认执行，不是 Chat。  
- 入参：`config={"configurable": {"thread_id": f"action-execution:{id}"}}`。  
- 做什么：带 `AsyncPostgresSaver` 的图；HITL 用 `interrupt()`，恢复用 `Command(resume=...)`。  
- 为什么：确认、审批是可停可续的工作流，状态必须能在进程外存活。  
- 返回：工作流节点结果。  
- 下一步：写 `copilot_action_executions` 并与 ERP Receipt 对账。

### 12. 任务进度：当前项目如何判断「执行到哪了」

Chat **没有**「当前节点 = retrieve / tools / generate」这种可恢复指针。判断依据是分层的：

1. **还没开始跑 Graph**：可能停在 Pending（等参数），或消息仍在 `preparing`（Hub phase，AgentRun 尚未插入）。  
2. **正在跑**：`copilot_messages.status = RUNNING`，`copilot_agent_runs.status = RUNNING`，Redis 租约属于某 `WORKER_INSTANCE_ID`，Hub 里有 `ChatLiveRun`。  
3. **已经做过的工具**：`copilot_tool_runs` 一行一次调用，状态 SUCCESS/FAILED/UNKNOWN。这是审计，不是 Graph 下一跳。  
4. **已经生成的字**：Redis Stream 事件 + 周期性把拼接文本写入 `copilot_messages.content`（`save_answer_snapshot`），并更新 `snapshot_event_seq`。没有单独的 `snapshot_content` 列。  
5. **结束**：`COMPLETED` / `FAILED` / `INTERRUPTED` / `CANCELLED`。

`CopilotState.pending_tool_calls` 只在内存里告诉**这一次** `astream` 下一节点走 tools 还是结束。不入库。

### 13. V16 是否从 Graph 检查点恢复？

**否。** 证据：

```86:86:services/copilot/app/graph/workflow.py
        self.graph = builder.compile()
```

`MultiAgentWorkflow` 同样 `builder.compile()`，无 saver。`stream()` 的 `config` 只有 `recursion_limit`。仓库里**没有** Chat 路径调用 `graph.ainvoke(..., config={"configurable": {"thread_id": ...}})` 或 `Command(resume=...)` 的代码。

存在 Checkpointer 的代码路径：

- `ActionExecutionGraph`：`thread_id = action-execution:{execution.id}`  
- `BusinessWorkflowGraph`：`thread_id = business-workflow:{workflow.id}`  
- Saver：`AsyncPostgresSaver`，`setup()` 管理官方表 `checkpoints`、`checkpoint_blobs`、`checkpoint_writes`、`checkpoint_migrations`

业务摘要表 `copilot_action_graph_checkpoints` 存 `{execution_id, proposal_revision, status}` 一类阶段，**不是**官方 Saver 四表，也不能用来恢复 Chat。

### 14. Graph 代码更新后的版本兼容

- **Chat**：没有旧 checkpoint 可读，不存在「旧 State 对不上新节点」的恢复问题。副作用是重启后只能中断，不能续。  
- **动作 / 业务工作流**：官方 Checkpointer 按当时编译的图反序列化 State。节点改名、State 字段变更、中断点变化时，旧 `thread_id` 恢复可能失败。项目没有给 Chat 存 `graph_version`；动作侧权威是冻结的 payload + `execution_key`，不是任意旧 checkpoint 内容。  
- 不要假设「更新 Copilot 镜像后，昨天没跑完的 Chat 会在新图上接着跑」。当前设计明确放弃这一条。

### 15. 会话、消息、任务隔离

**ID 关系**

```
conversation_id
  ├─ user message_id (N)
  └─ assistant message_id (N+1)  ==  SSE run_id
        ├─ copilot_agent_runs.message_id  (AgentRun.id 另计)
        ├─ Redis ...:run:{message_id}:lease|events|snapshot|seq
        └─ Hub key = (tenant_id, message_id)
```

没有 Chat `thread_id`。`conversation_id` 不等于 LangGraph thread。

**Pending ≠ 任务执行**

| | PendingSkillInvocation | AgentRun / Message RUNNING |
|---|---|---|
| 表 | `copilot_pending_skill_invocations` | `copilot_agent_runs` + `copilot_messages` |
| 含义 | 缺参，等人 | Graph/LLM 已在跑或已跑完 |
| 用户再发消息 | `pending_relation` 分流 | 若仍 RUNNING → **40980** |
| 取消 | Pending `CANCELLED` | 消息/Run `INTERRUPTED` |

**Execution Context 如何隔离任务**

`PreparedExecutionContext` 绑定**这一轮** capture：租户、用户、IAM、Skill 版本、Intent、`history_cutoff_message_id`。新消息是新的 capture，不复用上一轮的 runtime 对象。后台 `PersistentTurn` 自带这份快照，所以旧 HTTP 请求结束也不会把「正在跑的任务」和「下一句用户输入」混在同一个 Graph State 里。

**同一会话并发策略：拒绝，不排队，不并发。**

`PersistentChatService` 在创建新助手消息前查 `ConversationRepository.running_message`：同会话存在 `RUNNING` 助手则 **40980**。没有任务队列 Worker 消费 Chat；没有 per-conversation 排队器。无会话的 `/chat` 流式接口仍绑定 `request.is_disconnected`，那不是 V16 持久化路径。

**取消 / 暂停 / 中断 / 恢复 / 重跑**

| 能力 | 现状 |
|---|---|
| 用户点停止 | `POST .../messages/{id}/cancel` → `ConversationService.cancel_message` → `request_cancel`（Redis `copilot:chat-cancel` + Hub `cancel`）。执行者仍在则返回 `CANCEL_REQUESTED`，Graph 随后以 `CANCELLED`/49900 收口；执行者已失活则当场 `CANCELLED`。调和失主才是 `INTERRUPTED`/50081 |
| 暂停（保留 Graph 位置稍后 resume） | **未实现** |
| 浏览器断开 | 会话持久化路径：`subscribe` 注释写明 HTTP 断开只结束本订阅；后台 `_execute` 把 Graph 的 `disconnected` 接到 `live.cancel`，不是 `request.is_disconnected`。无会话 `/chat` 仍会因 HTTP 断开停流 |
| 服务器宕机 | 租约过期后 reconcile 标 INTERRUPTED |
| 继续之前的任务 | 新消息重新理解；或 retry 同一条 INTERRUPTED 消息（新 `astream`，带 cutoff） |
| Graph `interrupt` / `Command(resume)` | 仅动作/业务工作流 HITL |

### 16. 场景竖向流程

**场景 A（Pending 改口）**

```
发送「分析近期订单情况」
        │
        ▼
V14 Skill 命中但缺日期
        │
        ▼
INSERT pending_skill_invocations
助手：「请补充时间范围」
        │
用户发送「查询广州仓库存」
        │
        ▼
pending_relation("查询广州仓库存") → NEW_TASK
        │
        ▼
旧 Pending.status = CANCELLED
        │
        ▼
本轮当作新任务：选库存 Skill / Agent
旧 Pending 不再收集日期
```

「恢复任务」在 Pending 语境里是：用户补了合法字段（`SUPPLEMENT`）后继续**同一条** Pending 的 Skill，不是恢复 Graph。  
「取消」是短句「算了/取消」→ Pending `CANCELLED`，与 ERP 订单作废无关。

**场景 B（生成中又发消息）**

```
助手消息 M  RUNNING + Redis 租约
        │
用户再 POST /messages
        │
        ▼
running_message 命中 M
        │
        ▼
40980 拒绝
        │
原任务不受影响，继续 _record_event
```

**场景 C（强停后再说话）**

```
cancel_message(M) → request_cancel；活着则 CANCEL_REQUESTED 后变 CANCELLED
        失主则直接 CANCELLED / 49900
        │
用户：「继续刚才的」或「查库存」
        │
        ▼
新 user 消息 + 新 assistant 消息 M2
        │
        ▼
新 start_persistent_run，新 AgentRun
不读取 M 的 Graph State（本来也没有）
```

### 17. 消息与 Run 状态流转

Chat 消息（权威在 PostgreSQL `copilot_messages.status`）：

```mermaid
flowchart TD
  Prep[Hub phase preparing 尚未持久为终态] --> Run[RUNNING]
  Run --> Comp[COMPLETED]
  Run --> Fail[FAILED]
  Run --> Int[INTERRUPTED]
  PendWait[Pending 等待补参 此时通常还没有 AgentRun] --> Run
  PendWait --> PendCan[Pending CANCELLED / EXPIRED]
```

`AgentRun`：插入于真正开跑时（`events` 路径，不是 preflight 空想一行）。`complete_without_run` 用于还没建 Run 就失败的准备阶段。子任务 `AgentTaskRun` 已完成的不会被调和器改写成 FAILED。

工具：`copilot_tool_runs` SUCCESS / FAILED / UNKNOWN。MCP 写操作 UNKNOWN 时 **禁止**盲目 retry（`_can_retry` 为假）。

### 18. 数据库与 Redis（只写仓库里真实存在的）

**PostgreSQL（Chat）**

- `copilot_conversations` / `copilot_messages`：`status`、`content`（运行中快照也写这里）、`snapshot_event_seq`、`error_code`、`retry_of_message_id`  
- `copilot_agent_runs`：`status`、`worker_instance_id`、`lease_until`、`heartbeat_at`、`execution_attempt`、`event_seq`、`message_id`、`interrupt_reason`  
- `copilot_agent_task_runs`、`copilot_tool_runs`  
- `copilot_pending_skill_invocations`：`missing_fields`、`status`、`expires_at`

**PostgreSQL（动作图，非 Chat）**

- `copilot_action_executions`：`execution_key`、`client_request_id`、`status`、`erp_resource_*`  
- `copilot_action_graph_checkpoints`：业务阶段摘要  
- 官方 Saver：`checkpoints`、`checkpoint_blobs`、`checkpoint_writes`、`checkpoint_migrations`

**Redis Key（Chat，前缀含 tenant）**

| Key | 类型 | 作用 | TTL |
|---|---|---|---|
| `copilot:chat-lease:{tenant_id}:{message_id}` | STRING | 租约 JSON：`instance_id`、`request_id`、`seq`、`agent_run_id`、`execution_generation`、`phase`、`heartbeat_at` | `max(30, chat_lease_seconds)`，默认约 90s |
| `copilot:chat-events:{tenant_id}:{message_id}` | STREAM | 字段 `seq` / `event` / `data`（JSON 事件，不是纯文本） | `max(300, chat_lease_seconds * 20)`，XADD maxlen≈2000 |
| `copilot:chat-cancel:{tenant_id}:{message_id}` | STRING | `"1"`，跨进程取消标志 | 与 Stream 同寿 |

仓库里**没有** `copilot:chat:...:snapshot`、`:seq` 或调和 lock 这些 Redis Key。事件序号在 `ChatLiveRun.seq`（内存）和 Stream 字段 `seq` 以及 PG `snapshot_event_seq` / `agent_runs.event_seq`。文本快照只写 PostgreSQL `copilot_messages.content`。

**不是**「每个 token 写 PostgreSQL」。事件先入 Hub 内存 `log` 和 Redis Stream；大约每 `max(2s, chat_heartbeat_seconds)` 把已拼接 delta 写入 `content` + `snapshot_event_seq`；终态再 `finish_message`。

Hub 是**进程内存**。跨进程重连靠 Redis + PostgreSQL，不靠另一个 Worker 的 Hub。

### 19. SSE：2000 字案例（当前实现）

设定：最终 2000 字；浏览器收到 1000 字后断线；刷新时服务端已生成 1300 字，Agent 仍 RUNNING。

```
浏览器保存 run_id = assistant.message_id，本地 last seq ≈ 1000 字对应事件
        │
刷新 / 重连 GET .../messages/{id}/events?after=seq
        │
        ▼
GET 会话详情里该助手消息 live=true（ConversationService 用 execution_claimed 填 live_map）
        │
        ▼
chat_run.subscribe
  1. 同进程 Hub：重放 ChatLiveRun.log 中 after 之后的事件，再跟 waiters 队列
  2. 跨进程：replay_redis_events 把 Stream 里 after 之后的事件重放 → 补上 1000→1300
  3. 若 Stream 已裁掉导致 replayed[0].seq > after+1：先发 replay_gap（reason=redis_stream_trimmed）
  4. 前端 restoreSubscribeAfter(seenSeq, snapshot_event_seq) 决定 after；PG content 已是约 1300 字快照
  5. 再 XREAD / 挂上 Hub，收 1301→2000 的新 delta
        │
        ▼
前端 lastEventIdRef / after 游标前进；同一 run_id 才 accept
        │
        ▼
LLM 不会因为 SSE 重连再调用：后台 start_persistent_run 只在没有执行者时启动
```

要点：

- 游标是自定义 `seq` / `Last-Event-ID` 风格的 `after`，不是 Graph `checkpoint_id`。  
- 刷新后靠 `GET /conversations/{id}` 详情里 `status=RUNNING` 且 `live=true` 的助手消息找到 `message_id`，再 `restoreSubscribeAfter`。仓库里**没有**独立的 `/live` 路由。  
- **不会**每 token 写库。  
- 历史重放与直播订阅之间：先 replay 再 subscribe；空洞则 `replay_gap`，前端改用快照继续，不重跑模型。  
- Stream TTL 过期：降级到 PostgreSQL 快照；可能丢中间 token 级事件，但有快照文本。  
- Agent 已 `COMPLETED` 但浏览器没收到 `done`：再连 SSE 会先拿到终态消息内容 + 已缓冲的 done；或直接拉消息列表，以数据库 `status/content` 为准。前端 `acceptsRunEvent` 规定迟到帧不得重建草稿。

**当前实现 vs 生产级建议（建议 ≠ 已实现）**

| | 当前 | 合理增强（未做） |
|---|---|---|
| 直播 | 本进程 Hub | 多机要靠 Redis Pub/Sub 或只信 Stream |
| 重放 | Stream + 快照 | 更长 TTL、明确 gap 补偿 UX |
| 续跑 Graph | 无 | 工具边界 checkpoint + 幂等（成本高） |
| 多会话并发 | 409 拒绝 | 若产品要排队需新队列，现无 |

### 20. Checkpointer 复习（结合本仓库）

**StateGraph**：节点和边的定义。Chat 在 `workflow.py` 组 `START → agent ⇄ tools → END`（知识检索在 Agent/工具运行时发生，不是单独的 Graph 节点）。

**State**：`CopilotState`（messages、answer、pending_tool_calls、tool_rounds…）。一次 `astream` 的工作内存。

**Checkpointer**：把每次超步的 State 写入 Postgres。Chat `compile()` 未传入，故 **不保存**。

**thread_id**：Checkpointer 的主键之一。Chat 无。动作图 `action-execution:{id}`，业务图 `business-workflow:{id}`。与 `conversation_id` **无**自动对应。

**checkpoint_id**：Saver 内部一次快照 id。Chat 恢复 API 不使用它。本项目不显式挑选旧 `checkpoint_id` 做聊天恢复。

**Graph 执行恢复**：对已编译且带 saver 的图，用同一 `thread_id` 再 `ainvoke`/`astream`，从最新 checkpoint 继续。Chat **没有**这句调用。

**Interrupt / Resume**：`interrupt()` 把图停在 HITL；`Command(resume=...)` 继续。用于动作确认/审批，**不是** Chat 补参。Chat 补参是 Pending 表 + 下一句用户消息重新进 API。

初始化位置：动作/业务 Graph 构造时创建 `AsyncPostgresSaver(conn)` 并 `setup()`。Chat Workflow `__init__` 只 `builder.compile()`。

何时保存：仅当图以带 checkpointer 方式 compile 且开始执行超步。Chat 从不保存 Graph 检查点。读旧 Graph 状态：Saver 按 thread 读官方表——Chat 路径不会去读。

**Checkpointer 不能：**

- 恢复正在进行的 **LLM 流式 token**（token 不在 checkpoint 粒度里；断点通常在节点边界）。  
- 单独保证 **外部工具不重复执行**（工具若在 checkpoint 之前已经调了 ERP，恢复仍可能再调一次，除非工具本身幂等）。

### 21. 为什么有了 Checkpointer 仍然需要 V16

Checkpointer 不知道：IAM 令牌过期、会话 409 互斥、浏览器 SSE 游标、Pending 与新任务抢话、Redis 租约、多租户、ERP `execution_key` 对账、取消按钮、消息表给 UI 渲染。  
V16 不知道（也不做）Chat 节点级 State 回放。  
二者叠在动作工作流上才同时出现：Saver 管图，V16 风格的执行记录管审计与对账。Chat 只上了 V16 这一层。

### 22. 服务器重启与未完成任务

启动链：`main.py` lifespan → `_chat_reconcile_loop` → `chat_reconcile.reconcile_all`。

| 问题 | 源码事实 |
|---|---|
| 会不会扫描 PG 未完成任务？ | **会**。扫 RUNNING 的 AgentRun/消息。 |
| 如何区分还活着 vs 失去执行者？ | `run_is_alive` / `execution_claimed`：Hub 仍在、Redis `probe_lease=alive`、或 PG `lease_until` 未过期。核对 `worker_instance_id`。 |
| PENDING/RUNNING 会不会自动重新入队？ | Chat **没有**运行队列。Pending 等人，不入队。RUNNING 失主 → **INTERRUPTED**，不 `start_persistent_run`。 |
| 后台接管？ | **无** Chat Worker 抢跑别人的 message。租约 CAS 防止双写。 |
| Lease / Heartbeat / 过期？ | **有** Redis 租约 + 心跳 `touch_lease`。 |
| 主动恢复还是请求触发还是只标记中断？ | **只标记中断**。用户重连只会看到 INTERRUPTED，除非租约仍 alive（那是原进程还在，属于能力 1）。 |
| 多实例重复恢复同一任务？ | **没有**调和 Redis lock。两台可能同时 `interrupt_run`，更新带 `status=RUNNING` 条件，终态幂等。**不会**两台都把 Graph 跑起来（本来就不 resume）。 |
| Redis 不可用？ | `probe_lease` → `unavailable`，**不误杀**仍可能活着的执行者。 |
| PostgreSQL 不可用？ | 服务起不来或调和失败；权威状态在 PG，没有「只用 Redis 恢复任务」。 |

Knowledge 评测的 `_run_case_with_checkpoints` 是评测批次阶段，**不是** LangGraph Chat 恢复，不要当成 V16 Chat 能力。

---

## 第三层：深入研究

### 23. 三种持久化恢复（展开）

#### 能力 1：Agent 仍在跑，浏览器重连

- 场景：F5、笔记本休眠、SSE 被代理断开。  
- 流程：live 接口找到 message_id → events?after=seq → Redis/Hub 续流。  
- 调用链：`CopilotPage` 调 `restoreSubscribeAfter` → `listenWithReconnect` → `GET .../events?after=`（Header `Last-Event-ID`）→ `subscribe_conversation_message` → `chat_run.subscribe`。  
- 需要的 PG：该助手行仍 RUNNING；`content` + `snapshot_event_seq` 越新，gap 越小。  
- 需要的 Redis：lease alive；events Stream 最好还在。  
- 前端：同一条气泡继续变长，不新建助手消息。  
- 实现程度：**已实现**（单元 + 部分 vitest）。浏览器 E2E **未验证**。  
- 验证：生成长回答时刷新；看 Network 是否同一 message_id；答案是否重复。  
- 未决：Stream TTL 内的 gap 只靠快照；多 Worker 时 Hub 不在本机，必须走 Redis。

#### 能力 2：重启后仍知道原任务状态

- 场景：发布新版本，进程被杀。  
- 流程：lifespan 调和 → RUNNING + lease missing → INTERRUPTED 50081。  
- 调用链：`main._chat_reconcile_loop` → `reconcile_all` → `execution_claimed`/`probe_lease`。  
- 需要的 PG：AgentRun.worker_instance_id、message.status。  
- 需要的 Redis：lease 不存在或属于已死实例；Redis 挂了则不误杀（任务可能卡在 RUNNING 直到 Redis 恢复后再调和）。  
- 前端：转圈结束，显示中断，可重试。  
- 实现程度：**已实现**（单测）；多进程 / 真重启 **未做 E2E**。  
- 验证：跑到一半杀 Copilot 进程，重启后再 GET 该消息。  
- 未决：INTERRUPTED 不会自动重试，避免重复工具副作用。

#### 能力 3：从安全检查点继续执行（Chat 未实现）

- 场景：工具循环第 3 次调用后宕机，希望跳过已成功的 1–2 次，只跑后面的。  
- 为何复杂：  
  1. 必须在**工具边界**（不是 token 边界）落盘；  
  2. 工具若已改变 ERP，重放必须幂等；  
  3. Graph 代码版本必须兼容旧 State；  
  4. 流式 LLM 节点重跑会换措辞，不能和已推 SSE 的 1300 字接龙；  
  5. 多租户授权可能在宕机期间被收回。  
- 当前 Chat：没有 thread_id，没有这条 resume 调用链。  
- 动作创建采购单：不靠 Chat checkpoint，靠下面第 24 节。

竖向对比：

```
能力1  执行者还在 ──SSE──► 同一 run_id 续字
能力2  执行者没了 ──调和──► INTERRUPTED ──用户──► 新 run 或 retry
能力3  执行者没了 ──Saver──► 同 thread_id 再 astream
                 Chat：无此箭头
                 动作图：有 interrupt/resume，外部写仍靠 execution_key
```

### 24. 采购单：ERP 成功了，Copilot 还没记下就宕机

这是能力 3 在 ERP 上的真实风险，**不能**用 Chat Checkpointer 幻想解决。

当前动作链路（`ActionExecutionService` + ERP）：

1. 确认时用 `client_request_id` 去重，重复确认 40984 返回已有 `execution_id`。  
2. ERP 占用 `tenant_id + execution_key`，相同 key + 相同 payload 返回原 Receipt；不同 payload 409。  
3. 超时/5xx → 执行状态 `UNKNOWN`，**禁止再创建**，只能 `execution_receipt` 对账。  
4. `reconcile()`：查 ERP Receipt，成功则 `SUCCEEDED` 并 `_checkpoint` 业务阶段 `end`；查不到则保持 `UNKNOWN`。

因此：宕在「ERP 已写、Copilot 未提交 SUCCEEDED」时，正确动作是对账，不是重放 Graph 里的 create 节点。Chat 查询类工具相对可重入；写操作 UNKNOWN 则 `_can_retry` 为假。

### 25. 并发与竞态（已知处理）

- 同会话第二句生成：40980。  
- 两实例抢同一 message：lease Lua CAS，非主人 `touch_lease` 失败。  
- 调和 vs 仍活着的 Worker：Redis unavailable 不中断；fencing 字段对不上不中断。  
- SSE replay 与新事件：seq 单调；`replay_gap` 避免假装连续。  
- 重试半截答案进历史：`history_cutoff_message_id`。  
- Pending 与新任务：先 `pending_relation`，NEW_TASK 取消旧收集。

### 26. 生产扩展仍未做的

- Chat Graph checkpoint + 工具级 resume  
- 跨进程 Hub（纯 Redis 直播）  
- 会话内排队或多个并行 Agent  
- 启动后自动把 INTERRUPTED 查询任务重跑  
- 用 Checkpointer 恢复 LLM 半截流式生成（框架也不该这么用）

---

## 第四层附属：验证场景与面试

（全量 V1–V16 用例库不在本次范围。）

### 27. 可操作验证（含实现程度）

| 场景 | 怎么做 | 程度 |
|---|---|---|
| SSE 断线 | 生成中断网或关 SSE，再打开同一会话 | 代码路径已实现；**浏览器 E2E 未验证** |
| 浏览器刷新 | 长回答中 F5，看是否同一气泡续写 | 前端 `restoreSubscribeAfter` 已写；**E2E 未验证** |
| 等参数时发新任务 | 「分析近期订单」→「查询广州仓库存」 | 单测 `test_complete_new_question_does_not_resume_pending_parameters` **通过**；真模型 **未验证** |
| 执行中发新消息 | 生成中再点发送 | 期望 40980；单测有 running_message；**浏览器未验证** |
| 主动取消 | cancel 按钮 | API + 单测；**浏览器未验证** |
| 服务重启 | 杀掉 copilot 进程再起 | 期望 INTERRUPTED；**真重启未验证** |
| 未完成任务恢复 | 重启后看是否自动再跑 LLM | **不应**自动再跑；调和应标中断。**未做真机** |
| 重复执行 / 采购单 | 同一 `client_request_id` / `execution_key` | 动作服务逻辑在源码与 Copilot README V6；本轮 **未打真 ERP** |
| Redis CAS | `test_real_redis_lease_cas_keeps_foreign_owner` | **真实 Redis 通过** |
| Copilot pytest | `uv run --directory services/copilot pytest tests` | **265 passed, 16 skipped** |
| Postgres 集成 | `COPILOT_TEST_DATABASE_URL` 指向 `*_test` | **BLOCKED**（未配测试库） |
| Chat Graph resume | 搜 `thread_id` 于 workflow.stream | **尚未实现**（设计如此） |

图例：已实现 ≠ 已 E2E。skipped 的 Postgres/live Skill **不能算通过**。

### 28. 八道具有项目价值的面试题（回答模板）

**Q1：动态 Agent 不知道会调几次工具，进度怎么存？**  
A：工具次数写在内存 `CopilotState.pending_tool_calls` / `tool_rounds`，只服务当前 `astream`。持久化的是已发生的 `copilot_tool_runs` 和消息快照。下一步节点由代码里的边决定，不由数据库流程图决定。Chat 没有把 State 写入 Checkpointer。

**Q2：LangGraph State、Checkpoint、你们的执行上下文有何不同？**  
A：State 是图的工作内存；Checkpoint 是 State 的落盘（本项目 Chat 未开）；`PreparedExecutionContext` 是授权与输入快照，保证下一阶段租户/Skill/历史截止正确。三者任一都不能单独当「任务队列」。

**Q3：用户补参时突然问另一件事，旧 Pending 会不会抢走新任务？**  
A：不会按设计抢走。`pending_relation` 对带「查询/分析」等完整任务句返回 `NEW_TASK`，`PendingSkillService` 把旧行 `CANCELLED` 并返回 `None`，本轮重新选择。纯数字/日期才 `SUPPLEMENT`。这与 AgentRun 的 40980 是两套闸门。

**Q4：同一会话能否两个 Agent 一起跑？**  
A：不能。`running_message` 命中则 40980。无排队 Worker。后台任务继续跑，新消息被拒，而不是取消旧任务（除非用户显式 cancel）。

**Q5：进程重启后 Chat 会从检查点接着写采购单吗？**  
A：Chat 不会。重启调和把失主 RUN 标 INTERRUPTED。采购单走动作执行：`execution_key` + ERP Receipt；UNKNOWN 只对账不对着 Graph 重放 create。Chat 查询重试是新的 `astream`。

**Q6：Checkpointer 能不能把 SSE 断掉的半截 token 接上？**  
A：不能。Checkpoint 在图超步边界。token 级接龙靠 Redis Stream + `copilot_messages.content` 快照 + Hub。重连 SSE 不得新开 LLM；`start_persistent_run` 只在 Hub 没有该 message 的 live run 时再拉起后台任务。

**Q7：为什么还要自己做 Hub、Lease、reconcile？官方 Checkpointer 不够吗？**  
A：Checkpointer 不管浏览器游标、多实例谁在跑、IAM、409 互斥、Pending 抢话、ERP 幂等。Chat 甚至没接 Checkpointer。Lease 证明执行者存活；PG 才是终态；调和只中断不续跑，避免重复副作用。

**Q8：Redis 挂了会不会把所有 RUNNING 标失败？**  
A：不应。`probe_lease` 的 `unavailable` 与 `missing` 分开，故障时不误杀。代价是 Redis 长时间不可用时，UI 可能仍显示 RUNNING。权威恢复仍以 PostgreSQL 为准。

---

## 推荐提交命令

本次仅文档，不自动 commit / push。若你确认只提交学习指南：

```bash
git add docs/copilot/v16-learning-guide.md
git commit -m "docs(copilot): 补充 V16 持久化执行与任务恢复专题"
```

