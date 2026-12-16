# V16 执行可靠性最终验收

日期：2026-12-15。仓库：`D:\learn\myProject\neorvion-erp`。

本文是 V16 的**官方学习文档与版本验收记录**。调试向导见 [v16-learning-guide.md](v16-learning-guide.md)。问题记录：[questions/0012-execution-context-memory-architecture.md](questions/0012-execution-context-memory-architecture.md)。审查原文第 1～21 节仍在 [agent-memory-and-context-management.md](../architecture/agent-memory-and-context-management.md)，第 22 节只追加对照，不覆盖原缺陷。

`docs/versions/v16.md` 记录的是腾讯云部署，与本次 Copilot/Knowledge 执行可靠性不是同一件事。

**最终源码核实：普通 Chat 已实现消息/运行状态持久化与 SSE Replay，未实现 Graph Checkpoint 持久化、执行上下文整包持久化或 Worker 重启后自动续跑。** 启动扫描器实现的是孤儿状态收敛。不能据此宣称完整断点恢复已经验收；是否结束版本应依据上述能力边界决定。本文保留前期正确内容，新增核实章节提供当前源码行号与本轮验证证据。前期验收矩阵与修复记录仅作历史记录；本轮能力判断与验证状态以文末最终源码核实为准。

---

## 验收结论

| 问题 | 结论 |
|---|---|
| V16 实际完成了什么？ | 预检交接、后台独立 Session、Lease/Heartbeat、消息与运行状态持久化、SSE Replay 等已有实现；不能扩大为普通 Chat 跨进程断点续跑。 |
| 是否已经证明执行互斥与恢复完整可靠？ | **没有。** 多 Worker、真实崩溃实验未验证；部分 fencing 和扫描逻辑仍有边界，见最终核实章节。 |
| 哪些限制属于 V16 正常设计边界？ | 普通 Chat 无 PostgresSaver；服务重启后不从模型 token 续跑；Replay ≠ 重新执行；Knowledge 不使用 Copilot 后台 Agent。 |
| 哪些问题留给 V17 或后续？ | 业务 Task / TaskResolver（V17）；Context Builder / Token Budget（V18）；长期记忆（V19～V21）。 |
| 当前是否具备真实环境验收证据？ | 前期记录声称单元/HTTP 与 Redis CAS 通过；本轮仅复核选取的 36 项单元/HTTP 测试。PostgreSQL、Redis、ERP、Copilot 本地默认端口均不可达，真实恢复实验 BLOCKED。历史记录不等于本轮验收。 |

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
    D --> E["通过内存交接预检结果，HTTP Session 按依赖生命周期关闭"]
    E --> F["后台用新的数据库连接，按契约重建执行环境"]
    F --> G["后台按固定 Skill 版本重载，权限只能收窄"]
    G --> H["领取租约，开始独立心跳"]
    H --> I["调用模型与只读工具，边执行边发 SSE"]
    I --> J["事件写入回放缓存，答案前缀定期落库"]
    J --> K["同一后台连接写入最终回答和运行终态"]
    K --> L["发送 done，停止心跳；Redis 租约等待 TTL 到期"]
    M["浏览器刷新或短暂断网"] --> N["不重新发送用户消息"]
    N --> O["用原会话、原助手消息重连"]
    O --> P["先补发已有事件，再接实时事件"]
    Q["进程被杀掉"] --> R["启动扫描把孤儿标为中断"]
    R --> S["页面显示已中断，允许安全重试，不假装接着模型往下跑"]
```

## 1.4 PreparedExecutionContext 的作用

它是 HTTP 预检到后台的**任务语义与约束契约**。当前通过进程内存传递；可序列化，但没有整包写入 PostgreSQL 或 Redis 的路径。另有 `turn`、`auth`、配额对象等内存参数一起传递，因此不能把它理解为唯一传入后台的对象。

里面有：租户/用户/会话/消息 ID、原始用户句、程序确认的 `effective_task` 和 `confirmed_inputs`、固定 `skill_version_id`、工具白名单快照、预算、预检事件、`execution_generation`。

里面没有：Access Token、API Key、HTTP Request、AsyncSession、ORM 实例。

服务重启后**不能**从这份内存契约恢复执行。重启后能恢复的是 PostgreSQL 里已经提交的消息和终态，以及 Redis 里尚未过期的事件流。那是「恢复展示」，不是「恢复 Agent」。

## 1.5 Session 隔离与事务边界

| 步骤 | 何时发生 | 哪个 Session | 提交时机 |
|---|---|---|---|
| 用户消息 + 助手 RUNNING 占位 | HTTP `prepare` | HTTP | 预检开始前 |
| Intent / Pending / Skill 预检 | HTTP `_prepare_with_intent` | HTTP | 各服务自行提交，不能声称存在统一的上下文整包提交 |
| RUNNING 对客户端可见 | `prepare` commit 之后 | HTTP Session 尚未必关闭 | 后台启动前 |
| 后台任务启动 | `start_persistent_run` | 无 DB | HTTP 返回 StreamingResponse 前后 |
| AgentRun 创建 | 后台 `events()` 开头 | 后台 | 立即 commit，预检窗口没有 AgentRun |
| ToolRun / 答案快照 | Graph 过程中 | 后台短事务 | 工具事件提交或周期性快照；SkillRun 在生命周期方法中更新 |
| 最终回答 | `done` 或失败/取消 | 后台 | 条件 UPDATE，仅当仍 RUNNING |
| SSE done | 终态写入之后 | 无 | 先库后事件；快照失败不得伪装成功 |

异常：HTTP 已提交、后台没启动 → 助手保持 RUNNING，Hub/Lease 可证明预检仍活着；无执行者且租约失效后 reconcile 标 INTERRUPTED。后台跑完但最终 commit 失败 → 不发成功 done。心跳使用另一条短 Session；这不等于已证明执行 Session 在所有 LLM 等待期间均无隐式事务。

## 1.6 Lease、Heartbeat、Replay 的联系

- **Lease**：Redis 里「这份助手消息现在由谁跑」。原子 Lua：只有 Key 不存在或 JSON 里仍是我的 `instance_id` 才能续约。
- **Heartbeat**：运行期独立协程，不依赖模型是否吐 token。先 PostgreSQL `worker_instance_id` 条件 UPDATE，再 Redis CAS。丢所有权后置 cancel；状态检查与工具执行不是原子事务，不能据此保证所有迟到副作用被阻止。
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
   调用者：`chat_stream`。输入：Turn + Auth。操作：登记 Hub，`phase=preparing`，Redis Lua CAS 写租约。返回 `ChatLiveRun`。写 Redis。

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

13. `services/copilot/app/graph/multi_agent.py` `MultiAgentWorkflow.stream`
    调用者：`events`。`get_workflow()` 返回这一外层图；路由后由 `_single` 或 `_run_specialist` 复用 `CopilotWorkflow.stream`。外层及内层 `compile()` 均无 checkpointer。详见最终核实调用链。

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

Redis 提供跨 Worker 可见的带 TTL 租约与短时事件流；数据库也可以实现租约，当前实际上同时维护 PG `lease_until`。进程内存不能跨进程共享。当前 Context 本身不含 Token；未持久化它是现有实现事实，不能由此推导出“任何执行契约都不应持久化”。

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
4. 预检数据：由各业务服务自行提交；没有整包 Context 的统一落库提交。
5. 后台启动：初始消息 prepare commit 之后；测试同步 await，生产 create_task。
6. AgentRun：`events()` 内立即 commit。  
7. ToolRun：事件级提交；SkillRun：生命周期方法更新，不是每个工具事件统一提交。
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

A 恢复后：运行期 Redis CAS 失败或 PostgreSQL 心跳 `rowcount=0` 会设置 `cancel`。`_record_event` 检查消息状态，`finish_agent_run` 检查 owner；但这些不构成所有工具副作用的原子 fencing。没有主动删除 Lease 的代码，Lua 只负责写入/续约，不能描述成 compare-and-delete。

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

- 把「最近30天」理解成业务 Task 并跨会话跟踪 → **V17 已在 Copilot 会话内落地**（见 [v17-business-task-memory.md](v17-business-task-memory.md)）；跨会话长期记忆仍不是 V17
- 全局 Token Budget / 历史摘要 → V18  
- 用户偏好长期记忆 → V19+  
- 换进程从已提交 Graph 步骤恢复 → 普通 Chat 未接 Checkpointer，也无恢复调度；即使补上 Checkpointer，也不能恢复已经丢失的远端模型 token 连接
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

# 前期实际修复记录（本轮仅审查，未修改业务代码）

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

# 前期测试记录（原文保留，本轮未全部重跑）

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
2. **会不会整个 Agent 一个长事务？** 主流程阶段提交；仍应审查异步 Session 的隐式事务，不能由独立心跳推导出任何等待期间均无事务。
3. **心跳为什么另开 Session？** 与 Graph 并发 commit 会破坏 SQLAlchemy 异步会话。  
4. **HTTP 成功后台失败？** RUNNING 保留，Lease/Hub 或超时后 INTERRUPTED。  
5. **如何避免先 SSE 成功后库失败？** done 先条件 UPDATE，失败不宣称成功。  
6. **Message 与 SkillRun 不一致？** 后台按 ID 重载后同一阶段写终态；旧对象禁止再 commit。

## Lease / Heartbeat / 并发

1. **Lease 和分布式锁？** 锁常用于临界区；租约带 TTL 和持有者，适合长任务。我们用 CAS 续约而不是一直占锁。  
2. **为什么还要 Heartbeat？** 模型可能长时间无事件，不能靠 token 续租。  
3. **为什么 Lease 不能保证绝不双跑？** 网络分区和检查/执行窗口仍存在，需原子 ownership 条件、业务幂等与对账；当前不能声称完整 fencing 已验收。
4. **旧 Worker 如何隔离？** 当前有 instance_id CAS、owner 条件心跳和消息 RUNNING 检查；终态和工具路径的所有权控制仍有边界，见最终核实。
5. **Redis 挂了怎么办？** 运行者继续尝试 PG 心跳；扫描器遇 unavailable 直接保留 RUNNING，即使 PG lease 失效也可能延迟收敛。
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
V16 冻结时不允许提前做：V17 Task 模型、V18 Context Builder、V19～V21 长期记忆、普通 Chat PostgresSaver。V17 现已另文交付，见 [v17-business-task-memory.md](v17-business-task-memory.md)。

---

# 2026-12-15 最终源码核实：普通 Chat 的持久化边界

本节核对当前工作树，行号以本轮源码为准。所有 `app/…` 路径均相对于 `services/copilot/`；前端路径相对于仓库根目录。本轮只改本文档，没有业务代码、迁移或 Git 写操作。ORM/迁移/依赖 DDL 核实不等于已连接数据库核实实际部署 Schema。

## 第一层：先把完整过程讲清楚

### 一个真实支持的案例

用户问题：“查询销售订单 SO2026000004，并查询 SKU0000000006 的库存，综合分析订单与库存。”订单号和 SKU 是示例输入，必须确认其属于当前测试租户；本文不声称这些记录现在仍存在，也不虚构数量或执行结果。

选 `skill_mode=NONE`，避免测试被 AUTO Skill 补参改变路径。当前支持的工具和合法参数如下；调用顺序由模型决定，不保证自然语言一定产生固定顺序：

| 工具注册名 | 参数示例 | 实际下游请求 | 输出用途 |
|---|---|---|---|
| `list_sales_orders` | `{"order_no_exact":"SO2026000004","page":1,"page_size":1}` | GET `/api/v1/sales-orders`，参数由 Schema 补默认排序 | 获得真实整数订单主键；不能从订单编号推断 ID |
| `get_sales_order` | `{"order_id":123}`，123 必须替换成上一步真实 id | GET `/api/v1/sales-orders/123` | 明细核对，按实际返回行确认 SKU |
| `get_inventory` | `{"sku_code":"SKU0000000006","page":1,"page_size":20}` | GET `/api/v1/inventory` | 在库、预占、可用量；需要指定仓库时加真实 `warehouse_id` |

注册位置：`app/tools/registry.py:214` 的 `build_tool_registry`（219/227/249）；参数模型：`app/tools/schemas.py:14/18/48`。`ToolSpec.execute:154` 将 detail 参数拼路径，再调用 `ErpApiClient.get`（`app/erp/client.py:43` 构造认证与租户 Header）。订单列表返回示例结构为 `{"items":[{"id":123,"order_no":"SO2026000004"}],"total":1,…}`，仅为字段示意，不是本轮实测数据。

`sales_agent` 注册在 `app/agents/registry.py:65`，允许订单工具；`inventory_agent` 在 94，允许 `get_inventory`。外层 Multi-Agent 可并行查询两个已明确给定的条件，然后综合。若“先从订单发现未知 SKU，再查库存”，必须有顺序数据依赖；当前并行 specialist 都先收到原查询，不能假设库存 Agent 自动等销售 Agent 返回 SKU。本轮用显式 SKU 避免虚构依赖传递能力。

### 图一：正常任务执行

下面先用“办一张查询工单”的方式读图：PostgreSQL 是工单档案，记录谁问了什么、哪些调用有记录、最后成败；Redis 是短期直播缓存和存活标志；asyncio Task 是真正留在 Python 进程里执行工作的协程；LangGraph 决定下一步调用模型还是工具。**当前普通 Chat 没有把 Graph 的工作进度保存进 PostgreSQL，所以工单档案还在，不代表执行人员重启后知道从哪个 Graph 步骤继续。** Redis 并不拉取或调度这份普通 Chat Task。

```mermaid
flowchart TD
    A["发送订单号和 SKU 查询"] --> B["校验身份，锁会话，写两条消息"]
    B --> C["登记本进程任务和预检租约"]
    C --> D["识别任务、检查 Skill 与权限"]
    D --> E["把执行契约通过内存交给后台"]
    E --> F["后台用独立 Session 重建执行环境"]
    F --> G["创建运行记录，启动独立心跳"]
    G --> H{"选择执行模式"}
    H -->|Single| I["模型依次决定调用订单和库存工具"]
    H -->|Multi| J["销售与库存 Agent 查询，汇总结果"]
    I --> K["记录工具摘要、证据并推送事件"]
    J --> K
    K --> L["提交最终答案和运行终态"]
    L --> M["发送 done，停止心跳，租约自然过期"]
