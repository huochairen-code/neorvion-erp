# V18 学习指南：Context Engineering 与统一上下文管理

配套实现说明：[v18-context-engineering.md](v18-context-engineering.md)  
问题记录：[questions/0014-context-engineering.md](questions/0014-context-engineering.md)

本文按一条真实问题把架构讲完。不要按「第几天学哪一章」拆开读。

贯穿场景：**用户先问「采购审批制度」，再问「那超过5万呢」。同一窗口里还有一张正在分析的销售订单。**

代码以当前仓库为准。V16 见 [v16-execution-reliability.md](v16-execution-reliability.md)，V17 见 [v17-learning-guide.md](v17-learning-guide.md)。V18 不替代前两版。

---

# 第一层：必学内容

## 1. V18 为什么要做

V17 已经能判定「这轮在办哪件事」，但模型真正吃进去的上下文仍可能：

1. 把售后、订单、制度问答混在同一段 Prompt 里。
2. 只按「最近 N 条」或「大约 6000 token」切，中文估算偏少。
3. Intent、Skill、单 Agent、专业 Agent 各自再截一遍，来源对不上。
4. 「那超过5万呢」被原样拿去检索知识库，召回与上轮制度无关。
5. 出了错无法回答：本轮读了哪些消息、用没用摘要、改写没有。

V18 收成一句话：**先不循环地确定任务，再按任务边界统一装配一份可验证的上下文，并按模块只取必要部分。**

它不负责「以后默认人民币」（V19），也不负责从 Graph 节点崩溃续跑。

## 2. V17 与 V18 的区别

| | V17 | V18 |
|---|---|---|
| 核心问题 | 这轮是哪一件业务事 | 这件事的模型输入从哪来、有多长、能否追溯 |
| 权威状态 | `copilot_business_tasks` | 仍然是 Task；Envelope 不是第二份状态 |
| 历史 | 按 task_id 过滤 | 过滤之后再预算、摘要、分视图 |
| 检索 | 用户原句 | 必要时改写独立问题，Knowledge 不再改一次 |
| 交接 | Prepared v17 | Prepared v18 附带预算/改写快照，执行契约不变 |

## 3. 通俗流程

先记住六个词：

- **ResolverSeed**：给 TaskResolver 的种子，只有当前句和候选任务，没有完整工具结果。
- **ContextEnvelope**：本轮任务相关材料及其来源。
- **Token Budget**：窗口不够时按固定顺序压缩，不许偷偷丢掉当前问题。
- **Summary**：按任务压缩旧聊天；原文还在数据库里。
- **Query Rewrite**：只把残缺的知识问题补全成可检索的独立问句。
- **Snapshot**：记下「读了什么」，不是为了原样复现模型。

```mermaid
flowchart TD
    U["用户：那超过5万呢"] --> FE["Copilot 前端 streamChat"]
    FE --> HTTP["HTTP：锁会话、只写入当前用户句"]
    HTTP --> S1["第一阶段：ResolverSeed"]
    S1 --> TR["TaskResolver：CONTINUE 采购制度任务"]
    TR --> S2["第二阶段：ContextEnvelope"]
    S2 --> RW["必要时 Query Rewrite"]
    RW --> BUD["Token Budget"]
    BUD --> MOD["Intent / Skill / Agent 各取视图"]
    MOD --> PREP["PreparedExecutionContext v18"]
    PREP --> BG["后台重建 Runtime，不丢约束"]
    BG --> TOOL["search_knowledge 使用改写后的 query"]
```

```mermaid
flowchart TD
    subgraph phase1 [第一阶段 不定任务]
    A["当前用户消息"] --> B["候选 Task 摘要"]
    B --> C["最近几句用户话"]
    C --> D["TaskResolver"]
    end
    subgraph phase2 [第二阶段 任务已定]
    D --> E["只加载该 Task 历史"]
    E --> F["结构化实体与参数"]
    F --> G["摘要 + 预算 + 改写"]
    G --> H["按模块裁剪"]
    end
```

## 4. 完整业务操作案例

假设同一会话里已经查过订单 SO2026000004，又问过采购审批制度。

1. 用户发送：`那超过5万呢？`
2. 第一阶段：Builder 只给 Resolver 当前句、两个候选任务（订单查询 / 采购制度）、最近用户句。**不会**因为订单历史里出现过金额，就把订单号塞进制度任务。
3. TaskResolver：这是制度任务上的追问 → `CONTINUE_TASK`。
4. 第二阶段：只加载采购制度任务的消息。规则改写为类似「采购审批制度。补充问题：那超过5万呢？」。
5. `search_knowledge` 用改写后的 query 检索。ERP 工具参数不被改写。
6. 有 `copilot:governance:read` 的人能在运行详情看到：任务 ID、历史条数、改写原因、Token 已用量。

