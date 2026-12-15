# V16 执行可靠性最终验收

日期：2026-12-15。仓库：`D:\learn\myProject\neorvion-erp`。

本文是 V16 的**官方学习文档与版本验收记录**。调试向导见 [v16-learning-guide.md](v16-learning-guide.md)。问题记录：[questions/0012-execution-context-memory-architecture.md](questions/0012-execution-context-memory-architecture.md)。审查原文第 1～21 节仍在 [agent-memory-and-context-management.md](../architecture/agent-memory-and-context-management.md)，第 22 节只追加对照，不覆盖原缺陷。

`docs/versions/v16.md` 记录的是腾讯云部署，与本次 Copilot/Knowledge 执行可靠性不是同一件事。

**V16 可以结束开发。** 不阻塞进入 V17。剩余缺口是设计边界或环境 BLOCKED，不是未完成的执行可靠性闭环。

---

## 验收结论

| 问题 | 结论 |
|---|---|
| V16 是否可以结束开发？ | **可以。** 预检交接、Session 隔离、Lease/Heartbeat、SSE Replay、幂等、取消、Knowledge STREAMING 收敛均已在本版本落地。 |
| 是否仍存在阻塞 V17 的执行可靠性缺陷？ | **没有。** V17 要做的是业务 Task 模型，不是补 V16 的执行互斥。 |
| 哪些限制属于 V16 正常设计边界？ | 普通 Chat 无 PostgresSaver；服务重启后不从模型 token 续跑；Replay ≠ 重新执行；Knowledge 不使用 Copilot 后台 Agent。 |
| 哪些问题留给 V17 或后续？ | 业务 Task / TaskResolver（V17）；Context Builder / Token Budget（V18）；长期记忆（V19～V21）。 |
| 当前是否具备真实环境验收证据？ | **部分具备。** 单元/HTTP 单测、真实 Redis CAS 已通过。真实 PostgreSQL `_test` 库、浏览器 E2E、多 Worker、真实 LLM/ERP 写路径为 BLOCKED，不得记为生产验收通过。 |

---

# 第一层：必学内容

第一次学习执行可靠性，读完本层应能不看资料复述整条 V16 流程。

## 1.1 V16 为什么需要开发

HTTP 预检（Intent、Pending、Skill 选版）和后台 Graph（模型、工具）被拆开以后，两边不再共享同一个 Python 对象。预检已经确认的售后任务、Skill 版本、工具白名单如果只活在 HTTP 的 `AgentRuntime` 里，后台重新 `AgentRuntime()` 就会丢掉。测试环境曾经把旧 Runtime 直接传过去，所以测试是绿的，生产路径是空的。

SQLAlchemy `AsyncSession` 同样不能跨边界：HTTP 阶段创建的 ORM 实例绑在即将关闭的 Session 上。后台提交自己的 Session，旧对象上的 `SUCCEEDED` 不会进数据库。

刷新页面、断线、Worker 崩溃是三件不同的事。把它们都叫「恢复」会做出危险功能：普通 Chat 没有 Graph Checkpointer，不能从模型半句话接着跑。

## 1.2 旧 Runtime 架构的问题

```mermaid
flowchart TD
    用户发送消息 --> HTTP预检["HTTP 预检：Intent / 补参 / Skill"]
    HTTP预检 --> 测试分支{"测试环境？"}
    测试分支 -->|是| 传入旧Runtime["把 HTTP 的 Runtime 直接交给后台"]
    测试分支 -->|否| 新建空Runtime["后台 new AgentRuntime，预检结果丢失"]
    传入旧Runtime --> 假绿["测试通过，生产路径未覆盖"]
    新建空Runtime --> 丢任务["effective_task / Skill 版本 / 白名单丢失"]
    HTTP预检 --> 关闭HTTP会话["HTTP Session 提交后关闭"]
    关闭HTTP会话 --> 旧ORM失效["SkillRun 仍绑旧 Session，终态写不进去"]
```

真实后果：售后用户回复「最近30天」后，后台可能只看到这一句，原任务「分析近期售后情况」消失；助手消息已经 COMPLETED，SkillRun 仍 RUNNING；刷新页面订阅到错误的 handler。

## 1.3 用户发送消息到最终回答

```mermaid
flowchart TD
    A["用户在会话里发送一句话"] --> B["服务端写入用户消息和助手占位，状态 RUNNING"]
    B --> C["预检：识别意图、补参、选定 Skill 版本"]
    C --> D["生成执行契约，不带 Token，不带旧数据库对象"]
    D --> E["HTTP 提交预检结果并关闭当前数据库连接"]
    E --> F["后台用新的数据库连接，按契约重建执行环境"]
    F --> G["后台按固定 Skill 版本重载，权限只能收窄"]
    G --> H["领取租约，开始独立心跳"]
    H --> I["调用模型与只读工具，边执行边发 SSE"]
    I --> J["事件写入回放缓存，答案前缀定期落库"]
    J --> K["同一后台连接写入最终回答和运行终态"]
    K --> L["发送 done，释放租约"]
    M["浏览器刷新或短暂断网"] --> N["不重新发送用户消息"]
    N --> O["用原会话、原助手消息重连"]
    O --> P["先补发已有事件，再接实时事件"]
    Q["进程被杀掉"] --> R["启动扫描把孤儿标为中断"]
    R --> S["页面显示已中断，允许安全重试，不假装接着模型往下跑"]
```