```

### 图二：PostgreSQL、Redis 与 Graph 数据流

```mermaid
flowchart TD
    A["HTTP 预检与任务准备"] --> B["PostgreSQL：会话、消息和部分业务预检记录"]
    A --> C["进程内存：执行契约、认证参数和 Task"]
    C --> D["普通 Chat Graph：模型与工具循环"]
    D --> E["PostgreSQL：运行记录、工具摘要、证据、回答"]
    D --> F["Redis：Lease、事件 Stream、取消标记"]
    E --> G["浏览器重读消息与终态"]
    F --> H["浏览器按 sequence 重放事件"]
    I["审批或独立业务 Graph"] --> J["PostgreSQL：checkpoints、blobs、writes"]
    J --> I
```

普通 Chat Graph 没有通往 `checkpoints` 的边。Redis 的 `data` 是 SSE 数据，不是 Graph State；数据库的 `protocol_data` 也没有被恢复器转回 Graph。

### 图三：当前真实的服务崩溃处理

```mermaid
flowchart TD
    A["第一个工具已返回，进程崩溃"] --> B["Task、Graph State、内存契约与 Token 丢失"]
    B --> C["已提交数据库记录保留，Redis 等待过期"]
    C --> D["新服务启动扫描，之后定时扫描"]
    D --> E{"还能证明执行者存活吗"}
    E -->|Hub 或有效租约| F["暂保留 RUNNING，下轮再查"]
    E -->|Redis 不可用| G["保守保留 RUNNING，可能延迟收敛"]
    E -->|无 Hub 且租约失效| H["消息与运行标记 INTERRUPTED"]
    H --> I["取消仍 RUNNING 的工具和子任务记录"]
    I --> J["页面读取中断状态和已有摘要"]
    J --> K["用户安全重试：新助手消息，重新执行查询"]