若用户直接问完整句「采购金额超过5万元时需要经过哪些审批流程？」，改写不触发。

## 5. 面试核心问题（先会讲）

**为什么 Builder 分两阶段？** 若 Builder 要完整历史才能判定任务，Resolver 又要先有任务才能过滤历史，就会循环。种子不含执行历史。

**Envelope 和 Prepared 有何不同？** Envelope 回答「模型看见什么」；Prepared 回答「后台按什么约束执行」。丢 Prepared 会重演 V16 的售后时间丢失。

**超预算时为什么不能静默删实体？** ERP Copilot 宁可变短回答或明确报 41390，也不能把订单号删掉后让模型猜。

---

# 第二层：核心实现

## 2.1 修改前后架构

修改前：`prepare` 装会话窗口 → TaskResolver → `rebuild_task_history` 再滤一遍 → Intent/Skill 再截 → Agent 循环时上下文只增不减。

修改后：`prepare` 只有当前句 → Seed → Resolver → Envelope（滤任务、摘要、预算、改写）→ 各视图 → Prepared v18 → Agent 每轮再预算。

## 2.2 真实调用链（输入 / 处理 / 输出）

| 步骤 | 输入 | 处理 | 输出 |
|---|---|---|---|
| prepare | 用户原文 | 锁会话、占位 | PersistentTurn，history=[当前句] |
| build_resolver_seed | 原文、会话 | 读候选 Task、近 4 条用户句 | ResolverSeed |
| resolve | Seed + 请求 ID | 规则判定归属 | TaskResolution + Task 行 |
| build_execution | Task 行、原文 | 过滤消息、sanitize、摘要、预算、改写 | ContextEnvelope |
| 模块视图 | Envelope | 按职责裁剪 | Intent 短对话 / Agent 工具协议 / RAG 独立问题 |
| capture_prepared_context | Runtime | 抽出可序列化契约 | Prepared v18 |
| _agent_node | Graph messages | apply_runtime_budget | 可能压缩的 messages |

## 2.3 数据库与 ER

见实现说明第 4 节。摘要 `version` 与 Task `version` 不是同一个锁：前者是摘要代际，后者是任务状态乐观锁。

Redis：无新设计。

## 2.4 最值得学习的文件（建议顺序）

1. `services/copilot/app/context/builder.py` — `build_resolver_seed`、`build_execution`。为什么拆两阶段：避免与 TaskResolver 互相调用。
2. `services/copilot/app/context/envelope.py` — `ContextEnvelope`、`public_debug`。为什么 extra=forbid：禁止把 Session/Token 塞进来。
3. `services/copilot/app/context/budget.py` — `apply_history_budget`、`apply_runtime_budget`。为什么按 turn 裁：工具 call/result 必须成对。
4. `services/copilot/app/context/rewrite.py` — `should_rewrite_for_knowledge`、`rewrite_knowledge_query`。为什么和 ERP 参数解析分开。
5. `services/copilot/app/api/v1/chat.py` — `_prepare_with_intent`、`_apply_envelope`。这是真正接入点。

辅助：`summary.py`、`snapshot.py`、`views.py`、`execution/context.py`、`alembic/versions/20261217_0022_v18_context_engineering.py`、`apps/copilot/src/components/ContextDebugCard.tsx`。

## 2.5 推荐阅读顺序（方法）

1. `ContextBuilder.build_resolver_seed`
2. `TaskResolver.resolve`（V17，不改循环）
3. `ContextBuilder.build_execution`
4. `apply_history_budget`
5. `rewrite_knowledge_query`
6. `execution_messages` / `for_specialist` / `for_rag_retrieval`
7. `capture_prepared_context` 与 `apply_constraint_intersection`
8. `CopilotWorkflow._agent_node` 中的运行时预算
9. `ToolExecutor._search_knowledge` 如何使用 `used_query`

---

# 第三层：深入研究

## 3.1 长上下文与 Token 成本

窗口被 System、工具 Schema、输出预留吃掉以后，真正留给历史的空间很小。把整段会话塞进每一个专业 Agent，既贵又容易串话。V18 的策略是：Single Agent 才带任务内工具协议；Specialist 只带目标+相关实体；Supervisor 只带结构化结果。

估算必须偏多。中文用旧的 `len/3` 会让系统以为还很宽裕，实际已经爆窗。账单级精确用量仍看提供商 `usage`，预算控制不依赖它。

## 3.2 摘要信息丢失

摘要只覆盖「已经很旧的轮次」。最近若干 turn 仍用原文。订单号、SKU、审批状态优先用 `entity_refs` / `confirmed_params`，不要从摘要句子里再解析一遍。库存金额必须重新查 ERP。

摘要失败时聊天继续，只是窗口更长或触发更狠的裁剪。

## 3.3 并发摘要更新

同一 Task 同时两轮预检：版本唯一约束 + `GENERATING` 部分唯一索引。冲突则用已有 READY。用 nested savepoint，避免把已经写入的 Task 整单回滚。