## 1.4 PreparedExecutionContext 的作用

它是 HTTP 预检和后台执行之间**唯一允许传递的对象**。进程内存传递，需要时可以 JSON 序列化，**默认不整包写入 Redis**。

里面有：租户/用户/会话/消息 ID、原始用户句、程序确认的 `effective_task` 和 `confirmed_inputs`、固定 `skill_version_id`、工具白名单快照、预算、预检事件、`execution_generation`。

里面没有：Access Token、API Key、HTTP Request、AsyncSession、ORM 实例。

服务重启后**不能**从这份内存契约恢复执行。重启后能恢复的是 PostgreSQL 里已经提交的消息和终态，以及 Redis 里尚未过期的事件流。那是「恢复展示」，不是「恢复 Agent」。

## 1.5 Session 隔离与事务边界

| 步骤 | 何时发生 | 哪个 Session | 提交时机 |
|---|---|---|---|
| 用户消息 + 助手 RUNNING 占位 | HTTP `prepare` | HTTP | 预检开始前 |
| Intent / Pending / Skill 预检 | HTTP `_prepare_with_intent` | HTTP | 预检结束、后台启动前 |
| RUNNING 对客户端可见 | HTTP commit 之后 | HTTP 已关闭 | 后台启动前 |
| 后台任务启动 | `start_persistent_run` | 无 DB | HTTP 返回 StreamingResponse 前后 |
| AgentRun 创建 | 后台 `events()` 开头 | 后台 | 立即 commit，预检窗口没有 AgentRun |
| ToolRun / SkillRun / 答案快照 | Graph 过程中 | 后台短事务 | 每个事件或周期性快照 |
| 最终回答 | `done` 或失败/取消 | 后台 | 条件 UPDATE，仅当仍 RUNNING |
| SSE done | 终态写入之后 | 无 | 先库后事件；快照失败不得伪装成功 |

异常：HTTP 已提交、后台没启动 → 助手保持 RUNNING，Hub/Lease 证明预检仍活着；超时后 reconcile 标 INTERRUPTED。后台跑完但最终 commit 失败 → 不发虚假 done，条件 UPDATE 失败则跳过覆盖。LLM 等待期间**不得**持有数据库事务；心跳使用**另一条**短 Session。

## 1.6 Lease、Heartbeat、Replay 的联系

- **Lease**：Redis 里「这份助手消息现在由谁跑」。原子 Lua：只有 Key 不存在或 JSON 里仍是我的 `instance_id` 才能续约。
- **Heartbeat**：独立协程，不依赖模型是否吐 token。先 PostgreSQL `worker_instance_id` 条件 UPDATE，再 Redis CAS。丢了所有权就 `cancel`，停止写终态。
- **Replay**：把已经产生的 SSE 再发给重连的浏览器。不是从某个 LangGraph 节点重跑。

三者分工：PostgreSQL 是权威终态；Redis 是跨进程租约和短时事件缓冲；进程内 Hub 是本 Worker 的直播间。

## 1.7 三种持久化恢复

| 场景 | 后台还在跑？ | 客户端做什么 | 会不会重跑 Agent |
|---|---|---|---|
| 刷新 / 短暂断网 / 切走再回来 | 是 | 用原 `conversation_id` + `message_id` 订阅，Replay 补洞 | 否 |
| 已经完成但没收到 done | 否 | 读数据库最终回答 | 否 |
| 进程被杀，任务没跑完 | 否 | 显示中断，提供安全重试 | 不从原模型位置续跑；重试是新消息 |

审批图 / 业务 Workflow 使用 `AsyncPostgresSaver`，`thread_id` 为 `action-execution:{id}` / `business-workflow:{id}`。那是 HITL 中断恢复，**不要和普通 Chat 混淆**。

## 1.8 实际业务操作

1. 打开 Copilot 会话，发送「查询 ERP 数据，哪个销售订单金额最大？」。
2. AUTO 不得误入订单审查 Skill 去要 `order_id`；应走金额排序只读工具。
3. 发送「分析近期售后情况」→ 助手要时间范围 → 回复「最近30天」→ 后台必须带着原任务+确认日期，而不是把「最近30天」当成新查询。
4. 再发送「查询销售订单中金额最大的订单」→ 必须是新任务，旧售后 Pending 不得抢占。
5. 执行中刷新页面 → 同一条助手消息继续出字，不出现第二条用户消息。
6. 点取消 → 状态 CANCELLED，工具停止，不把断订阅当成取消。

售后工具若还不支持某种列表查询，那是业务能力缺口，不要记成 V16 Runtime 失败。

## 1.9 核心面试问题（口语提纲）

完整题库见文末「面试总结」。第一层记住五句：

1. 持久化执行是为了 HTTP 结束之后后台仍能安全跑完，不是为了做长期记忆。
2. 旧 Runtime 不能传给后台，因为它绑着即将关闭的 Session、Token 和 ORM。
3. 有 Lease 还要 Heartbeat，因为模型可能几十秒不吐字，租约必须独立续。
4. Lease 不能单独保证绝不重复执行，还要 PostgreSQL fencing 和副作用工具幂等。
5. Replay 补发已有事件；Checkpointer 才能从 Graph 节点恢复。普通 Chat 没有后者。

