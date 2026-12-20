# V20：自动记忆提取与长期记忆形成

日期：2026-12-20。仓库：`D:\learn\myProject\neorvion-erp`。

学习向导见 [v20-learning-guide.md](v20-learning-guide.md)。

V16 执行可靠性、V17 业务 Task、V18 Context Engineering 仍然有效。V20 不替代它们，也不把个人记忆提升为租户级或跨服务记忆平台。

**本轮只改 Copilot 与 Copilot 前端。** 未引入 Celery、向量检索、Memory Graph 或全量历史重提取。

---

## 验收结论

| 问题 | 结论 |
|---|---|
| V19 是否已有长期记忆？ | **没有。** 无 `v19*` 文档、无 `copilot_user_memories`、无记忆 API/页面。V18 明确把「以后默认人民币」留给后续版本。 |
| V20 实际完成了什么？ | 最小长期记忆存储、异步提取任务、两阶段提取、规范化 Key、去重/冲突/墓碑删除、用户管理页、V18 Context Builder 最小接入、V20-MEMORY-EVAL 确定性回放。 |
| 是否阻塞 Chat/SSE？ | 否。提取在 `finish_message` 已 COMMIT 之后调度；Worker 独立生命周期。 |
| 是否第二套任务记忆？ | 否。不写入 `copilot_business_tasks`，不改 LangGraph Checkpoint。 |
| Redis？ | 新增队列 `copilot:memory-extractions:v1`，只投递 `tenant_id:user_id:job_id`。权威状态在 PostgreSQL。 |
| 真实环境是否验收？ | **没有。** 确定性单测已通过；真实 PostgreSQL 升级、Redis Worker、真实 LLM、浏览器 E2E 均为 BLOCKED。不得把 Mock 提取率写成生产准确率。 |

---

## 1. 开发前审查（以源码为准）

| 检查项 | 结果 |
|---|---|
| V19 模型 / Repository / Service / API / 前端 | 不存在 |
| V17 任务记忆 | `copilot_business_tasks`，会话内短期任务状态，不能当长期偏好 |
| V18 Envelope | 任务历史、摘要、预算、改写；无跨会话用户偏好 |
| 完成链路 | Chat 与 SSE 都经 `PersistentChatService.complete_without_run` 或 `_record_event(done)` |
| 队列基础设施 | `app/tasks/queue.py` Redis LIST + Worker 租约扫描，可复用 |
| 前端记忆入口 | 无，需新增 `/memories` |

---

## 2. 通俗流程

```mermaid
flowchart TD
    U["用户：以后销售分析默认人民币"] --> FE["Copilot 前端 streamChat"]
    FE --> HTTP["HTTP：正常回答，不调提取 LLM"]
    HTTP --> PG1["PostgreSQL 写入用户消息和 COMPLETED 助手消息"]
    PG1 --> JOB["创建 MemoryExtractionJob PENDING"]
    JOB --> REDIS["Redis LPUSH copilot:memory-extractions:v1"]
    REDIS --> W["memory_worker 领取租约"]
    W --> F1["规则过滤问候/一次性/敏感/注入"]
    F1 --> LLM["LLM 或 Mock 确定性提取"]
    LLM --> VAL["Pydantic + 目录校验 memory_key"]
    VAL --> CFL["去重 / 更新 / 冲突 / 墓碑"]
    CFL --> MEM["写入 copilot_user_memories"]
    MEM --> NEXT["下一轮 ContextBuilder 只读少量 ACTIVE"]
```

---

## 3. 修改前与修改后

修改前：对话结束后没有任何跨会话偏好。新会话不会知道「默认人民币」。

修改后：对话成功完成后异步提取；明确偏好可自动 ACTIVE；推断只进 CANDIDATE；下一轮 Envelope 独立附带少量记忆，不混进历史消息。

---

## 4. 数据库

迁移：`services/copilot/alembic/versions/20261220_0023_v20_memory_extraction.py`。

| 表 | 职责 |
|---|---|
| `copilot_user_memory_settings` | 每租户用户一份；`auto_extract_enabled`。关闭提取 ≠ 删除记忆 |
| `copilot_user_memories` | 长期记忆。部分唯一索引保证同一 Key 最多一条 ACTIVE、一条 CANDIDATE |
| `copilot_memory_extraction_jobs` | 提取任务权威状态。`tenant_id + assistant_message_id` 幂等 |
| `copilot_memory_sources` | 来源追溯。会话删除 SET NULL，记忆本身保留 |
| `copilot_memory_revisions` | 变更轨迹 |

隔离边界：`tenant_id + user_id`。切换租户不得复用原租户业务偏好。

```mermaid
erDiagram
    copilot_user_memory_settings ||--|| copilot_user_memories : "同一 tenant+user"
    copilot_user_memories ||--o{ copilot_memory_sources : memory_id
    copilot_user_memories ||--o{ copilot_memory_revisions : memory_id
    copilot_memory_extraction_jobs ||--o{ copilot_memory_sources : extraction_job_id
    copilot_conversations ||--o{ copilot_memory_extraction_jobs : "SET NULL"
    copilot_user_memories {
        bigint tenant_id
        bigint user_id
        string memory_key
        string status
        int version
    }
    copilot_memory_extraction_jobs {
        bigint assistant_message_id
        string status
        string skip_reason
        int retry_count
    }
```

---

## 5. Redis

