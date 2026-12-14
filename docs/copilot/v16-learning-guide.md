# V16 Final：企业级 Agent 持久化执行与可靠性

配套实现说明：[v16-execution-reliability.md](v16-execution-reliability.md)  
问题记录：[questions/0012-execution-context-memory-architecture.md](questions/0012-execution-context-memory-architecture.md)

本文按一条真实问题把架构讲完。不要按「第几天学哪一章」拆开读。

贯穿场景：**用户发送「查询 ERP 数据，哪个销售订单金额最大？」**

代码以当前 `master` 为准。V16 主体提交 `56f4223`（42 文件）。其后学习文档提交 `f39de6e`。Lease owner CAS、Redis 故障不误杀、重试历史截止等收尾在工作区未提交变更中。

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
| Business Task / Query Rewrite / 长期记忆 | **不属于 V16** | V17/V18 |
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

**以后要变成 Harness：** 在契约上长出 Business Task（V17）、统一 Context Envelope（V18）、独立执行 Worker + 可恢复 Checkpoint。不要把这些说成已经有了。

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