---

# 第二层：核心实现

## 2.1 修改前与修改后

修改前：测试传 `bound_runtime`，生产传 `None`；心跳和 Graph 共用 Session；Hub 按 message_id 复用，可能把旧 cancel 带到新请求。

修改后：一律 `PreparedExecutionContext`；后台 `open_run_session`；心跳独立 Session；Hub 只复用同一 `request_id` 且未取消的 Run；预检阶段保持 `preparing` 心跳直到执行心跳启动。

## 2.2 真实源码调用链

每一步都存在于当前仓库，未编造文件名。

1. `apps/copilot/src/pages/CopilotPage.tsx` `send`  
   调用者：用户点发送。输入：原文。操作：生成 `clientRequestId`（新问题新 ID；Token 刷新重放同一 ID）。下一步：`streamChat`。无 DB。

2. `apps/copilot/src/api/chat.ts` `streamChat`  
   调用者：页面。输入：`conversation_id`、`message`、`client_request_id`。操作：POST `/api/v1/conversations/{id}/messages`。下一步：SSE。

3. `services/copilot/app/api/v1/conversations.py` `send_conversation_message`  
   调用者：FastAPI。原样转到 `chat_stream`。

4. `services/copilot/app/api/v1/chat.py` `chat_stream`  
   调用者：路由。输入：ChatRequest + IAM 上下文。操作：配额、MCP 预检。下一步：`PersistentChatService.prepare`。HTTP Session。

5. `services/copilot/app/services/persistent_chat.py` `prepare`  
   调用者：`chat_stream`。输入：会话、原文、幂等 ID。操作：锁会话、查重、写用户/助手 RUNNING。返回 `PersistentTurn`。提交 HTTP 事务。

6. `services/copilot/app/services/chat_run.py` `ensure_live_run`  
   调用者：`chat_stream`。输入：Turn + Auth。操作：登记 Hub，`phase=preparing`，Redis SET 租约。返回 `ChatLiveRun`。写 Redis。

7. `services/copilot/app/api/v1/chat.py` `_prepare_with_intent`  
   调用者：`chat_stream`。输入：用户句、Runtime。操作：售后补参 / Intent / Skill 选版。可能 `complete_without_run` 后直接 done。HTTP Session。

8. `services/copilot/app/execution/context.py` `capture_prepared_context`  
   调用者：`chat_stream`。输入：Turn、Auth、Runtime、SkillSession。操作：抽出可序列化字段，丢弃 Token/Session。返回 `PreparedExecutionContext`。内存。

9. `services/copilot/app/services/chat_run.py` `start_persistent_run`  
   调用者：`chat_stream`。输入：契约。操作：测试 `await _execute`，生产 `create_task(_execute)`。锁只保护 Hub 登记。

10. `services/copilot/app/services/chat_run.py` `_execute`  
    调用者：上一步。输入：契约 + Auth（Token 仅在内存）。操作：`open_run_session` → `_runtime_from_auth` → `apply_constraint_intersection` → `reload_prepared_skill`。独立后台 Session。

11. `services/copilot/app/execution/reload.py` `reload_prepared_skill`  
    调用者：`_execute`。输入：固定 version_id。操作：校验租户/用户/会话归属后重载。不得改成 latest。后台 Session。

12. `services/copilot/app/services/persistent_chat.py` `events`  
    调用者：`_execute`。输入：Turn、Runtime。操作：创建 AgentRun 并 commit；流式 Graph；条件写终态。后台 Session。

13. `services/copilot/app/graph/workflow.py` `CopilotWorkflow.stream`  
    调用者：`events`。输入：history + Runtime。操作：agent ↔ tools。`compile()` **无** checkpointer。无 DB。

14. `chat_run.append_event_stream` / `publish`  
    调用者：`_execute` 事件循环。操作：Hub 直播 + Redis Stream。写 Redis。

15. `GET .../messages/{id}/events` → `subscribe_conversation_message`  
    调用者：刷新后的前端。输入：`after`。操作：`prepare_subscribe` 核对归属与终态，再 `subscribe` Replay。读 PG + Redis。

## 2.3 最值得学习的 5 个文件

按这个顺序读，不要同时打开几十个文件。

1. `services/copilot/app/api/v1/chat.py`  
   掌握：`chat_stream`、`_prepare_with_intent`、`_runtime_from_auth`、`capture_prepared_context` 的调用点。看清 HTTP 在哪里结束。

2. `services/copilot/app/execution/context.py`  
   掌握：`PreparedExecutionContext` 字段、`capture_prepared_context`、`apply_constraint_intersection`。权限只能求交。

3. `services/copilot/app/services/chat_run.py`  
   掌握：`ensure_live_run`、`start_persistent_run`、`_execute`、`touch_lease`、`probe_lease`、`subscribe`、独立心跳。这是 V16 的心脏。

4. `services/copilot/app/services/persistent_chat.py`  
   掌握：`prepare`、`events`、`still_running`、`complete_without_run`、`_record_event`。事务和终态 fencing 在这里。

5. `services/copilot/app/execution/reload.py`  
   掌握：`reload_prepared_skill`。固定版本、归属校验。