## 3.4 上下文与 Checkpoint

Envelope/Snapshot 不能从工具调用中间恢复 Graph。普通 Chat 进程死了仍按 V16 标 INTERRUPTED。不要把 Snapshot 当成 Checkpointer。

## 3.5 隔离与安全

跨任务：过滤 `business_task_id`，实体只从当前 Task 继承。  
跨用户/租户：所有摘要和快照查询带 tenant/user。  
调试：无治理读权限不发 `context_debug`，详情字段为空。  
快照有 `expires_at`，避免无限堆积全文。

## 3.6 生产优化

先把真 PG migration、真实改写样例和超长会话跑通。只有查询延迟成为瓶颈再考虑按 `tenant/user/conversation/task/version` 做只读缓存，缓存不能当权威。

## 3.7 操作剧本（本机有服务时）

以下假设 Copilot 8013、已登录、已执行 `20261217_0022`。**本轮开发机未跑通真实服务，下列不是已执行记录。**

1. 发送「采购审批制度」。预期 `NEW_TASK`，可能调用 `search_knowledge`。
2. 发送「那超过5万呢」。预期 `CONTINUE_TASK`，治理调试卡显示 Query Rewrite 触发，检索 query 含「采购审批」与「超过」。
3. 发送完整句「采购金额超过5万元时需要经过哪些审批流程？」。预期不改写。
4. 切到订单任务再问「查它的库存」。预期不把采购制度摘要带进库存 Prompt。
5. SQL：

```sql
SELECT id, version, status, left(content,80), covered_through_message_id
FROM copilot_task_summaries
WHERE conversation_id = :cid;

SELECT id, stage, payload, expires_at
FROM copilot_context_snapshots
WHERE conversation_id = :cid
ORDER BY id;
```

---

# 面试题（按模块，结合本仓库）

## Context Builder / Envelope

**1. 为什么不能让 TaskResolver 调用完整 Builder？**  
完整 Builder 需要 `business_task_id` 才能安全加载历史。Resolver 的工作就是产出这个 ID。循环会导致用未过滤历史判定任务。

**2. Envelope 为什么 forbid extra？**  
防止把 HTTP Session、ORM、Access Token 塞进「上下文对象」再传到后台或 Redis。

**3. public_debug 为什么删掉 Prompt？**  
调试要回答来源与预算，不需要把系统指令和工具原文泄漏到浏览器。

**4. 新消息 prepare 为什么只留当前句？**  
避免任务尚未确定时把售后 Pending 和订单结论提前送进模型窗口。

**5. extra_message_ids 干什么？**  
用户显式引用另一条消息时，允许跨任务带入该条，并在 Snapshot 里留下来源。不是看见实体就自动合并。

**6. LEGACY 重试如何处理？**  
`business_task_id IS NULL` 的旧消息只与同类无归属历史组窗，不并入当前焦点 Task。

## Token Budget

**1. 估算和精确有何区别？**  
估算用于硬限制，宁可多计。精确需要与模型匹配的 tokenizer；本仓库默认没有该依赖。

**2. 为什么按完整 turn 裁？**  
助手 `tool_calls` 与后续 `tool` 必须成对，否则模型协议损坏。

**3. 41390 何时出现？**  
保护字段（当前问题、目标、实体）裁完仍超窗。此时明确失败，不装哑巴。

**4. 为什么 Agent 循环还要再裁？**  
工具结果每轮变长。只在 HTTP 预检裁一次，第三轮工具后仍会爆窗。

**5. 安全余量和输出预留是什么？**  
给模型生成和提供商开销留空，避免「输入刚好塞满窗口」。

## Summary / Snapshot / Rewrite

**1. 摘要会删原始消息吗？**  
不会。摘要是旁路表。`covered_through_message_id` 只表示压缩覆盖范围。

**2. 为什么摘要里写「不是实时数据」？**  
防止模型把「昨天库存 1000」当成今天的数。

**3. Snapshot 能复现回答吗？**  
不能保证。温度、提供商、检索时效都会变。Snapshot 用于追责来源。

**4. 完整知识问题为什么不改写？**  
无意义的改写可能改掉用户原意，还多一次失败点。

**5. 改写失败怎么办？**  
用规则拼接或原文检索，不编造订单号。

**6. 为什么 Knowledge 不负责改写？**  
Copilot 才有任务边界和授权历史。两处各改一次会漂移。

**7. 改写结果能当 get_sales_order 的参数吗？**  
不能。ERP 参数走 Schema 校验与实体引用，不走自由文本改写。

**8. 谁能看调试卡？**  
`copilot:governance:read`。`copilot:use` 不够。

---

讲解时先说每一步做什么、为什么做，再出现函数名。能用自己的话走完「那超过5万呢」这一条链，就算过关。