```

**问题 7 的答案：不会自动继续，也不会自动从头跑。** 默认等 Redis/PG 租约到期后扫描标记 `INTERRUPTED`；用户允许的安全重试才重新执行。已完成工具不被扫描改成失败，但崩溃前尚未提交的完成事件可能仍显示 RUNNING，之后被改 CANCELLED。审批中断的恢复与此不同。

## 第二层：核心实现与逐项证据

### 按时间看同一案例的 14 个数据变化

以下 ID（tenant=7、conversation=26、用户消息=171、助手消息=172、AgentRun=51）只是解释各字段关系的示例；工具主键和结果必须来自真实查询，不是本轮环境实测。

1. **前端把一句话变成请求。** `apps/copilot/src/pages/CopilotPage.tsx:517 send` 调 `apps/copilot/src/api/chat.ts:58 streamChat`。输入是订单号/SKU/原文，输出 POST `/api/v1/conversations/26/messages`，body 为 `{"client_request_id":"v16-example-0001","message":"查询销售订单 SO2026000004，并查询 SKU0000000006 的库存，综合分析订单与库存","skill_mode":"NONE"}`。tenant 和 Token 在 Header 中，conversation_id 在路径中。下一步交给后端会话路由；没有把浏览器聊天列表整个上传当运行状态。

2. **后端先登记这轮问答。** `app/api/v1/conversations.py:141 send_conversation_message` 转 `app/api/v1/chat.py:356 chat_stream`，389 调 `PersistentChatService.prepare`（`app/services/persistent_chat.py:42`）。输入会话/原文/幂等 ID，锁会话并查重；`app/repositories/conversations.py:513 begin_turn` 建用户消息和助手 RUNNING 占位，prepare:98 commit。输出 `PersistentTurn(conversation_id=26,message_id=172,history=[…用户原文…])`，171/172 保存在 PG，history 为本次内存副本。下一步登记预检存活标志。

3. **预检先辨认和限制任务，不让模型随便做。** `chat.py:410` 调 `chat_run.ensure_live_run:448`，Hub 登记 live 并启动预检续租；420 调 `_prepare_with_intent:703`，先处理售后补参，再 `resolve_chat_intent:733`，然后 `prepare_chat_skill:763`。输入原文、近期已完成历史、身份与 skill_mode，输出可能是澄清、固定 Skill 会话或 None，以及 intent resolution。NONE 表示不用 Skill，不代表绕过所有意图/售后/权限预检；V15 是否启用还看配置。此例目标是普通工具查询，不强求选中某个 Skill；若缺参而提前结束，complete_without_run 保存澄清答案，不会启动 Agent。下一步把确认的内容装成契约。

4. **把任务说明装进 PreparedExecutionContext。** `chat.py:486` 调 `app/execution/context.py:125 capture_prepared_context`。输入是当前 turn/auth/runtime/skill_session，输出包含 `request_id,client_request_id,tenant_id,user_id,conversation_id,assistant_message_id`，任务字段 `original_message,effective_task,confirmed_inputs,source_message_ids,intent_resolution`，Skill 字段 `skill_mode,explicit_skill_key,skill_kind,skill_id,skill_version_id,skill_run_id,execution_plan_id,plan_step_ids,validated_input,skill_agent_groups,selection_snapshot`，约束字段 `allowed_agents,allowed_tools,max_model_calls,max_tool_calls,allow_multi_agent,agent_name,agent_task_id,forbid_write_tools,blocked_tools,preflight_events`，以及 `schema_version,history_cutoff_message_id,execution_generation,prepared_at,skip_intent`。`user_message_id` 有定义但当前 capture 没赋值，通常保持 None，不能假设是171。此例 skill_kind=none、Skill ID 为空；effective_task 可为空，不能把“字段存在”当作每次有值。**整包只在内存中**，交给下一步 Task。

5. **哪些进 PostgreSQL，哪些只是局部快照？** 此时已确认落库的是会话与两条消息；预检可能另写 Pending、Intent、SkillRun 等业务行，由各服务自行提交。进入执行后还会写 AgentRun、AgentTaskRun、ModelCall、ToolRun、Evidence、答案快照及终态。`PersistentChatService.events:278/281` 才创建并提交 AgentRun=51，所以预检期间可能根本没有 AgentRun。PG 里没有 PreparedExecutionContext 整包，也没有普通 Chat 的 thread_id。下一步后台从内存契约重建 Runtime，并不是从这些行恢复 Graph。

6. **哪些进 Redis？** `app/services/chat_run.py:155 touch_lease` 写 `copilot:chat-lease:7:172`，存 owner、request_id、phase、seq、agent_run_id 和心跳时间，默认90秒；228 append_event_stream 后续写 `copilot:chat-events:7:172`，存 seq/event/data，默认1800秒；取消时263写 `copilot:chat-cancel:7:172` 值1。此刻先出现 Lease，事件随着执行逐条出现，Cancel 没被请求就不存在。Redis 没有本例的模型 messages、完整契约、Graph 下一节点或用户 Token；下一步仍由 Python Task 执行，不是 Redis Worker 消费 Chat 队列。

7. **后台工作怎样开始？** `chat.py:497` 调 `app/services/chat_run.py:507 start_persistent_run`；生产567执行 `asyncio.create_task(_execute(...))`，测试555直接 await。输入 turn、auth、prepared_context 等对象引用，输出保存在 Hub 的 ChatLiveRun，其 task 指向本进程协程。没有跨进程可靠投递队列；进程结束 Task 就消失。下一步 `_execute:583` 打开新 Session。

8. **运行 Agent 和 Graph。** `_execute:604` 用 open_run_session 打开后台租户 Session；660 `_runtime_from_auth` 重建 Runtime，676 apply 契约、683按固定 ID重载 Skill，794开始消费 `PersistentChatService.events`。events:295 调真实外层 `MultiAgentWorkflow.stream`（`app/graph/multi_agent.py:639`），传 `initial={messages:[…],results:[]}`、Runtime 和 recursion_limit；`_route:92` 决定 single 或 multi。Single 复用 `CopilotWorkflow.stream`；Multi 由 Send 调 sales_agent/inventory_agent，再综合。State 和 Runtime 都是内存对象；下一步模型拿到允许的工具定义。

9. **LLM 发出的只是工具调用指令。** `app/graph/workflow.py:93 _agent_node` 在126从 executor 获取经过权限收窄的 definitions，148调 adapter.stream(messages,tools=…,tool_choice=auto)。`app/ai/openai_compat.py:39 OpenAICompatChatAdapter.stream` 构造 Chat Completions 请求，127～135合并分片 tool_calls，156 `_tool_calls` 转为 `ModelToolCall`。示例输出：`{"id":"call_sales_1","name":"list_sales_orders","arguments":"{\"order_no_exact\":\"SO2026000004\",\"page\":1,\"page_size\":1}"}`。这是“请程序查询”的数据，不是模型直接执行 SQL；下一步 Graph 更新 pending_tool_calls 并路由到 tools。

10. **程序执行工具，把返回值变成可引用证据。** `workflow.py:306 _tool_node` 在321发 tool_start，355 await `ToolExecutor.execute`（`app/tools/executor.py:104`），做白名单、权限、参数、预算检查，166调 `ToolSpec.execute`（`app/tools/registry.py:154`）再由 `ErpApiClient.get:33` 请求 ERP。输入上面的工具指令，输出 ToolExecutionResult，包含 content、event、evidences、data；data是 ERP 返回，经安全投影，content带不可信工具结果标记。随后 tool_end/evidence 事件被 `persistent_chat._record_event:374/377` 消费、提交 ToolRun 摘要和 Evidence；不是在 ToolRun 存完整原始 JSON。下一步工具内容进入 Graph messages。

11. **Graph State 怎样更新？** `_agent_node:207` 返回 `{messages:旧消息+带tool_calls的assistant,pending_tool_calls:[本次指令],usage:…,tool_rounds:旧值+1}`；`_after_agent:303` 发现有指令便选 tools。`_tool_node:419` 构造 `{role:"tool",tool_call_id:"call_sales_1",content:"…查询结果…"}`，427返回 `{messages:累积消息,pending_tool_calls:[]}`。下一步通过 tools→agent 的固定边把新 messages 再交给模型，模型才能决定查详情、库存还是回答。不是预先列好 CP001到CP006，也没有把未来工具序列预测后保存。

12. **此处有没有 Checkpointer 保存进度？** 普通内层 `workflow.py:88` 与外层 `multi_agent.py:82` 都 `compile()` 无 Saver；stream config 也无 thread_id。因此本例每次 State 更新只在运行内存中，**没有普通 Chat 的检查点写入时机**。审批/独立业务 Graph 才通过 AsyncPostgresSaver 保存步骤，具体结构见下文，不能把那三个 Checkpoint 当成本例的数据库记录。下一步 Chat 仍直接执行模型/工具循环。

13. **SSE 怎样送到浏览器？** `_agent_node:155` 写自然语言 message delta，tool node写工具/证据，外层还写 agent事件；这些是 `runtime.stream_writer` 自定义事件。Graph.astream(custom) → `PersistentChatService._record_event`（需要的审计事件先commit）→ `_execute:797 live.publish` 加 sequence/event_id/run_id → 798 XADD Redis → `chat_run.subscribe:317` 把Hub日志/队列交给HTTP → `chat.py:516 _sse` 编码 → 前端 consumeSse。示意输出 `event: tool_end`、data含 name=list_sales_orders、tool_call_id、message_id=172、sequence=N。LLM到后端的供应商SSE与后端到浏览器的SSE是两条不同连接；字符delta不是每个都进PG，答案前缀在 `_execute:806` 周期保存。

14. **如何写最终结果？** 模型没有后续工具指令时 `_agent_node:226` 发 done，返回 answer及清空pending；外层汇总/单Agent完成事件经 `_record_event:395` 处理：398条件更新助手消息为 COMPLETED，保存最终内容和protocol_data，407更新Skill生命周期（如有），416结束AgentRun为SUCCEEDED或DEGRADED，421 commit，再430 yield done。之后 `_execute` 发布done、停止心跳、关闭Session；Redis租约不立即DEL而是等TTL。输出是PG最终答案和运行终态，以及客户端最后的done事件。Graph内事件的发出与外层提交是异步消费关系，不能据此承诺所有内存字段和所有跨存储写入同时完成。

### 1. 普通 Chat、审批 Graph、业务工作流严格分开

| 路径 | 构建与调用证据 | Checkpointer / 恢复结论 |
|---|---|---|
| 普通会话 Chat 外层 | `app/api/deps.py:190 get_workflow` 返回 `MultiAgentWorkflow`；`app/graph/multi_agent.py:82 builder.compile()`；`stream:639` 调 `graph.astream(initial, context=runtime, config={"recursion_limit":…}, stream_mode="custom")` | **未绑定 PostgreSQL Checkpointer，无 configurable.thread_id** |
| Single 与 specialist 内层 | `app/graph/multi_agent.py:67` 创建 `CopilotWorkflow`；`_single:206` 调 `self.single.stream`；`app/graph/workflow.py:88 compile()`，`invoke:438` 用 `ainvoke`，`stream:448` 用 `astream` | **均无 Checkpointer**，每次从 `_initial:429` 构造初态 |
| 审批 Graph | `app/graph/action_execution.py:86 start`，90～105 建 Saver、setup、compile(checkpointer)；`begin:118`、`resume:123` | 已实现独立 HITL Checkpoint 路径，`{"configurable":{"thread_id":"action-execution:123"}}` |
| 独立业务 Graph | `app/graph/business_workflow.py:50 start`，54～65 setup、compile；`begin:77`、`resume:82` | 已实现独立 HITL Checkpoint 路径，`business-workflow:123` |
| 独立业务 Worker | `app/tasks/worker.py:21 scan_recoverable_items`，`recover_item:64`，`main:212` | 扫 `copilot_workflow_instances`，**不扫 Chat 消息来重启 Graph**；QUEUED/RUNNING 变 PAUSED，RECONCILING 做对账 |

`action_graph_enabled` 为真才在 `app/main.py:29` 的 lifespan 启动两种独立 Graph。普通无 `conversation_id` 的 `/chat` 或 `/chat/stream` 临时请求也复用无 Saver 的 Chat 图，不能被算作会话持久化后台任务。

审批的真实恢复入口：`app/services/action_executions.py:277/293/526/563` 调 `action_execution_graph.resume`；业务图示例 `app/services/workflows.py:534 attach_execution` 在 541 调 `business_workflow_graph.resume`。二者都使用 `ainvoke(Command(resume=decision), config)`，没有显式 checkpoint_id，由 Saver 读取该 thread 最新 Checkpoint。

本地已安装依赖的读取证据（不是业务代码）：`services/copilot/.venv/Lib/site-packages/langgraph/checkpoint/postgres/aio.py:186 AsyncPostgresSaver.aget_tuple`，208 用 `ORDER BY checkpoint_id DESC LIMIT 1`；`langgraph/pregel/_loop.py:2090` 在异步执行循环调用 `checkpointer.aget_tuple`。**普通 Chat 未挂 Saver，不会走这条持久化恢复读取路径。** Checkpointer 能恢复已保存步骤，不等于重连远端模型同一 token 流。

### 检查点里到底保存什么，如何知道下一步

**先分清三个对象。** 聊天历史是给人看的历次问答，以及重新构建模型输入时可读的历史；Graph State 是这一次图执行正在使用的数据；Checkpoint 是 Saver 为某次执行保存的 State 通道、版本与调度信息。保存“订单工具执行成功”一条审计行，不足以推导出下一节点、未执行的工具参数或当时模型上下文。

| 类型 | 当前真实字段 | 作用与持久化边界 |
|---|---|---|
| Single State | `app/graph/state.py:6 CopilotState`：messages、answer、usage、pending_tool_calls、tool_rounds | messages含工具协议，pending_tool_calls是 ModelToolCall 列表；当前普通Chat仅内存 |
| Multi State | `app/graph/multi_agent.py:26 MultiAgentState`：messages、query、route_mode、route_reason、planned_agents、planned_agent_groups、agent_name、task_id、prior_results、results、answer、usage | results用operator.add合并并行结果；当前仅内存 |
| Runtime | `app/graph/workflow.py:46 AgentRuntime` | 工具运行环境、身份/权限、调用计数、回调、证据等；不等于Graph State，也不由State Checkpointer自动完整保存 |
| 审批 State | `app/graph/action_execution.py:14 ActionExecutionState`：execution_id、tenant_id、user_id、proposal_revision、requires_approval、confirmation、approval、phase | 有Saver；此图状态没有订单工具调用列表或完整库存结果 |
| 业务 State | `app/graph/business_workflow.py:14 BusinessWorkflowState`：workflow_id、tenant_id、user_id、workflow_type、phase、resume | 有Saver；此图主要保存独立编排/HITL状态，业务事实仍以业务表为准 |

**thread_id是“一份图执行档案的编号”，checkpoint_id是“档案中某一版快照的编号”。** 项目为审批/业务行生成 `action-execution:{execution_id}`、`business-workflow:{workflow_id}`，并在调用config中传入；普通Chat没有thread_id。Checkpoint ID由已安装 LangGraph 的 `langgraph/checkpoint/base/__init__.py:858 create_checkpoint` 在883用 `uuid6(clock_seq=step)` 生成；不是前端 UUID、message_id、SSE sequence，也不是预先定义的CP001编号。每次State推进时才产生新的实际ID。

**保存的是已确定进度，未来继续由代码和LLM决定。** 图定义里的节点与边（例如 agent→tools→agent）来自代码，Checkpoint不需要再保存一份完整流程图。它用channel_values保存通道内容、channel_versions标记通道版本、versions_seen记录节点见过的版本，并结合pending_writes、分支触发通道、任务及interrupt信息恢复调度；`graph.aget_state(config)`再把它解释成values、next、tasks等可读视图。`next`不是本项目 `checkpoints` 表的一列，不能用 `SELECT next FROM checkpoints`。

**什么时候保存？** 已挂Saver的图在输入与superstep边界形成检查点，节点任务还可以保存pending writes；不是每个自然语言token一个Checkpoint，也不必每个工具调用一个Checkpoint。依赖源码 `langgraph/pregel/_loop.py:1179` 写input checkpoint，803写loop checkpoint，1231 `_put_checkpoint`，1295构建快照，1360提交有序后台保存；异步Saver用 `langgraph/checkpoint/postgres/aio.py:237 aput` 和312 aput_writes。项目的两个独立图没有显式传durability；本地版本 `langgraph/pregel/main.py:2696` 默认async，表示保存可与下一步并行，不是每步开始前都确认PG落盘的sync模式。硬崩溃可能丢掉尚未完成的保存，不能称为每个节点绝不重复。

**真实数据库里也不是一列JSON包含所有东西。** 当前PostgresSaver.aput在 `aio.py:276` 将复杂channel value拆到blob中，checkpoint JSON保留版本和可内联的值；读取时aget_tuple重组。所以应用层CheckpointTuple的channel_values与直接SELECT checkpoints.checkpoint得到的JSON未必完全一样。checkpoint_writes另存任务中间写入/中断，表结构见本节后面的PostgreSQL设计。

**工具指令、工具结果会不会在检查点里？** 对一个挂了Saver且State确实包含messages/pending_tool_calls的图，它们可以随State或任务写入持久化；但当前Single Chat虽然有这些State字段，却没有Saver。当前审批/业务图虽然有Saver，State却没有本例销售查询的tool message。不能把两个图各自具备的一半能力拼成“普通Chat已保存工具检查点”。

### 三个连续检查点：使用现有独立业务 Graph 的真实结构

为避免虚构普通Chat Checkpoint，本轮直接复用 `BusinessWorkflowGraph.start/begin/resume` 的实际建图逻辑，通过临时内存替身替换Saver工厂，**只在本次验证进程中替换，不改源码、不连接PG**。输入 `workflow_id=123,tenant_id=7,user_id=11,workflow_type=PROCUREMENT_PLAN_WORKFLOW`；实际得到下面三个连续检查点，然后停在 `_wait_input:27` 的interrupt。workflow_type在此是图输入示例，不宣称本轮创建或验证了完整采购业务流程。

下面是 `aget_state_history` 与 `saver.aget_tuple` 输出合并后的**应用层简化视图**，并非数据库行原样导出。保留实测ID；省略每个config中的checkpoint_ns空串、ts、parent_config、完整channel_versions、versions_seen、pending_writes和任务内部字段。`next`及interrupts来自StateSnapshot；`checkpoint`来自CheckpointTuple。复杂通道在PostgresSaver中的拆表格式另见上文。

```json
[
  {
    "config": {"configurable": {"thread_id": "business-workflow:123", "checkpoint_id": "1f1f87f5-3897-603a-bfff-caa83cd91109"}},
    "metadata": {"source": "input", "step": -1, "parents": {}},
    "values": {},
    "next": ["__start__"],
    "checkpoint": {
      "v": 4,
      "id": "1f1f87f5-3897-603a-bfff-caa83cd91109",
      "channel_values": {"__start__": {"workflow_id": 123, "tenant_id": 7, "user_id": 11, "workflow_type": "PROCUREMENT_PLAN_WORKFLOW"}}
    },
    "interrupts": []
  },
  {
    "config": {"configurable": {"thread_id": "business-workflow:123", "checkpoint_id": "1f1f87f5-3897-603b-8000-cda9b04d7b32"}},
    "metadata": {"source": "loop", "step": 0, "parents": {}},
    "values": {"workflow_id": 123, "tenant_id": 7, "user_id": 11, "workflow_type": "PROCUREMENT_PLAN_WORKFLOW"},
    "next": ["validate"],
    "checkpoint": {
      "v": 4,
      "id": "1f1f87f5-3897-603b-8000-cda9b04d7b32",
      "channel_values": {"workflow_id": 123, "tenant_id": 7, "user_id": 11, "workflow_type": "PROCUREMENT_PLAN_WORKFLOW", "branch:to:validate": null}
    },
    "interrupts": []
  },
  {
    "config": {"configurable": {"thread_id": "business-workflow:123", "checkpoint_id": "1f1f87f5-389a-6af7-8001-8fe32601a34c"}},
    "metadata": {"source": "loop", "step": 1, "parents": {}},
    "values": {"workflow_id": 123, "tenant_id": 7, "user_id": 11, "workflow_type": "PROCUREMENT_PLAN_WORKFLOW", "phase": "validated"},
    "next": ["wait_input"],
    "checkpoint": {
      "v": 4,
      "id": "1f1f87f5-389a-6af7-8001-8fe32601a34c",
      "channel_values": {"workflow_id": 123, "tenant_id": 7, "user_id": 11, "workflow_type": "PROCUREMENT_PLAN_WORKFLOW", "phase": "validated", "branch:to:wait_input": null}
    },
    "interrupts": [{"value": {"kind": "workflow_input", "workflow_id": 123}, "id": "fa41c2fbffe7ddcc958ed9f1f02f1b05"}]
  }
]
```

第一个快照仅收到输入，第二个已把输入放进图字段、安排validate，第三个validate完成、等待人工输入。**不是启动时就预先生成三个Checkpoint。** 第三个快照能显示待执行wait_input，是因为图代码、已保存通道及任务信息共同确定了调度位置。

本轮还关闭该Graph对象，用**同一个仍活在内存的Saver**重建BusinessWorkflowGraph，调用 `resume(123,{"execution_id":456})`。真实调用为 `graph.ainvoke(Command(resume=decision),{"configurable":{"thread_id":"business-workflow:123"}})`；最终phase=finalized、next为空，断言通过。这证明现有图的HITL机制和数据结构，不证明Python进程重启后内存仍在，更不证明PostgreSQLSaver可用。真实PG跨进程恢复仍BLOCKED；普通Chat无Saver的结论保持不变。

### 2. PreparedExecutionContext 的完整生成与读取路径

| 时刻 | 源码位置 | 输入 → 输出 / 下一步 |
|---|---|---|
| 生成契约 | `app/api/v1/chat.py:486` → `app/execution/context.py:125 capture_prepared_context` | turn/auth/runtime/skill → Pydantic `PreparedExecutionContext`；字段从 `context.py:24` 开始 |
| 输出诊断 | `app/api/v1/chat.py:496` | 只写 `diagnostic_log()` 摘要，不含完整任务与工具返回，不能作为恢复记录 |
| 交给 Task | `app/api/v1/chat.py:497` → `app/services/chat_run.py:507 start_persistent_run` | `prepared_context=prepared`；567 `asyncio.create_task(_execute(...))`，传的是对象引用 |
| 读取/反序列化 | `app/services/chat_run.py:607` | 已是对象则直接使用；否则 `PreparedExecutionContext.model_validate(prepared_context)`；这是校验传入 dict，**不是从存储读 JSON** |
| 重建语义/权限 | `app/services/chat_run.py:676` → `context.py:211 apply_constraint_intersection` | 恢复 effective_task、预算、工具交集；679 `IntentResolution.model_validate` 校验内嵌 intent dict |
| 重载 Skill 行 | `app/services/chat_run.py:683` → `app/execution/reload.py:23 reload_prepared_skill` | 用契约里的 ID 查 SkillRun、固定版本或计划，返回绑定后台 Session 的对象；kind=none 返回 None |

示意契约：`{"schema_version":"v16","tenant_id":7,"user_id":11,"conversation_id":26,"assistant_message_id":172,"request_id":"v16-check-0001","original_message":"查询订单和库存","skill_kind":"none","skill_mode":"NONE","confirmed_inputs":{},"execution_generation":1,…}`。省略号表示未列字段；不是可直接提交 API 的完整对象。

**写入 PostgreSQL：未实现；写入 Redis：未实现；从两者整包读取和反序列化：未实现。** SkillRun/Pending 中有部分任务输入快照，不能替代完整契约；后台也没有从这些记录重组旧 Chat Task 的入口。`turn.history`、`auth`、reservation 同样通过内存传递；`ChatRunAuth`（`chat_run.py:435`）包含仅存本进程的 Token。

### 3. 扫描器、周期、接管与原子性

`app/main.py:21 _chat_reconcile_loop` 首先立即 `await reconcile_all()`，之后每 `max(10, chat_reconcile_interval_seconds)` 秒再扫，默认配置 `app/core/config.py:57` 为 30 秒。lifespan 在 `main.py:36` 的 `not settings.is_test` 条件下通过 create_task 启动；测试环境关闭。每进程一个循环，并非集群唯一调度器。

调用链：`chat_reconcile.py:310 reconcile_all` → `scan_orphan_runs:238`（按 started_at 升序 LIMIT 100 查 RUNNING）→ `recover_agent_run:253` → `run_is_alive:64` → `chat_run.py:213 execution_claimed` → `interrupt_run:111`。另有 `recover_running_messages_without_run:277`，仅查创建超过 60 秒且无 AgentRun 的消息。页面 `ConversationService.get:100` 与订阅 `prepare_subscribe` 也会触发状态核对。

**普通 Chat 新 Worker 接管：未实现。** `recover_agent_run` 虽叫 recover，实际只读 run 并标中断，不领取新 Lease、不替换 owner、不启动 `_execute`、不读取 Graph Checkpoint。心跳 `ConversationRepository.heartbeat_agent_run`（`app/repositories/conversations.py:340`）的 UPDATE 确实原子检查 `status=RUNNING AND worker_instance_id=当前进程`；Redis `_LEASE_CAS`（`chat_run.py:141`）确实原子检查 Key 不存在或包含当前 owner token。但这只是现有执行者的续约控制。

边界：`ensure_live_run:485` 忽略首次 `touch_lease` 的 False；`_preparing_heartbeat:501` 也没有处理 False。`execution_generation` 在内存/SSE/Redis 中传播，AgentRun ORM 是 `execution_attempt`，未见持久化 generation 的比较递增接管算法。`finish_message:574` 只比较消息身份与 RUNNING，不比较 owner/generation；`finish_agent_run:309` 先读取 owner 再改 ORM，并非带 owner 的原子终态 UPDATE。因此不得宣称完整 fencing、严格 exactly-once 或已证明多 Worker 无竞态。

独立业务 Worker 的 `recover_item:68` 使用 `SELECT … FOR UPDATE`，在同一事务中检查租约并写 lease_owner/lease_until（82～86）。`main:212` 是单独 `python -m app.tasks.worker` 进程，非 lifespan 自动启动；空队列后扫库与 sleep，周期受队列阻塞时间及 `workflow_worker_poll_seconds` 影响，并非 Chat 的 30 秒周期。恢复后 `worker.py:195` 将旧 RUNNING/QUEUED 改 PAUSED、要求重新授权；不能描述为无人值守继续执行所有业务。

### 4. 普通 Chat 的 ID 关系与完整主调用链

普通 Chat **没有生成或落库 thread_id**。`tenant_id` 是权限隔离维度，`conversation_id` 是会话，`message_id` 在运行/SSE 路径指助手消息（另有用户消息）；`agent_run_id` 是审计运行行主键，`(tenant_id,message_id)` 唯一。SSE `run_id=message_id`（`chat_run.py:84`），不等于 AgentRun.id，也不是 LangGraph thread。

审批 `ActionCheckpoint.thread_id`（`app/models/action_execution.py:148`）与业务 `WorkflowInstance.graph_thread_id`（`app/models/workflow.py:67`）单独保存线程字符串；线程名含业务行 id，不含 tenant_id，业务服务通过租户查询和权限校验保证归属。Checkpoint 表本身没有 tenant_id 外键，不可把它当自动提供租户行隔离的业务表。

| 顺序 | 谁调用谁 / 真实文件与行号 | 数据、操作与返回 |
|---|---|---|
| 1 | `apps/copilot/src/pages/CopilotPage.tsx:517 send` → `apps/copilot/src/api/chat.ts:58 streamChat` | 用户原文、新 clientRequestId → POST 会话 messages，接收 SSE |
| 2 | `app/api/v1/conversations.py:141 send_conversation_message` → `app/api/v1/chat.py:356 chat_stream` | body 与 conversation_id → ChatRequest，认证租户不来自模型参数 |
| 3 | `chat.py:389` → `PersistentChatService.prepare`（`persistent_chat.py:42`） | 会话/原文/幂等 ID → 锁会话、查重、begin_turn，98 commit → PersistentTurn(history,message_id) |
| 4 | `chat.py:410` → `chat_run.ensure_live_run:448` | turn/auth → Hub 登记、预检 heartbeat、Lua 租约 → live |
| 5 | `chat.py:420` → `_prepare_with_intent:703` | 原问题/历史 → 售后补参、resolve_chat_intent:733、prepare_chat_skill:763 → Skill/澄清/None 与 resolution |
| 6 | `chat.py:486/497` → capture → start → `_execute:583` | 内存契约 → 后台 Task；预检澄清会提前 complete_without_run，不进入 Graph |
| 7 | `_execute:604/653/660/683` | 新 Session、治理与 MCP → 新 Runtime → apply 约束、reload 固定 Skill；**不是崩溃恢复** |
| 8 | `_execute:794` → `PersistentChatService.events:262` | turn/runtime → repo.begin_agent_run，281 commit → workflow.stream:295 |
| 9 | `MultiAgentWorkflow.stream:639` → `_route:92` → `_single:206` 或 `_specialist` | initial/history + runtime → 路由模式；`_after_route:157` 用 Send 分发专业 Agent |
| 10 | `CopilotWorkflow._agent_node:93` → `_tool_node:306` | 模型工具调用 → tool_start → `ToolExecutor.execute:104` → 参数/权限/预算校验 |
| 11 | `ToolExecutor.execute:166` → `ToolSpec.execute:154` → `ErpApiClient.get` | 工具名和合法参数 → ERP GET，带用户 Token、tenant、request_id → safe projection、ToolExecutionResult |
| 12 | `workflow.py:386/406/419` → `_record_event`（`persistent_chat.py:359`） | tool_end / evidence → 工具摘要/证据 commit；tool message 加入内存 Graph messages |
| 13 | `_execute:797/798/806` → `live.publish` / append_event_stream / save_answer_snapshot | 事件加 sequence 后送 Hub/Redis；自然语言前缀按时间写 PG |
| 14 | `_record_event:395` → finish_message/skill.complete/finish_agent_run | 最终答案、protocol_messages、usage → 421 commit → yield done → 发布 SSE |
| 15 | `app/api/v1/conversations.py:79 subscribe_conversation_message` → prepare_subscribe / `chat_run.subscribe:317` | 原消息 after=N → 权限和存活核对 → Hub 或 XRANGE/XREAD → 已提交正文/终态回退 |

阅读顺序建议仍为 5 个文件：`api/v1/chat.py`（入口与预检）、`execution/context.py`（契约）、`services/chat_run.py`（后台与 Replay）、`services/persistent_chat.py`（提交）、`services/chat_reconcile.py`（崩溃收敛）。Graph 文件作为核对检查点的辅助阅读；`execution/reload.py` 用于学习固定 Skill 版本，不是旧任务调度器。

### 5. 工具结果保存什么、何时提交

`workflow.py:355` 等工具执行完成后，386 发 tool_end，406 发 evidence，419 构造 tool message 加入 Graph 内存。事件消费者 `_record_event:374` 调 repo.record_tool_event 并于 376 commit；证据在 377～379 独立 commit。`ConversationRepository.record_tool_event:597` 保存 input_summary（最多 1000 字符）、状态/耗时，以及 output_summary（最多 1000 字符）。本例成功 event 通常没有 summary，所以可能仅存“查询完成”。完整 ToolExecutionResult.data 没有直接存 ToolRun。

证据落在 `copilot_evidences`，excerpt 有长度上限（repo:453）；协议消息 `protocol_data` 在最终 done 才一起保存（persistent_chat:398～403）。所以“工具返回了”不等于“完整工具输出和 Graph 状态均已提交”。Graph custom writer 与事件消费异步进行，不能假设工具下一次执行必然等待数据库事件提交。

**问题 8 的严格答案：普通 Chat 没有 Checkpoint 保存时机，因此不存在已证明的“ToolRun commit 早于 Checkpoint commit”顺序。** 当前不会自动恢复而重跑；人工只读重试可以重复 GET、增加模型费用，并可能读取到更新后的业务数据。`(tenant_id,message_id,tool_call_id)` 只去重同一消息内的审计记录，不是跨执行尝试的业务幂等键，也没有先查旧 ToolRun 成功结果来跳过工具的实现。

审批/业务图的数据库提交和 Saver 提交也不是同一跨表事务：例如 action_executions:275 先 commit 业务状态再 277 resume Graph。不要从独立审批图推导出普通 Chat 每个工具的原子 checkpoint。即使将来挂 Saver，同一 `_tool_node` 内循环多个工具，步骤粒度和副作用幂等仍需单独设计。

### 6. PostgreSQL 表、约束和生命周期

本轮**不涉及数据库变更**。以下为当前 ORM 与迁移源码核实；实际部署 DDL、索引是否已迁移为 **UNVERIFIED**。

| 表 / 源码 | 核心字段及用途 | 主键、外键、唯一和索引 |
|---|---|---|
| `copilot_messages`；`app/models/conversation.py:64` | id、tenant_id、user_id、conversation_id、role、content、status、client_request_id、request_id、retry_of_message_id、snapshot_event_seq、protocol_data、error_code、completed_at；继承 created_at/updated_at | PK id；UQ tenant+id、tenant+conversation+id、tenant+conversation+client_request_id+role；FK tenant+user+conversation → conversations（CASCADE），tenant+retry_of_message_id → messages；索引 tenant+conversation+created_at、tenant+conversation+status，另有 mixin tenant 索引 |
| `copilot_agent_runs`；`app/models/agent_trace.py:24` | id、tenant_id、user_id、conversation_id、message_id、request_id、graph_type、status、route_reason、started_at/completed_at、total_duration_ms、error_code、usage、heartbeat_at、last_progress_at、lease_until、worker_instance_id、execution_attempt、event_seq、interrupt_reason | PK id；UQ tenant+id、tenant+message；FK tenant+user+conversation → conversations、tenant+message → messages（CASCADE）；索引 tenant+user+started_at 与 tenant。没有 thread_id/prepared_context/execution_generation 字段 |
| `copilot_tool_runs`；`app/models/conversation.py:117` | id、tenant_id、conversation_id、message_id、tool_call_id、tool_name、agent_task_id、status、duration_ms、input_summary、output_summary、error_code、created_at/completed_at | PK id；UQ tenant+id、tenant+message+tool_call_id；FK tenant+conversation → conversations、tenant+message → messages、tenant+conversation+message → messages（CASCADE）；索引 tenant+message 与 tenant。没有完整 output JSON/Graph State |
| `copilot_skill_runs`；`app/models/ecosystem.py:168` | id、tenant_id、skill_id、skill_version（版本号）、user_id、conversation_id、message_id、selection_method/selection_snapshot、plan_id/plan_step_key、idempotency_key、status、input_snapshot/output_snapshot、safe_error、started_at/finished_at、created_at/updated_at | PK id；UQ tenant+id、tenant+user+idempotency_key；FK tenant+skill → skills、tenant+message → messages、tenant+plan → plans（RESTRICT）；索引 tenant+status+created_at 与 tenant。conversation_id 没有直接 FK；skill_version 不是 skill_version_id 外键 |

字段约束还包含 Message role/status CHECK、ToolRun status CHECK、AgentRun status CHECK；SkillRun 当前未定义同类 status CHECK。SkillRun 对消息的 FK 为 RESTRICT，因此不能仅依据 Message 的 CASCADE 推断删除整个会话一定成功。Message/run/tool 为审计历史，不因 Redis TTL 到期而删除；未见本轮范围内自动清理这些业务表的定时器。

迁移证据：`20261024_0006_multi_agent_trace.py:63` 定义 AgentRun 消息唯一；`20261128_0018_chat_run_lifecycle.py:34` 增加 owner 等生命周期字段；`20261113_0014_agent_skill_files_chat.py:40` 增加 SkillRun message FK；`20261119_0015_skill_orchestration.py:100` 增加 plan FK；`20261210_0020_v16_execution_constraints.py:42` 增加快照序号与同会话工具/证据 FK。没有执行 upgrade。

```mermaid
erDiagram
    copilot_conversations ||--o{ copilot_messages : owns
    copilot_messages ||--o| copilot_agent_runs : audits
    copilot_agent_runs ||--o{ copilot_agent_task_runs : contains
    copilot_messages ||--o{ copilot_tool_runs : records
    copilot_messages ||--o{ copilot_evidences : cites
    copilot_messages o|--o{ copilot_skill_runs : optional_message
    copilot_skills ||--o{ copilot_skill_runs : versions_by_number
```

Checkpoint 的表由 Saver.setup 建立，非上述 ORM 自动创建。已安装依赖 `services/copilot/.venv/Lib/site-packages/langgraph/checkpoint/postgres/base.py:46` 的 MIGRATIONS：

| 表 | 字段与主键 | 索引/外键 |
|---|---|---|
| `checkpoint_migrations` | v INTEGER PK | 无业务 FK |
| `checkpoints` | thread_id、checkpoint_ns、checkpoint_id 联合 PK；parent_checkpoint_id、type、checkpoint JSONB、metadata JSONB | thread_id 索引；parent_checkpoint_id 未声明 FK |
| `checkpoint_blobs` | thread_id、checkpoint_ns、channel、version 联合 PK；type、blob BYTEA（后续迁移允许 NULL） | thread_id 索引；无业务 FK |
| `checkpoint_writes` | thread_id、checkpoint_ns、checkpoint_id、task_id、idx 联合 PK；channel、type、blob、task_path（后续新增） | thread_id 索引；无业务 FK |

上表 PK 同时承担唯一约束。Saver 保存 Graph 已确定的状态/通道版本/待处理 writes，resume 时读取反序列化；它不是业务 ToolRun 审计表。当前仅审批与独立业务图绑定，数据库是否已 setup 成功仍需现场 SQL 验证。

### 7. Redis 精确设计与故障行为

本轮**不涉及 Redis 变更**，以下核实当前实现。默认值在 `app/core/config.py:55`：heartbeat=10s、lease=90s、events maxlen=2000。

| Key 示例（tenant=7、助手 message=172） | 类型 / 完整 Value 结构 | TTL、写读刷删位置 |
|---|---|---|
| `copilot:chat-lease:7:172` | STRING JSON：`{"instance_id":"1234:abcd1234","request_id":"v16-check-0001","seq":4,"agent_run_id":51,"execution_generation":1,"phase":"running","heartbeat_at":"2026-12-15T07:00:00+00:00"}`；预检 agent_run_id 为 null | `max(30,lease)` 默认90s；key函数 chat_run:41，`touch_lease:155` 用 eval Lua 原子写/续；ensure:485、preparing:501、owned_heartbeat:779 调用；`probe_lease:189` GET；无主动 DEL，停止心跳后 TTL 删除 |
| `copilot:chat-events:7:172` | STREAM，每条 field：`seq="4"`、`event="tool_end"`、`data="{…SSE payload…}"`；Redis stream id 与 seq 不同 | `append_event_stream:228` XADD，maxlen 近似2000，EXPIRE `max(300,lease*20)` 默认1800s，每条续 TTL；`replay_redis_events:241` XRANGE，`subscribe:391` XREAD；无主动 DEL，TTL/maxlen 淘汰 |
| `copilot:chat-cancel:7:172` | STRING `"1"` | 同上默认1800s；`cancel_flag_set:263` SET EX，`request_cancel:426` 同时置本进程 Event；`cancel_flag_raised:274` GET，执行循环 chat_run:799 检测；无主动 DEL |

Events 的 `seq,event,data` 来自发布数据；部分直接调用 append 的分支未补齐所有 enriched 字段，不能承诺每条 data 都具有同样完整字段。Lease 的 `seq` 是存活快照，不是 checkpoint_id。停止任务 `_execute:883` 关闭 live，`_expire_run:898` 延时只 drop 内存 Hub，**不删除 Redis Lease/Events/Cancel**。

Redis 异常：touch_lease 捕获 RedisError/RuntimeError 返回 True，运行者继续依赖 PG 心跳；probe 返回 unavailable。**扫描的 `execution_claimed:220` 在 unavailable 时无条件返回 True，即使 PG lease 已过期也不收敛**，所以“Redis 挂了就仅靠 PG 自动回收”不准确。事件 append 失败直接跳过；Replay 先本机 Hub，否则 Redis 失败返回空，由上层读 PG 正文/终态；跨进程直播可能不可用。cancel GET 失败返回 False，本机 Hub Event 可工作，远端取消传递不保证及时。数据库与 Redis 无分布式事务，commit 后可能尚未 XADD；PG 保留权威状态，Redis 只是短期补发。

## 第三层：深入研究、风险与实际验证

### 七种“恢复”分别是什么

| 情形 | 当前实际处理 | 是否接续旧 Graph |
|---|---|---|
| 浏览器刷新后SSE重连 | `apps/copilot/src/api/chat.ts:85 subscribeChatRun` GET原消息events，带after/Last-Event-ID | 后台若还活着继续原执行；GET本身不调度Graph |
| 已有事件Replay | `chat_run.subscribe:317` 从Hub或Redis按sequence补发 | 不执行模型/工具 |
| Access Token过期重试 | `apps/copilot/src/api/chat.ts:26` → `packages/shared/src/auth/fetch.ts:6 fetchWithAuthRecovery` → `session.ts:64 recoverExpiredRequest`；40103且未重试才刷新后重发同一body | 认证层请求重发，不读取Checkpoint；保留同client_request_id用于请求幂等 |
| 原Worker继续运行 | 原asyncio Task仍在，心跳和工具循环继续，浏览器只是重新订阅 | 继续内存Graph，不涉及从存储恢复 |
| Worker重启后Graph断点恢复 | 普通Chat未实现；审批/独立业务图有Saver+同thread的Command(resume)入口 | 普通Chat否；独立图恢复需身份/业务条件满足 |
| 从头重新运行 | 终态允许安全重试时，新client_request_id+retry_of_message_id，创建新助手消息 | 新执行，从历史/原问题构建，不跳过旧工具 |
| 无法恢复标中断 | 启动/定时reconcile失联检测后条件写INTERRUPTED | 不执行Graph |

共享认证 `fetch.ts:42` 对非401响应直接返回；HTTP已200建立SSE后，流内error不会触发整条POST自动重发。`session.ts:85`可复用另一个请求刚刷新的Token，89才retry；这与“Python进程没了就重跑业务”完全不同。真实IAM刷新本轮未验证。

### 新消息会不会干扰正在跑的任务

同会话不同新请求在 `PersistentChatService.prepare:53` 锁会话，82发现已有RUNNING助手消息就返回40980，不会向正在运行的Graph.messages追加新问题；同client_request_id的RUNNING请求在59返回existing_running，重订原消息。不同会话分别创建Task/Runtime/State，Hub以tenant+message隔离；外层图对象可复用，但各次调用的State是独立的。

历史读取 `_history_for_prompt` 获取当时已完成消息并构造turn.history，后台收到的是这个内存输入，而不是每一步重新读取“当前会话所有最新消息”。新问题不会靠数据库消息增长直接覆盖旧Graph；但显式取消、租约失效、权限/治理变化仍可能终止执行。真实多Worker竞态未验收，不能把单机锁等同于跨进程互斥。

### 当前崩溃处理与自动续跑方案的差异

当前流程到“找到孤儿→标INTERRUPTED”结束，**没有**“新Worker领取旧任务→读取持久化契约→重新鉴权→同thread读取最新Checkpoint→恢复Graph”的后半段。Lease过期只说明原执行者不能再依赖那份租约，不会自动把Python协程搬到新进程；PG里有RUNNING也不会自行触发LLM。若外部工具已成功、尚未有可靠结果记录，不能靠重放SSE确认业务副作用；本例GET可安全重新查询但会重复计费/读取新快照，写操作必须依赖业务幂等键与回执对账，而不能盲目重放。此为能力差异说明，本轮未实施理想流程。

以“销售查询完成、库存查询尚未开始”为界，逐项回答恢复问题：

| 顺序 | 重启后发生什么 | 当前源码对应 |
|---|---|---|
| 1 | 内存Task、Hub、PreparedExecutionContext、Runtime/Token、Graph messages/pending_tool_calls和在途模型连接消失 | chat_run.py:57/435/567；workflow.py:46 |
| 2 | PG保留已commit的消息、运行行、工具摘要、证据和可能的答案前缀；未提交事务回滚 | persistent_chat.py:278/374/377；repo save_answer_snapshot:559 |
| 3 | Redis保留尚未过期的Lease和事件；Cancel只有曾请求时才有，服务崩溃不自动删Key | chat_run.py:155/228/263 |
| 4 | 新服务lifespan启动reconcile循环发现旧RUNNING | main.py:21/37；chat_reconcile.py:238/310 |
| 5 | run_is_alive结合Hub、Redis、PG Lease判断存活；无存活证据才interrupt，不是看到pid不同立刻回收 | chat_reconcile.py:64/253；chat_run.py:213 |
| 6 | 有状态收敛调度器；没有普通Chat续跑调度器 | reconcile_all只走interrupt路径 |
| 7 | 不给旧Chat重新领取执行Lease或替换owner | recover_agent_run:253未调用touch_lease/start_persistent_run |
| 8 | 不读取旧PreparedExecutionContext，因整包没有持久化 | chat_run.py:607只校验内存入参 |
| 9 | 不读取普通Chat的最新LangGraph Checkpoint，因未绑定Saver | workflow.py:88；multi_agent.py:82 |
| 10 | 不使用原Chat thread_id，因原Chat未生成它 | 普通图config仅recursion_limit |
| 11 | 不从库存节点或上一个LLM位置继续 | 无Chat恢复调用入口 |
| 12 | 扫描不会重查销售；用户安全重试后可能再次查销售 | interrupt_run:111；persistent_chat._prepare_retry:116 |
| 13 | 无法从审计摘要保证恢复任意外部调用；只读GET可重查，写操作须走独立幂等/对账机制 | record_tool_event:597；services/conversations.py:41/53重试安全策略 |

单进程崩溃后默认约90秒租约失效，再由后续扫描收敛；服务已停期间没有扫描。新服务如果过了很久才启动，第一次扫描即可发现已过期任务；它不需要把旧Lease“恢复到没过期”，因为本来就不打算续跑旧Chat。

### 故障与并发边界

| 场景 | 源码行为 / 局限 |
|---|---|
| 参数无效、工具名不允许、权限不足 | ToolExecutor 在模型外复核，AppError 返回工具失败；不扩大 Skill 白名单，ERP 再鉴权 |
| 跨租户读取消息/工具 | ConversationRepository 带 tenant/user 条件，复合 FK 约束关联；Checkpoint 无 tenant 字段，必须经业务服务授权入口 |
| 浏览器断网/刷新 | GET 原消息事件，不重启 Graph；断订阅不取消 Task，缓存超限或过期不能恢复全部 token |
| Python 硬崩溃 | 不执行 finally；内存丢失，租约过期后标 INTERRUPTED，已提交数据保留 |
| Redis 故障 | 保守不回收；可能长期 RUNNING。远端事件/取消受限 |
| PG 故障 | 提交失败不能证明持久化成功；reconcile_all 捕获异常记录日志，下轮尝试；心跳异常会退出该 heartbeat 协程，不能声称绝不会遗留 |
| 并发请求/重复 POST | prepare 锁会话与消息唯一约束；同 client_request_id 复用记录。不能由单机 Mock 证明真实多 Worker exactly-once |
| 取消/超时 | 取消是协作式标志，已在途 ERP/LLM 请求不保证立即停止；超时存在多层限制，chat_run 的进度检查在事件循环中执行，不能概括为绝对硬截止 |
| SkillRun 遗留 | interrupt_run:111 只更新 Message/AgentRun/AgentTaskRun/ToolRun，不更新 SkillRun/Plan；硬崩溃后仍可能留 RUNNING SkillRun，未在本轮修复 |
| 扫描饥饿/竞态 | scan_orphan_runs 每轮只取最老100个 RUNNING；若全是长期 live，后续孤儿可能被挡住。探测存活与 interrupt UPDATE 之间没有带旧 heartbeat/lease 的原子条件，不能排除临界续租竞态 |

设计取舍：当前优先保护“浏览器离开仍执行”和“丢执行者后不盲目重放副作用”，代价是进程崩溃没有自动业务续跑。未来要续跑需同时设计持久化契约、稳定 thread、检查点粒度、重新授权、原子领取与副作用幂等；仅挂一个 Saver 不够。本轮仅记录，未进行重构。

### 本轮真正执行的验证

2026-12-15，默认本地 `127.0.0.1:5432/6379/8011/8013` TCP 探测均不可达，`COPILOT_TEST_DATABASE_URL` 未配置。未探测带凭据远端地址，未启动/停止业务服务。完整只读工具崩溃实验 **BLOCKED**；真实 PostgreSQL Schema、Saver setup 与跨进程恢复 **UNVERIFIED**。

执行目录 `services/copilot`：

```powershell
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/test_v16_execution_reliability.py tests/test_chat_run_lifecycle.py -k 'not real_redis and not ensure_live_run_drops_foreign_request_hub' -q --tb=short
```

结果：**36 passed, 2 deselected in 0.15s**。覆盖：契约脱敏/权限求交、Redis 故障保守判活、过期租约判死、续租拒绝外 owner、订阅去重与断开不取消、重试策略、Pending 隔离及事件路由。排除真实 Redis CAS（会写 Key）和未 Mock Redis 的 ensure_live_run 测试（会尝试 eval）；未运行带 `drop_all/create_all` 的 PostgreSQL 集成测试。Mock/内存断言不等于真实数据库、真实模型或进程崩溃验收。

额外执行纯内存验证：实例化 `CopilotWorkflow(None)` 和 `MultiAgentWorkflow(None,None)`，断言 single.graph、multi.graph、multi.single.graph 的 checkpointer 全部为 None；使用实际 build_tool_registry 和三个 Args 模型验证本例工具注册与参数，全部通过。没有数据库、Redis、ERP、LLM 请求。订单列表默认排序确认为 created_at/desc，库存参数默认 page=1/page_size=20。

本次学习补审再次执行同一只读测试选择，结果 **36 passed, 2 deselected in 0.12s**。另已执行现有BusinessWorkflowGraph的内存Saver实验，获取3个连续Checkpoint，并重建Graph对象后同thread resume至finalized。该实验绕过了PostgresSaver连接与setup，不访问真实数据库、不代表进程重启或普通Chat恢复；明确计为**内存机制验证通过，PostgreSQL集成与故障恢复实验仍BLOCKED**。本轮重新探测5432/6379/8011/8013仍均不可达，未进行杀进程测试。

文件分类：本轮唯一变更为配置及文档类的本文档；核心业务、基础设施、数据模型/迁移、API/前端、测试文件均未修改。源码学习顺序不等于变更文件列表。

### 隔离环境故障实验步骤（本轮未执行）

仅在隔离测试租户与服务实例上实施。ERP 工具均 GET，但发送 Chat 会写 Copilot 消息与运行记录，杀进程也会影响任务；**这些步骤超出本轮只读执行范围，仅提供操作方案**。

1. 前置：IAM、ERP、Copilot、PostgreSQL、Redis 可用，用户有 copilot:use、订单读、库存读权限。先用上述三个 GET 核实测试订单/SKU；不要复用生产会话。
2. POST `/api/v1/conversations` body `{"title":"V16恢复核实"}`，取真实 conversation id。POST `/api/v1/conversations/{id}/messages`，Header Authorization Bearer、X-Tenant-ID，body：

```json
{"message":"先查询销售订单 SO2026000004，再查询 SKU0000000006 的库存并综合分析","client_request_id":"v16-recovery-isolated-0001","skill_mode":"NONE"}
```

3. 若要严格验证“第一工具完成、第二工具未开始”，用隔离测试配置关闭 multi_agent 或确认 agent_route.mode=single；仅凭 skill_mode=NONE 不会强制 Single。在 `workflow.py:355` 工具调用前按 call.name 设条件断点；第一工具返回后，先让事件消费者在 `persistent_chat.py:376` 完成 commit，再停在下一次 executor 调用前。普通全进程断点会连心跳与消费协程一起停，必须检查 SQL，不把内存返回当已提交。
4. 只读观察 PG 和 Redis 记录，然后终止隔离 Python 进程并重新启动。预计默认 lease 90s 过期后再遇30s扫描变 INTERRUPTED；不是严格120s SLA，还受数据库可用性/扫描批量/调度影响。Redis 故障时预期仍可能 RUNNING。
5. GET `/api/v1/conversations/{conversation_id}` 与 GET `/api/v1/conversations/{conversation_id}/messages/{message_id}/events?after=0`（可用 curl.exe -N，带相同身份 Header）。观察终态/回放，不应看到新 run 自动执行第二工具。日志关注 ORPHAN_RUN_DETECTED、ORPHAN_RUN_RECONCILED；新服务不应自动出现同消息 RUN_STARTED。
6. 如 UI 允许安全重试，POST messages 使用新 client_request_id，body 加 `retry_of_message_id` 原助手 id；新的助手消息重新查询，不复用旧 Graph。检查已完成只读工具可能再调、旧审计保留。

现场只读 SQL（psql 变量需替换为测试 tenant/conversation/message）：

```sql
BEGIN READ ONLY;
SELECT id,role,status,request_id,client_request_id,retry_of_message_id,
       snapshot_event_seq,content,protocol_data
FROM copilot_messages WHERE tenant_id=:tenant AND conversation_id=:conversation ORDER BY id;
SELECT id,message_id,status,graph_type,worker_instance_id,heartbeat_at,lease_until,
       execution_attempt,event_seq,interrupt_reason
FROM copilot_agent_runs WHERE tenant_id=:tenant AND message_id=:message;
SELECT tool_call_id,tool_name,status,input_summary,output_summary,completed_at
FROM copilot_tool_runs WHERE tenant_id=:tenant AND message_id=:message ORDER BY id;
SELECT id,skill_id,skill_version,status,input_snapshot,output_snapshot
FROM copilot_skill_runs WHERE tenant_id=:tenant AND message_id=:message;
SELECT citation_id,resource_type,excerpt,metadata
FROM copilot_evidences WHERE tenant_id=:tenant AND message_id=:message;
SELECT tablename FROM pg_tables WHERE schemaname='public'
  AND (tablename LIKE 'checkpoint%' OR tablename IN
    ('copilot_messages','copilot_agent_runs','copilot_skill_runs','copilot_tool_runs'));
SELECT conrelid::regclass AS table_name,conname,pg_get_constraintdef(oid)
FROM pg_constraint WHERE conrelid IN ('copilot_messages'::regclass,
 'copilot_agent_runs'::regclass,'copilot_skill_runs'::regclass,'copilot_tool_runs'::regclass);
SELECT tablename,indexname,indexdef FROM pg_indexes WHERE schemaname='public'
 AND tablename IN ('copilot_messages','copilot_agent_runs','copilot_skill_runs','copilot_tool_runs');
COMMIT;
-- 只有上面确认 Saver 表存在后，另开只读事务查询；thread 换成真实审批/工作流线程。
BEGIN READ ONLY;
SELECT thread_id,checkpoint_ns,checkpoint_id,parent_checkpoint_id,metadata
FROM checkpoints WHERE thread_id = :'thread' ORDER BY checkpoint_id DESC LIMIT 5;
COMMIT;
```

Redis 只读命令（根据实际库选择 `-n`，不要 DEL/FLUSH）：

```text
redis-cli GET copilot:chat-lease:7:172
redis-cli TTL copilot:chat-lease:7:172
redis-cli XRANGE copilot:chat-events:7:172 - + COUNT 20
redis-cli TTL copilot:chat-events:7:172
redis-cli GET copilot:chat-cancel:7:172
redis-cli TTL copilot:chat-cancel:7:172
```

验收必须分别记录工具一返回、ToolRun commit、进程结束、租约过期、扫描终态的时间，以及是否产生第二工具调用。当前尚无上述真实实验结果，不能填“通过”。

### 面试问答：这次核实最值得掌握的 8 题

1. **你的 Agent 做到了哪些持久化？** 我们保存会话、消息、运行审计、工具摘要与证据，通过 Redis 缓存 SSE。普通 Chat 没有 Graph Checkpointer，所以只能重连展示或崩溃收敛，不能宣称跨进程节点续跑。
2. **PreparedExecutionContext 存在哪里？** 是 Pydantic 数据契约，HTTP 生成后传给本进程 asyncio Task；可序列化但当前没有整包存储与读取器。它解决执行环境交接，不独自解决进程恢复。
3. **服务重启怎么知道有遗留任务？** lifespan 启动 reconcile 循环，从 PG 查 RUNNING，结合 Hub、Redis、PG Lease 判活；无执行者才条件写 INTERRUPTED。扫描不调用普通 Graph。
4. **Lease 能保证只执行一次吗？** 不能。当前 Redis Lua 和 PG owner 条件心跳能保护续约，消息唯一约束保护请求幂等，但工具执行、结果提交与状态检查没有形成全局原子事务，仍需副作用幂等与更严格 fencing。
5. **SSE Replay 与 Checkpoint 有什么区别？** Replay 重发过去的事件，恢复页面；Checkpoint 保存 Graph 调度状态，供下一次图调用继续。我们只有审批和业务独立图使用后者。
6. **第一工具完成后崩溃怎么办？** 已提交的摘要/证据保留；未提交可能丢。普通 Chat 不自动跑第二工具，失联后标中断。用户安全重试会重新查，数据可能更新，不能假装复用旧执行。
7. **如何定位“号称可恢复却没恢复”的根因？** 从真实 API 追 get_workflow、compile 的 checkpointer、config.thread_id、契约存储、启动扫描与恢复调用；本项目可看到扫描最终落在 interrupt_run，而不是 astream/ainvoke。
8. **下一步如何扩展，如何证明？** 若业务需要自动续跑，补契约存储、授权恢复、检查点粒度、原子领取和幂等对账；再做隔离进程崩溃与多 Worker 实验。36 项单测验证局部分支，不能当生产恢复验收。

### 最终能力确认表

| 能力 | 普通 Chat 真实状态 | 源码证据 | 本轮验证层级 |
|---|---|---|---|
| 会话持久化 | **已实现**（带 conversation_id 的请求） | persistent_chat.prepare:42/98；models/conversation.py:46/64 | 源码已核实；真实 PG UNVERIFIED |
| 执行上下文持久化 | **未实现整包持久化**，仅进程内交接 | chat.py:486/501；chat_run.py:567/607 | 源码与契约单测；无存储恢复路径 |
| 运行状态持久化 | **已实现**，有孤儿 INTERRUPTED 收敛；SkillRun 硬崩溃收敛仍有缺口 | persistent_chat.events:278/281；repo heartbeat:340；chat_reconcile.interrupt_run:111 | 分支单测通过；真实崩溃 BLOCKED |
| SSE Replay | **已实现，有 TTL/maxlen 与故障限制** | chat_run.publish:79、append_event_stream:228、subscribe:317；API conversations:79 | 本地订阅/路由单测通过；真实 Redis/浏览器 UNVERIFIED |
| Graph 检查点持久化 | **普通 Single/Multi Chat 未实现**；审批/独立业务 Graph 已接 Saver | workflow.py:88/451；multi_agent.py:82/647；action_execution.py:105；business_workflow.py:65 | 源码明确区分；真实 Saver DB UNVERIFIED |
| Worker 重启自动恢复 | **自动扫描与状态收敛已实现；普通 Chat 自动续跑/接管未实现** | main.py:21/37；chat_reconcile.py:253/271/310；独立业务 worker.py:64/195 | 调度源码核实；真实进程实验 BLOCKED |