辅助：`graph/workflow.py` 只看 `AgentRuntime` 和「无 checkpointer」；Knowledge 看 `services/knowledge/app/services/chat.py` 与 `chat_reconcile.py`。

## 2.4 核心方法说明

- `apply_constraint_intersection`：当前治理白名单 ∩ 预检快照。预检里有的工具，当前 IAM 没有，就不能用。
- `touch_lease`：Lua CAS。Redis 故障返回 True，改信 PostgreSQL 心跳，避免误杀自己。
- `probe_lease`：`alive` / `missing` / `unavailable`。`unavailable` 不得当成任务已死。
- `heartbeat_agent_run`：`status=RUNNING AND worker_instance_id=本进程` 才续 `lease_until`。
- `_record_event`：消息已离开 RUNNING 则不再写 tool/evidence/done，防止旧 Worker 覆盖。
- `subscribe`：先 Hub 日志，再 Redis Stream，缺口发 `replay_gap`，不断订阅不 `cancel`。

## 2.5 PostgreSQL 设计

权威表：`copilot_messages`、`copilot_agent_runs`、`copilot_agent_task_runs`、`copilot_tool_runs`、SkillRun/Plan（ecosystem）、IntentContext、Pending。

| 表 | 主键 | 关键字段 | 唯一约束 | 生命周期 |
|---|---|---|---|---|
| `copilot_messages` | `id` | `status`、`content`、`client_request_id`、`request_id`、`snapshot_event_seq` | `(tenant_id, conversation_id, client_request_id, role)` | 预检插入 RUNNING；快照更新 content；终态条件 UPDATE |
| `copilot_agent_runs` | `id` | `message_id`、`worker_instance_id`、`heartbeat_at`、`lease_until`、`event_seq` | `(tenant_id, message_id)` 一条消息一轮 Run | `events()` 才创建；心跳续 `lease_until` |
| `copilot_tool_runs` | `id` | `message_id`、`tool_call_id` | 同消息 tool_call 幂等 | 工具事件短事务 |
| Knowledge `messages` | `id` | `status` STREAMING/COMPLETED/FAILED、`client_request_id` | 部分唯一幂等 | 无 Copilot Lease；孤儿扫描收敛 |

```mermaid
erDiagram
    copilot_conversations ||--o{ copilot_messages : owns
    copilot_messages ||--o| copilot_agent_runs : traces
    copilot_agent_runs ||--o{ copilot_agent_task_runs : tasks
    copilot_messages ||--o{ copilot_tool_runs : tools
    copilot_messages ||--o{ copilot_skill_runs : skills
```

Message、AgentRun、SkillRun **不要求**整个 Agent 期间同一个长事务。阶段提交 + 条件 UPDATE + reconcile 补偿。

## 2.6 Redis 设计

| Key | 类型 | Value 示例 | TTL | 何时写/读/删 | 不可用时 |
|---|---|---|---|---|---|
| `copilot:chat-lease:{tenant}:{message}` | STRING | `{"instance_id":"pid:hex","request_id":"...","phase":"running","execution_generation":1}` | `max(30, chat_lease_seconds)` 默认 90s | 预检 SET；心跳 CAS；结束过期 | 不当成已死；改 PostgreSQL |
| `copilot:chat-events:{tenant}:{message}` | STREAM | `seq,event,data` | lease×20 | 每个 SSE；订阅 XRANGE/XREAD | 回退 PG 快照/终态 |
| `copilot:chat-cancel:{tenant}:{message}` | STRING | `1` | lease×20 | 用户取消；执行循环检测 | 本进程仍看 Hub.cancel |

不用数据库代替 Lease：跨 Worker 需要亚秒级 TTL 和原子 CAS。不用进程内存代替：多 Worker 与重启会丢。不用 Redis 保存整份 Context：里面不该有 Token，重启也不该用过期契约接着跑副作用工具。

## 2.7 运行状态流转

当前枚举，不新建同义词。

```mermaid
stateDiagram-v2
    [*] --> RUNNING: prepare 写入助手占位
    RUNNING --> COMPLETED: done 条件 UPDATE
    RUNNING --> FAILED: 模型/工具错误
    RUNNING --> CANCELLED: 用户取消接口
    RUNNING --> TIMED_OUT: 执行超时
    RUNNING --> INTERRUPTED: 丢执行者 / 进程退出后扫描
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
    TIMED_OUT --> [*]
    INTERRUPTED --> [*]: 安全重试是新消息
```

Hub `phase`：`preparing` → `running`，只描述本进程阶段，不是第二套消息状态。

Knowledge：`STREAMING` → `COMPLETED` / `FAILED`；启动与定时扫描把超过 `chat_streaming_orphan_seconds`（默认 600s）的 STREAMING 标 FAILED。

状态收敛触发：Worker 主动更新；查询订阅时 `settle_running_message`；lifespan `reconcile_all`；定时循环。无人访问时定时扫描仍会收敛，不是只在用户打开页面时才发现孤儿。

## 2.8 事务边界（对应审查问题）