| 项 | 实际值 |
|---|---|
| Key | `copilot:memory-extractions:v1`（`MEMORY_QUEUE_KEY`） |
| 类型 | LIST |
| Value | `{tenant_id}:{user_id}:{job_id}`，无 Prompt、无记忆正文、无 JWT |
| TTL | 无。丢消息靠 PostgreSQL 扫描 PENDING / 过期 RUNNING / 可重试 FAILED |
| 生命周期 | 对话完成后 LPUSH → Worker BRPOP → 条件 UPDATE 领取租约 |
| 入队失败 | Job 已在 PG 为 PENDING，Worker 补偿扫描可领取 |
| 选型原因 | 与 V9 评测、V10 洞察相同模式，不新引入 Celery |

---

## 6. 真实源码调用链

### 6.1 对话完成 → 提取任务

1. `apps/copilot/src/api/chat.ts` `streamChat`
2. `app/api/v1/chat.py` SSE/普通 Chat 预检
3. `PersistentChatService.prepare` 写入当前用户句
4. Graph 完成：`PersistentChatService._record_event` 在 `done` 且 `finish_message` 写成 `COMPLETED` 并 `commit` 后调用 `schedule_after_completed_turn`
5. 澄清完成：`complete_without_run` 同样在 commit 后调度
6. `app/memory/scheduler.py` `schedule_memory_extraction`：开关关闭、消息非 COMPLETED、重复 `assistant_message_id` 则跳过或只补入队
7. `app/tasks/memory_queue.py` `enqueue_memory_extraction`

失败、取消、INTERRUPTED、TIMED_OUT 路径只 `finish_message` 为非 COMPLETED，不调度。

### 6.2 Worker

1. `python -m app.tasks.memory_worker`
2. `pop_memory_extraction` 或 `scan_recoverable_memory_jobs`
3. `MemoryExtractionRunner.execute`：`acquire_job` 条件 UPDATE
4. 再读自动提取开关；关闭则 `SKIPPED / auto_extract_disabled`
5. `phase1_skip_reason` → `MemoryExtractor.extract`（调用 LLM **不**持有长事务）
6. `MemoryApplyService.apply_candidates` 行锁 + 部分唯一索引
7. Job `SUCCEEDED` / `FAILED`（有上限退避）/ `SKIPPED`

### 6.3 下一轮使用

1. `_prepare_with_intent` → `ContextBuilder.build_execution`
2. `load_memory_context` 只读 `ACTIVE`，按任务类型和当前句打分，限制条数与 Token
3. `for_single_agent` 增加独立 system 段；`public_debug` 记录 `used_memory_ids` / `used_memory_versions`
4. 记忆加载失败时对话继续

---

## 7. 推荐阅读的核心文件

1. `app/memory/scheduler.py` — `schedule_memory_extraction`
2. `app/memory/runner.py` — `MemoryExtractionRunner.execute`
3. `app/memory/conflict.py` — `decide_write`
4. `app/memory/extractor.py` — `MemoryExtractor.extract` / `deterministic_extract`
5. `app/context/builder.py` — `build_execution` 中的 `load_memory_context`

---

## 8. 页面与 API

用户（`copilot:use`）：

- `GET/PATCH /api/v1/memories/settings`
- `GET /api/v1/memories`
- `PATCH /api/v1/memories/{id}`
- `POST /api/v1/memories/{id}/confirm|reject`
- `DELETE /api/v1/memories/{id}`
- `GET /api/v1/memories/{id}/sources/{conversation_id}`（再校验会话归属）

治理读（`copilot:governance:read`）：

- `GET /api/v1/memories/jobs`

前端：`/memories` 记忆管理。普通用户看不到 Lease/Worker 术语。

---

## 9. 异常语义

| 场景 | 行为 |
|---|---|
| 跨租户 / 同租户其他用户 | Repository 带 `tenant_id+user_id`，返回 40491，不泄露存在性 |
| 关闭自动提取 | 不再创建新 Job；已排队任务会执行，写入前再读开关，关闭则 SKIPPED |
| 删除 vs Worker 并发 | `SELECT ... FOR UPDATE` + ACTIVE 部分唯一索引 |
| 重复完成同一助手消息 | `uq_copilot_memory_extraction_jobs_assistant` |
| Redis 入队失败 | Job 留 PENDING，扫描补偿 |
| Worker 崩溃 | 租约过期后重新领取；写入幂等 |
| LLM 超时 / 非法 JSON | 有限重试，记录 `error_message`，原对话已完成 |
| Prompt Injection / 敏感信息 | 第一阶段 SKIPPED |
| 助手编造用户事实 | 用户原文过短/问候则跳过；不得把助手当唯一证据 |
| 「这次用美元」 | 一次性过滤或 temporary_override，不覆盖人民币记忆 |
| 会话软删除 | 来源跳转 40494；记忆仍在 |
| SUPERSEDED / CANDIDATE / DELETED | Context Builder 不读 |

---

## 10. 测试与真实环境

确定性：`tests/test_v20_memory_extraction.py`，V20-MEMORY-EVAL 14 条全部通过。指标分母见 `app/memory/evaluation.py` `aggregate_memory_metrics`。

PostgreSQL 集成：`tests/test_v20_memory_postgres.py`，未配置 `COPILOT_TEST_DATABASE_URL` 时 skip。

本轮记录：

- Copilot pytest：**308 passed / 20 skipped**（含 V20 确定性评测；2 条 V20 PG 集成因未配置 `COPILOT_TEST_DATABASE_URL` 跳过）
- 前端 vitest：**94 passed**；`tsc -b` 通过
- 真实 alembic upgrade、Redis Worker、真实模型、浏览器 E2E：**BLOCKED**
- LIVE 模型 Precision/Recall/时延/Token：**null**，未虚构

---

## 11. 未完成

- 目标库执行 `20261220_0023` upgrade/downgrade
- 启动 `copilot-memory-worker` 做场景一～五真实验收
- 真实模型提取评测（不得用 Mock 准确率代替）
- 浏览器记忆管理、来源跳转、租户切换 E2E
