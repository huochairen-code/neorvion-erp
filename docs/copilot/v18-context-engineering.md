# V18：Context Engineering 与统一上下文管理

日期：2026-12-17。仓库：`D:\learn\myProject\neorvion-erp`。

本文是 V18 的**实现说明与验收记录**。学习向导见 [v18-learning-guide.md](v18-learning-guide.md)。问题记录：[questions/0014-context-engineering.md](questions/0014-context-engineering.md)。

V16 执行可靠性与 V17 业务 Task 仍然有效。V18 不替代它们，也不提前做 V19 长期记忆。

**本轮只改 Copilot 与 Copilot 前端。** Knowledge 服务没有引入 Task 或二次 Query Rewrite。未引入 Redis 上下文缓存。未给普通 Chat 加 PostgresSaver。

---

## 验收结论

| 问题 | 结论 |
|---|---|
| V18 实际完成了什么？ | 两阶段 Context Builder、ContextEnvelope、Token Budget 降级、任务级增量摘要表、知识检索 Query Rewrite、紧凑 Snapshot、PreparedExecutionContext v18、前端治理调试卡。 |
| 是否与 TaskResolver 循环调用？ | 否。第一阶段只产出 ResolverSeed；Resolver 不构建 Envelope；任务落库后再 build_execution。 |
| Envelope 会不会弄丢 V16 交接？ | 否。Envelope 只描述「模型看到什么」；后台仍只接受 PreparedExecutionContext。v18 字段为附加快照。 |
| Redis？ | **未新增。** 摘要并发靠 PostgreSQL 版本唯一约束与 GENERATING 部分唯一索引。 |
| 真实环境是否验收？ | **没有。** 本机 Copilot pytest **297 passed / 18 skipped**；前端 vitest **93 passed**；`tsc -b` 通过。真实 PostgreSQL 升级、Redis、LLM、ERP、浏览器 E2E 均为 BLOCKED。 |

---

## 1. 开发前审查（以源码为准）

| 问题 | 审查结果 |
|---|---|
| 各模块如何读历史 | Intent：`ContextResolver` 最近 8 条再留 4 用户 + 2 助手。Chat：`recent_completed_messages` + `sanitize_history`。Specialist：单条 query 截断，不带父历史。 |
| 筛选键 | V17 已按 `business_task_id`；LEGACY 重试只用 `IS NULL`；`extra_message_ids` 显式引用。 |
| TaskResolver | 规则优先，AMBIGUOUS 才可能 LLM。候选来自 `copilot_business_tasks`，不是整段 messages。 |
| 重复拼装 | `_prepare_with_intent` 先 Task 再售后/Intent/Skill。V18 之前 prepare() 仍先装会话窗口。 |
| 仅最近 N 条？ | 有条数上限，另有字符估算 Token。不是精确 tokenizer。 |
| 摘要 / Token / Rewrite / Snapshot | V18 前均未作为统一能力存在。`IntentContext.message_summaries` 是意图诊断，不是压缩摘要。 |
| State / Checkpoint / Prepared | CopilotState 只在内存；普通 Chat 无 Checkpointer；Prepared 是预检契约。 |
| Knowledge 依赖历史的查询 | `search_knowledge` 把模型给的 `query` 原样发给 Knowledge，Knowledge 不改写。 |
| 污染风险 | Task 过滤后仍可能在预检窗口混入；实体若从别的任务历史提升会串话。V17 已禁止未授权 ID。 |
| V16/V17 回归 | 本轮 pytest 覆盖原测试文件；真实 migration 未跑，不构成发布通过。 |

高风险缺陷：预检先装未过滤历史。V18 将 `PersistentChatService.prepare()` 新消息路径改为只保留当前用户句，任务确定后再由 Builder 装任务历史。

---

## 2. 调用顺序（源码）

持久化 Chat：

1. `PersistentChatService.prepare` — 幂等、锁会话、写占位。**新消息历史仅为当前用户句。**
2. `_prepare_with_intent`
3. `ContextBuilder.build_resolver_seed` — 当前句、候选任务摘要、最多 4 条近期用户句
4. `BusinessTaskService.resolve_and_apply` / `TaskResolver.resolve` — **不回调 Builder**
5. `ContextBuilder.build_execution` — 任务边界历史、sanitize、摘要、预算、知识改写、快照
6. `execution_messages` → `turn.history`；Intent 用 `recent_dicts`；Skill 仍用当前目标文本
7. HTTP 捕获 `PreparedExecutionContext`（`schema_version=v18`）
8. 后台 `apply_constraint_intersection` 恢复约束、改写 query、预算快照
9. Agent 多轮 `_agent_node` 再跑 `apply_runtime_budget`，避免只在预检裁一次

---

## 3. 四类对象

| 对象 | 职责 | 持久化 |
|---|---|---|
| ContextEnvelope | 本轮任务材料、来源、预算、改写轨迹 | 紧凑 Snapshot JSON，不是全文 Prompt |
| PreparedExecutionContext | 后台执行契约：Skill 版本、白名单、effective_task、task_version | Redis 任务参数仍禁止写 Token |
| LangGraph State | 当前 Graph 的 messages / tool_rounds | 普通 Chat 进程内 |
| Checkpoint | 可恢复节点 | 仅独立 Workflow；Chat 没有 |

---

## 4. 数据库

增量迁移：`services/copilot/alembic/versions/20261217_0022_v18_context_engineering.py`  
`revision=20261217_0022`，`down_revision=20261216_0021`。**未改已发布历史 Migration。**