1. 用户消息：HTTP `prepare` 提交。  
2. 助手消息：同一事务占位 RUNNING。  
3. RUNNING 提交：预检启动前。  
4. 预检结果提交：Intent/Skill 写完、后台启动前。  
5. 后台启动：commit 之后；测试同步 await，生产 create_task。  
6. AgentRun：`events()` 内立即 commit。  
7. ToolRun/SkillRun：事件级短事务。  
8. 最终回答：`done` 路径条件 UPDATE。  
9. SSE done：终态成功后再 publish。  
10. 异常：已提交的消息/预检保留；未提交的 Graph 回滚；丢失执行者后标 INTERRUPTED，不删证据。

## 2.9 异常恢复流程

```mermaid
flowchart TD
    丢失心跳 --> 探测租约
    探测租约 -->|alive| 保持RUNNING
    探测租约 -->|unavailable| 保持RUNNING
    探测租约 -->|missing 且无 Hub 且 PG lease 过期| 标INTERRUPTED
    用户取消 --> 写cancel键 --> Hub.cancel --> 工具停止 --> CANCELLED
    Redis事件过期 --> 读PG快照或终态 --> 必要时replay_gap
    旧Worker恢复 --> CAS失败或心跳rowcount=0 --> 停止写库和终态
```

## 2.10 关键调试断点

| 位置 | 看什么 |
|---|---|
| `chat_stream` 里 `capture_prepared_context` 之后 | `effective_task`、`skill_version_id`、`confirmed_inputs` |
| `_execute` 里 `RUNTIME_REBUILT` 日志 | 后台是否拿到同一契约 |
| `reload_prepared_skill` | 有没有改成 latest |
| `touch_lease` / `heartbeat_agent_run` | 所有权 |
| `_record_event` 的 `still_running` | 旧 Worker 是否被挡住 |
| `subscribe_conversation_message` | 重连是否走对路由 |

调试暂停：同进程 Hub 仍显示 live；生产租约仍会过期。不要靠无限延长 TTL 解决断点。浏览器应能重连或看到中断，而不是永久 loading。

---

# 第三层：深入研究

不阻塞第一、二层。

## 3.1 Lease 过期竞态

Worker A 断网停止续租 → TTL 到期 → Worker B 只有在「有安全恢复依据」时才能接手。普通 Chat 没有 Checkpointer，B **不得**盲目重跑工具。当前设计：B 把孤儿标 INTERRUPTED，让用户安全重试（新 `client_request_id`）。

## 3.2 旧 Worker 恢复后的隔离

A 恢复后：Redis CAS 失败 → `touch_lease` False → `cancel`。PostgreSQL 心跳 `rowcount=0` → 同样 `cancel`。`_record_event` 发现消息不是 RUNNING 则不写库。`finish_agent_run` 校验 `worker_instance_id`。A 不得删 B 的租约（Lua 看到别人的 `instance_id` 就 return 0）。

## 3.3 多 Worker 并发

同一 `client_request_id` 靠消息唯一约束。同一 RUNNING 消息靠 Hub + Lease + 40980。测试模式与生产都重建 Runtime，差异只在 `_execute` 是 await 还是 create_task。

## 3.4 Replay 与实时的窗口

`subscribe`：先耗尽当前 Hub log / Redis XRANGE，再挂 waiter。仍可能在「读完快照」和「挂上 waiter」之间漏一条；下一次 `after` 重连补。乱序：客户端按 `sequence` 去重，只接受更大的序号。

## 3.5 幂等

新问题：前端 `requestId()` 新 ID。网络重试 / Token 静默刷新：同一 ID 同一正文。SSE 重连走 GET events，不 POST Chat。内容不同的同一 ID：服务端冲突，不覆盖。已完成任务再 POST 同一 ID：回放 `duplicate_answer`，不重跑。

## 3.6 事件最终一致性

Redis Stream 可丢（TTL/maxlen）→ PG `content` + `snapshot_event_seq` 仍在。先推送成功再 commit 失败：本版本在 `done` 路径先写库；补快照 404 不得改成模型成功。

## 3.7 服务重启

`reconcile_all` 把失去执行者的 RUNNING 标 INTERRUPTED。不重入队普通 Chat。审批 Workflow 的 Checkpointer 仍可 `interrupt/resume`。

## 3.8 性能与扩展

心跳 10s、租约 90s。Hub log 有上限。多租户水平扩展靠 PostgreSQL 租户 Session + Redis Key 带 tenant。不要把 Context 塞进 Redis 冒充扩展。

## 3.9 Checkpointer 适用范围

| Graph | Checkpointer | 能恢复什么 |
|---|---|---|
| `CopilotWorkflow` / `MultiAgentWorkflow` | 无 | 不能从节点续跑 |
| `ActionExecutionGraph` / `BusinessWorkflowGraph` | `AsyncPostgresSaver` | HITL 审批中断后 resume |

## 3.10 当前架构不能解决的问题

- 把「最近30天」理解成业务 Task 并跨会话跟踪 → V17  
- 全局 Token Budget / 历史摘要 → V18  
- 用户偏好长期记忆 → V19+  
- 模型生成到一半，换一台机器接着同一个 token 流 → 需要 Chat Checkpointer，明确不做  
- 售后工具缺少某种列表能力 → 业务缺口，不是 Runtime 缺陷  

---

# R01～R14 审查清单（以当前源码为准）

| 模块 | 原有问题 | 当前实现 | 源码证据 | 剩余缺陷 | 优先级 | 本次是否修复 | 验证状态 |
|---|---|---|---|---|---|---|---|
| SSE 路由 | 装饰器绑错函数 | GET events 绑 `subscribe_conversation_message` | `conversations.py` | 浏览器 E2E 未跑 | P0 | 已在前期 V16 | VERIFIED（TestClient）/ 浏览器 UNVERIFIED |
| retry FK | ORM 与迁移不一致 | ORM 复合 FK | `models/conversation.py` | 真实 upgrade UNVERIFIED | P1 | 前期 | IMPLEMENTED |
| 历史工具事实 | 当当前事实 | historical_observation | `history_context.py` | 真模型 UNVERIFIED | P1 | 前期 | VERIFIED（单元） |
| SSE 游标 | F5 用错水位 | `snapshot_event_seq` + `restoreSubscribeAfter` | `chatMessages.ts` | 浏览器 UNVERIFIED | P0 | 前期 | VERIFIED（前端单测） |
| 预检孤儿 | 无 Run 只看年龄 | `ensure_live_run` + lease | `chat_run.py` `chat_reconcile.py` | 多 Worker UNVERIFIED | P0 | 前期+本次 Hub | VERIFIED（单元） |
| 心跳 | 挂 Graph 事件 | 独立协程 + 独立 Session | `_execute.owned_heartbeat` | 真断点 UNVERIFIED | P0 | **本次** 独立 Session | VERIFIED（单元） |
| Prompt 失权 | 旧知识进模型 | turn 裁剪 | `sanitize_history` | 真 IAM UNVERIFIED | P1 | 前期 | VERIFIED（单元） |
| Knowledge 重生成 | 读到未来消息 | `before_id` cutoff | `chat.py` | HTTP E2E UNVERIFIED | P0 | 前期 | VERIFIED（单元） |
| Knowledge 幂等 | 无 client_request_id | 部分唯一 + 行锁 | Knowledge 迁移 0013 | 真并发 UNVERIFIED | P0 | 前期 | VERIFIED（单元） |
| 复合 FK | Tool/Pending 归属 | 迁移 0020 | alembic | 真实 upgrade UNVERIFIED | P1 | 前期 | IMPLEMENTED |
| Token Budget | 非硬上限 | 完整 turn 不拆 | `persistent_chat._build_history` | 留给 V18 | P2 | DEFERRED | PARTIAL |
| 售后 vs V15 槽 | 互相覆盖 | 保护 origin_task；默认 DISABLED | after_sale / intent store | ENABLED 真路径 UNVERIFIED | P1 | 前期 | PARTIAL |
| 后台丢 Runtime | 仅测试传 bound_runtime | 删除该参数 | `start_persistent_run` | 真 PG Skill 终态 UNVERIFIED | P0 | 前期 | VERIFIED（签名/求交） |
| Skill 跨 Session | 旧 ORM 不落库 | 按 ID 重载 | `reload.py` | 真 PG UNVERIFIED | P0 | 前期 | IMPLEMENTED |
| confirmed_inputs 未交接 | 契约有字段预检未写入 | after_sale 写入并 capture | `after_sale.py` `context.py` | 真售后 LLM UNVERIFIED | P0 | **本次** | VERIFIED（单元） |
| Hub 串请求 | 按 message_id 复用旧 cancel | 仅同 request_id | `ensure_live_run` | — | P0 | **本次** | VERIFIED（单元+排名 HTTP） |
| Knowledge 永久 STREAMING | 仅下次请求才发现 | 启动/定时扫描 + complete 栅栏 | `chat_reconcile.py` | 真重启 UNVERIFIED | P0 | **本次** | VERIFIED（单元） |
| Redis 跨 loop | Windows 测试 Future 绑错 loop | 检测后重建客户端 | `tasks/queue.py` | — | P1 | **本次** | VERIFIED（真实 Redis CAS） |

普通 Chat PostgresSaver：**DEFERRED**（设计边界）。长期记忆：**DEFERRED**。

---

# 本次实际修复（相对已合并 V16 主体）

| 业务现象 | 根本原因 | 修改方案 | 为什么这样改 | 修改后 |
|---|---|---|---|---|
| 售后补参后后台只剩「最近30天」 | 契约声称有 `confirmed_inputs`，预检没写入 | after_sale 写入日期与来源消息，capture/apply 复制 | 最小字段补齐，不建 Task 表 | 单元断言 key 与日期存在 |
| LLM 等待时心跳与 Graph 抢同一 AsyncSession | 心跳复用执行 Session | `open_run_session` 另开短事务 | SQLAlchemy 异步 Session 非并发安全 | 源码路径分离 |
| 排名 HTTP 单测偶发 40480 | Hub 复用旧 message_id 的 cancel/seq；执行占着启动锁 | 按 request_id 隔离；锁外执行 Graph；假会话补快照不得变模型错误 | 垂直切片，不引入新抽象 | Copilot 268 passed |
| 旧 Worker 仍写 tool | 只靠 Lease，未挡 DB | 非 RUNNING 跳过写入 | fencing 必须落在权威库 | 单元 + 源码 |
| Knowledge 助手停在 STREAMING | 无租约、无扫描 | 10 分钟孤儿扫描；complete 仅 STREAMING | 不把 Copilot Agent 搬进 Knowledge | 167 passed |
| 真实 Redis 测试 Event loop is closed | 单例客户端绑 TestClient 的 loop | loop 变更时重建 | 测试与 Windows 热重载都需要 | CAS 测试通过 |