### copilot_task_summaries

按 Task 增量摘要。原文 `copilot_messages` 不删不改。

- PK `id`；UQ `tenant_id+id`；UQ `tenant_id+business_task_id+version`
- 部分唯一：同一 Task 最多一条 `GENERATING`
- FK 到会话 owner 与 `copilot_business_tasks`（CASCADE）
- 多租户：所有查询带 tenant/user

### copilot_context_snapshots

紧凑来源快照。`expires_at` 默认 90 天。不含 System Prompt、工具原文、凭证。

- FK 会话、消息 CASCADE；Task SET NULL
- 索引：message、task、expiry

### 事务与并发

摘要插入使用 nested savepoint。版本冲突或 GENERATING 冲突时降级到已有 READY 或原文窗口。失败不回滚已写入的业务 Task。

```mermaid
erDiagram
    copilot_conversations ||--o{ copilot_business_tasks : contains
    copilot_business_tasks ||--o{ copilot_messages : owns
    copilot_business_tasks ||--o{ copilot_task_summaries : summarized_by
    copilot_conversations ||--o{ copilot_context_snapshots : traces
    copilot_messages ||--o{ copilot_context_snapshots : about
    copilot_business_tasks ||--o{ copilot_context_snapshots : optional
```

回退：`alembic downgrade 20261216_0021` 删除两张新表，不删除消息或 Task。

---

## 5. Redis

**未新增 Key。** 继续 V16 lease / SSE / cancel。摘要与快照以 PostgreSQL 为权威。Redis 不可用时 Chat 行为与 V16 相同，不额外失败。

---

## 6. Token Budget

组成：模型窗口 − 输出预留 − 安全余量 − System − 工具定义 − 当前用户句。剩余给历史、摘要、工具结果、RAG。

计量：默认保守估算（CJK 2 token/字，其余约 3 字符 1 token）。未安装 tiktoken 时不假装精确。`method=estimate` 或 `provider`。

降级顺序（确定性）：

1. 删除重复轮次
2. 从旧到新丢掉完整 turn（保持 tool 成对）
3. 压缩较早 tool 正文
4. 用任务摘要替代更旧原文
5. 仍不够则 `AppError` 41390，不静默丢掉当前问题、任务目标、实体、权限约束

Agent 每轮模型调用前 `apply_runtime_budget`。

---

## 7. Query Rewrite

仅知识检索。完整独立问题不改写。指代无法确定时保持原文（沿用澄清）。超时/失败用规则结果或原文。

保留 `original_query` / `rewritten_query` / `used_query` / reason / 来源消息 / 模型 / 耗时。

`search_knowledge` 只替换检索 query。不把改写文本写入 ERP 工具参数。Knowledge 服务不二次改写。

---

## 8. 前端

`ContextDebugCard` 复用运行详情区域。展示当前 Task、历史条数、来源、摘要、改写、Token、裁剪原因。

仅 `copilot:governance:read`：SSE `context_debug` 与详情 `context_debug`。普通用户看不到。不展示 System Prompt。

---

## 9. 场景与验证

| 场景 | 源码策略 | 本轮验证 |
|---|---|---|
| 同一任务连续追问 | Task 历史 + 实体继承，库存重新查 | 单元：views / V17 回归 |
| 任务切换 | 只加载选定 Task 消息 | V17 回归 + Builder 任务过滤 |
| 超长历史 | Budget + 摘要 | 单元：`test_token_budget_*`、`should_summarize` |
| 知识追问改写 | 「那超过5万呢」+ 采购审批背景 | 单元：`test_followup_knowledge_question_*` |
| 完整问题不改写 | 独立制度问题 | 单元：`test_complete_knowledge_question_*` |
| 跨租户 | Snapshot/Summary 带 tenant | 集成测试已写，无 `COPILOT_TEST_DATABASE_URL` 则 skip |
| 摘要失败 / 模型超时 | 降级原文 | 单元 + Fake Session 路径不阻断 Chat |
| Redis 不可用 | 与 V16 相同 | 未新增 Redis 逻辑 |
| V16/V17 回归 | 交接、TaskResolver、Pending | pytest 297 passed / 18 skipped |

---

## 10. 测试证据（本轮实测）

| 层 | 结果 |
|---|---|
| 已实现 | 是。默认持久化 Chat 已接入两阶段 Builder。 |
| 单元 / HTTP | Copilot `uv run pytest`：**297 passed，18 skipped**（2026-12-17 本机）。含 `tests/test_v18_context_engineering.py`。 |
| 数据库集成 | `tests/test_v18_postgres_integration.py` 在未配置测试库时 **skip**。**BLOCKED**。 |
| 真实模型 | **BLOCKED**。改写/摘要 LLM 路径未对 DeepSeek/百炼联调。规则改写有单测。 |
| 浏览器 E2E | **BLOCKED**。未打开 Copilot 页面。前端 vitest **93 passed**；`tsc -b` 通过。 |
| 生产验收 | **未做**。未执行 Alembic upgrade。 |

Mock 通过 ≠ 真实模型验收。

---

## 11. 能力边界

- 不把摘要当库存/金额/审批的实时数据。
- 不把 Query Rewrite 当已校验 ERP 参数。
- 不创建 V19 `copilot_user_memories`。
- 不为学习 Redis 而加缓存。
- 快照不能保证复现非确定性模型输出。