---

# T01～T20 验证矩阵

| 编号 | 场景 | 前置 | 入口 | 预期 | 实际（本机 2026-12-15） | 结果 |
|---|---|---|---|---|---|---|
| T01 | 正常发送 | mock 模型 | POST messages / chat | 回答落库 | HTTP 单测绿 | VERIFIED（单测） |
| T02 | 售后补参 | Pending COLLECTING | 回复最近30天 | effective_task 含原任务+日期 | capture 单测；lifecycle 补参测 | VERIFIED（单测）/ 真模型 UNVERIFIED |
| T03 | Skill 固定版本 | 预检选定 version_id | 后台 reload | 不换成 latest | reload 源码 | IMPLEMENTED / PG UNVERIFIED |
| T04 | 相同请求并发 | 同一 client_request_id | 双 POST | 不双跑 | 唯一约束 + prepare | VERIFIED（单测） |
| T05 | 执行中刷新 | Hub live | GET events | 重订原消息 | 路由+游标单测 | UNVERIFIED（浏览器） |
| T06 | 关闭页面 | 生产 create_task | 断订阅 | 后台继续 | `subscribe` 不断开不 cancel | VERIFIED（单元：unsubscribe 不 cancel） |
| T07 | 断网恢复 | Redis 仍有流 | after=N | 补洞 | subscribe 去重单测 | UNVERIFIED（浏览器） |
| T08 | 未收到 done | 消息 COMPLETED | 详情+events | 读库 | prepare_subscribe | UNVERIFIED（浏览器） |
| T09 | Redis 过期 | Stream 空、PG 有正文 | events | replay_gap 或快照 | 源码分支 | IMPLEMENTED / 联调 UNVERIFIED |
| T10 | 执行中重启 | RUNNING 无执行者 | lifespan reconcile | INTERRUPTED | reconcile 单测 | UNVERIFIED（真重启） |
| T11 | Lease 过期旧 Worker 恢复 | 外 instance_id | touch_lease | CAS False，不覆盖 | **真实 Redis 通过** | VERIFIED（Redis） |
| T12 | 多 Worker | 两进程 | 同 message | 单一有效执行 | 逻辑+CAS | UNVERIFIED（两进程） |
| T13 | LLM 超时 | timeout 开启 | Graph | TIMED_OUT 清理 | 源码 50482 | IMPLEMENTED |
| T14 | 用户取消 | RUNNING | POST cancel | CANCELLED | cancel 接口 | VERIFIED（既有测） |
| T15 | Token 过期 | 同一 client_request_id | 静默刷新 | 不插新消息 | auth-session 前端测 | VERIFIED（前端）/ 真 IAM UNVERIFIED |
| T16 | 跨租户恢复 | 他租户 message_id | GET events | 404 | require_message 租户条件 | VERIFIED（单元路径） |
| T17 | 旧 Pending 遇新任务 | 售后 Pending + 金额最大 | AUTO chat | 不抢占 | `test_existing_pending_auto_chat_entry_switches_to_rank` | VERIFIED（HTTP 单测） |
| T18 | PG 异常 | commit 失败 | done | 无虚假成功 | 条件 UPDATE / 不发假 done | IMPLEMENTED / 真 PG BLOCKED |
| T19 | Redis 不可用 | RedisError | 执行/回收 | 降级 PG，不误杀 | probe unavailable | VERIFIED（单元） |
| T20 | Knowledge 中断 | STREAMING 超时 | reconcile | FAILED | fail_stale_streaming 单测 | VERIFIED（单元）/ 真重启 UNVERIFIED |

副作用 ERP 工具：本轮使用 Fake/MockTransport，**未**对真实业务库做写操作。

---

# 测试结果（本机，2026-12-15）

| 命令 | 结果 | 含义 |
|---|---|---|
| `uv run --directory services/copilot pytest tests -q --tb=line` | **268 passed, 16 skipped** | 单元 + HTTP 单测通过。16 skip 主要为未配置 `COPILOT_TEST_DATABASE_URL` 的 Postgres 集成，以及未配置 `COPILOT_V14_LIVE_*` 的真模型 |
| `uv run --directory services/knowledge pytest tests -q --tb=line` | **167 passed** | 含 STREAMING 栅栏与孤儿扫描 |
| 真实 Redis `test_real_redis_lease_cas_keeps_foreign_owner` | **通过** | 本 Worker 可写租约，不得覆盖 `other-worker` |
| `pnpm --filter @neorvion/copilot test` | **89 passed / 22 files** | 含 `restoreSubscribeAfter`、幂等 body |
| `pnpm --filter @neorvion/knowledge test` | **22 passed / 5 files** | 前端单测 |
| Copilot Postgres `_test` | **BLOCKED** | `COPILOT_TEST_DATABASE_URL` 未设置 |
| Alembic upgrade | **未执行** | 按要求不自动迁生产库 |
| 浏览器 E2E | **BLOCKED** | 本轮无前端行为改动；未开页面点选 |
| 多 Worker 双进程 | **BLOCKED** | 未拉起两个 uvicorn |
| 真实 LLM / 真实 ERP 写 | **BLOCKED / 禁止** | 写路径不用真实业务数据验证重复执行 |

不得把 Mock 通过写成生产验收通过。

可直接执行的 BLOCKED 命令：

```bash
# 隔离库名称必须以 _test 结尾
set COPILOT_TEST_DATABASE_URL=postgresql+psycopg://.../neorvion_copilot_test
uv run --directory services/copilot pytest tests/test_postgres_integration.py tests/test_v14_skill_postgres_integration.py -q --tb=line

# 浏览器：登录后打开 /chat/:conversationId，发送排名问题，执行中 F5
# 多 Worker：两个 copilot 进程同一 Redis/PG，对同一会话并发 POST 同一 client_request_id
```

---

# 面试总结（结合本仓库）

每个模块 6 题。按口语答，不要背函数名堆砌。

## 执行上下文与 Runtime

1. **为什么需要持久化执行？** HTTP 必须先返回流，预检和模型不能共用一个即将关闭的请求。  
2. **原架构真实问题？** 测试传 Runtime、生产丢 Runtime；SkillRun 绑旧 Session。  
3. **PreparedExecutionContext 解决什么？** 只传递程序确认的数据，不传递对象图。  
4. **为什么不能传旧 Runtime？** 里面有 Session、Token、断开回调，请求结束后全部失效。  
5. **契约存在哪？** 本进程内存；可序列化但不默认进 Redis。重启后靠 PG 终态，不靠这份契约续跑。  
6. **权限为什么求交？** 预检时有的工具，执行时 IAM 可能已收回；快照不能当新授权。

## Session 与事务

1. **后台为什么独立 Session？** HTTP Session 在预检 commit 后关闭；跨 Session 操作 ORM 是静默不写库。  
2. **会不会整个 Agent 一个长事务？** 不会。阶段提交。LLM 期间不持锁。  
3. **心跳为什么另开 Session？** 与 Graph 并发 commit 会破坏 SQLAlchemy 异步会话。  
4. **HTTP 成功后台失败？** RUNNING 保留，Lease/Hub 或超时后 INTERRUPTED。  
5. **如何避免先 SSE 成功后库失败？** done 先条件 UPDATE，失败不宣称成功。  
6. **Message 与 SkillRun 不一致？** 后台按 ID 重载后同一阶段写终态；旧对象禁止再 commit。

## Lease / Heartbeat / 并发

1. **Lease 和分布式锁？** 锁常用于临界区；租约带 TTL 和持有者，适合长任务。我们用 CAS 续约而不是一直占锁。  
2. **为什么还要 Heartbeat？** 模型可能长时间无事件，不能靠 token 续租。  
3. **为什么 Lease 不能保证绝不双跑？** 网络分区下双方都可能自以为持有；必须 PG fencing。  
4. **旧 Worker 如何隔离？** instance_id CAS + worker_instance_id 条件 UPDATE + 非 RUNNING 拒绝写入。  
5. **Redis 挂了怎么办？** `unavailable` 不回收；继续信 PG `lease_until`。  
6. **调试会不会变成永久租约？** 开发机 Hub 保活；生产 `is_production` 仍超时。

## SSE / Replay / 恢复

1. **Replay 和 Checkpointer？** Replay 重放字节；Checkpointer 恢复图状态。Chat 只有前者。  
2. **重连会不会 POST 新消息？** 前端 GET events，guard 不是新的 client_request_id。  
3. **seq 作用域？** 单条助手消息内单调。  
4. **Redis 空了？** 读 PG 正文和终态；必要时 `replay_gap`。  
5. **为什么重启不能恢复所有 Agent？** 没有 Chat Checkpointer，半截工具副作用不安全。  
6. **如何证明有效？** 路由绑定测试、游标单测、真实 Redis CAS、unsubscribe 不 cancel。

## 幂等 / 取消 / 状态

1. **新问题 vs 重试 ID？** 新问题新 UUID；刷新 Token 重放旧 ID。  
2. **取消 vs 断订阅？** 取消走独立接口；SSE 断开只结束生成器。  
3. **40980？** 同会话已有活跃生成。  
4. **孤儿谁收？** reconcile 循环 + 订阅时 settle。  
5. **旧 Pending 抢新任务？** 完整新问题走 NEW_TASK，排名 HTTP 单测覆盖。  
6. **如何证明？** 268/167/89/22 单测 + Redis CAS；PG/浏览器/多 Worker 仍要环境。

---

# 附录 A：六条历史回放场景（2026-12-10 起保留）

见原第 13 节。场景一～六的源码要点仍然成立；场景一因本次 `confirmed_inputs` 写入而从「字段存在」变为「预检真正赋值」。

# 附录 B：数据库迁移（未在本窗口 upgrade）

| 服务 | 文件 | 内容 |
|---|---|---|
| Copilot | `alembic/versions/20261210_0020_v16_execution_constraints.py` | snapshot_event_seq；复合唯一/FK |
| Knowledge | `alembic/versions/20261210_0013_v16_chat_idempotency.py` | client_request_id、regenerate_of |

# 附录 C：版本边界

允许：修执行缺陷、状态收敛、并发、幂等、SSE、交接、事务、必要迁移与 Redis、测试与文档。  
不允许提前做：V17 Task 模型、V18 Context Builder、V19～V21 长期记忆、普通 Chat PostgresSaver。
