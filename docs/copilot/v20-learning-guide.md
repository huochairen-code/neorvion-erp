# V20 学习指南：自动记忆提取与长期记忆形成

配套实现说明：[v20-memory-extraction.md](v20-memory-extraction.md)

贯穿场景：**用户说「以后进行销售分析时，金额默认使用人民币。」系统当场正常回答；后台抽出长期记忆；下一次新会话做销售分析时，Context Builder 按需带上这条偏好，而「这次用美元」不会覆盖它。**

代码以当前仓库为准。V17 见 [v17-learning-guide.md](v17-learning-guide.md)，V18 见 [v18-learning-guide.md](v18-learning-guide.md)。V20 不替代前两版。本轮 Copilot pytest **308 passed / 20 skipped**，前端 vitest **94 passed**，`tsc -b` 通过。真实 PostgreSQL 升级、Worker、LLM 与浏览器登录 E2E 未跑。

---

# 第一层：必学内容

## 1. 业务背景与旧架构的问题

V17 记住的是「这一件事办到哪了」（订单号、待补参数）。  
V18 记住的是「这一轮模型看见了什么」（任务历史、摘要、预算）。  
它们都**不能**跨会话保存「以后默认人民币」。

旧架构的具体问题：

1. 新开会话是空白用户，偏好靠用户反复说。
2. 若把整段聊天当长期记忆，会把一次性订单号、实时库存和问候一起存下来。
3. 若在 Chat Runtime 里同步调提取 LLM，回答延迟和失败会绑在一起。
4. 没有墓碑：用户删了偏好，旧任务重试可能再写回来。

V20 收成一句话：**对话先正常结束，后台再判断值不值得记、记哪一类、会不会和已有记忆打架，下次只带少量 ACTIVE 记忆。**

V19 在本仓库中**并未实现**。V20 补齐最小长期记忆表，而不是另起一套。

## 2. 通俗竖向流程

```mermaid
flowchart TD
    A["用户发送消息"] --> B["Agent 正常回答"]
    B --> C["用户句和助手句都 COMPLETED"]
    C --> D["后台创建提取任务"]
    D --> E["规则先过滤"]
    E --> F["语义提取并校验"]
    F --> G["去重或冲突处理"]
    G --> H["ACTIVE 或 CANDIDATE"]
    H --> I["用户可确认、修改、删除"]
    I --> J["下一轮只读少量 ACTIVE"]
```

## 3. 修改前 vs 修改后

| | 修改前 | 修改后 |
|---|---|---|
| 「以后用人民币」 | 只存在于该会话历史窗口 | 可成为跨会话 ACTIVE 记忆 |
| 「这次用美元」 | 和长期偏好无法区分 | 一次性请求，不覆盖 |
| 提取失败 | 无此能力 | 原回答仍成功，Job 记失败原因 |
| Prompt | 无用户偏好模块 | Envelope 独立 `memories`，不混进 history |

## 4. 实际操作（本机有服务时）

假设 Copilot 8013、已执行 `20261220_0023`、Worker 已启动。**本轮开发机未跑通真实服务，下列是操作剧本，不是已执行记录。**

1. 打开 `/chat`，发送：`以后进行销售分析时，金额默认使用人民币。`
2. 预期：立刻收到 Agent 回复；`/memories` 稍后出现一条 ACTIVE `sales.analysis.currency`。
3. 新建会话，请求销售分析。治理调试卡可看到 `长期记忆` 与 `used_memory_ids`。
4. 发送：`这次用美元展示销售额。` 人民币记忆仍在。
5. 发送：`以后销售分析统一改为使用美元。` 旧行 SUPERSEDED，新行 ACTIVE。
6. 在记忆管理删除该条。再重放旧提取任务，不得复活。
7. 关闭「自动记忆提取」。新对话不再建 Job；已有记忆还在。

API 抽查：

```http
GET /api/v1/memories
PATCH /api/v1/memories/settings
{"auto_extract_enabled": false}
GET /api/v1/memories/jobs
```

最后一项需要 `copilot:governance:read`。

---

# 第二层：核心实现

## 2.1 核心文件（建议顺序）

1. `services/copilot/app/memory/scheduler.py`  
   `schedule_memory_extraction`：只在 COMPLETED 之后建 Job。
2. `services/copilot/app/tasks/memory_worker.py`  
   Redis BRPOP + PG 补偿扫描。
3. `services/copilot/app/memory/filter.py` + `extractor.py`  
   两阶段。目录外 Key 直接丢弃。
4. `services/copilot/app/memory/conflict.py`  
   `decide_write`：CREATE / DEDUP / SUPERSEDE / CANDIDATE / SKIP / DELETE。
5. `services/copilot/app/context/builder.py`  
   `load_memory_context`。Worker 不可用时对话仍可运行。

## 2.2 数据库与 ER

见实现说明第 4 节。ACTIVE 部分唯一索引是并发下「同一 Key 只有一个有效版本」的硬约束。

## 2.3 Redis

Key：`copilot:memory-extractions:v1`  
类型：LIST  
Value：`{tenant_id}:{user_id}:{job_id}`  
无 TTL。权威状态在 `copilot_memory_extraction_jobs`。

## 2.4 完整调用链（输入 / 处理 / 输出）

| 步骤 | 输入 | 处理 | 输出 |
|---|---|---|---|
| prepare | 用户原文 | 锁会话、占位 | PersistentTurn |
| build_execution | 当前句、Task | 过滤历史、摘要、预算、**少量 ACTIVE 记忆** | ContextEnvelope |
| 回答 | Envelope | 原 Chat Runtime | COMPLETED 助手消息 |
| schedule | conversation/run/message id | 幂等插入 Job + LPUSH | PENDING Job |
| Worker | Job ID | 过滤 → 提取 → 冲突写入 | ACTIVE/CANDIDATE 或 SKIPPED |

调用链必须对上这些真实名字，不要说成 Celery Task 或独立 Memory Service。

---

# 第三层：并发、可靠性、性能

## 3.1 并发

- Job 幂等：`tenant_id + assistant_message_id` 唯一。
- Worker：`acquire_job` 条件 UPDATE 租约。
- 记忆写入：`lock_key_rows` + ACTIVE/CANDIDATE 部分唯一索引。
- 用户删除与 Worker 同时写：行锁后看到 DELETED 墓碑，旧证据时间早于 `deleted_at` 则 SKIP。

## 3.2 可靠性

- 不在 LLM 期间持有长事务。`MemoryExtractionRunner` 先 commit 租约再调模型。
- Redis 入队失败：Job 仍 PENDING，扫描补偿。
- HTTP 断开：不影响已 commit 的 Job。
- 提取失败：原对话不变；Job FAILED，指数退避，耗尽 `max_attempts` 停止。
- 开关关闭：已排队任务继续跑完，但写入前再检查，关闭则 SKIPPED。清除记忆是另一条 `DELETE` API。

## 3.3 性能与生产扩展

本版本不做向量检索。Context 最多 `MEMORY_CONTEXT_MAX_ITEMS`（默认 5）条、`MEMORY_CONTEXT_MAX_TOKENS`（默认 400）。先把真实 migration 和 Worker 跑通，再考虑只读缓存。缓存不能当权威。

---

# 面试题（结合本项目）

**1. V17 任务记忆、V18 Envelope、V20 长期记忆有什么区别？**  
V17 记的是当前这件事的实体和参数，权威在 `copilot_business_tasks`。V18 记的是这一轮模型输入从哪来、多长，Envelope 不是第二份业务状态。V20 记的是跨会话用户偏好，隔离在 `tenant_id+user_id`，不能当 ERP 证据。

**2. 为什么不能在 Chat Runtime 里直接调提取 LLM？**  
回答时延和提取失败会绑在一起；HTTP 断开还会取消提取。V20 在 COMPLETED commit 之后只插 Job，由独立 Worker 调模型。

**3. 「这次用美元」为什么不能覆盖「以后用人民币」？**  
第一阶段把「这次/本次」当一次性请求；冲突层对不明确的更正只生成 CANDIDATE，不允许直接 SUPERSEDE ACTIVE。

**4. 用户删了记忆，旧提取任务重试为什么不能写回来？**  
DELETED 行是墓碑。`decide_write` 比较证据时间与 `deleted_at`；旧消息重放走 `deleted_tombstone`。只有删除之后的明确新表达才能 CREATE。

**5. Redis 丢了消息怎么办？**  
PostgreSQL 才是权威。Worker 扫描 `PENDING`、租约过期的 `RUNNING`、以及 `retry_count < max_attempts` 的 `FAILED`。

**6. 记忆会不会改工具白名单或审批规则？**  
不会。记忆只进 Envelope 的独立 system 段，并写明不能改变权限、Skill 范围和审批。PreparedExecutionContext 的 `allowed_tools` 仍按 IAM 求交。

**7. confidence=0.98 能不能单独决定写入？**  
不能。它只是未校准辅助信号。自动 ACTIVE 还要求用户明确表达、目录允许 `auto_save`、通过 Schema 和冲突层。推断只能 CANDIDATE。

**8. 切换租户后能不能带着人民币偏好？**  
不能。查询和写入都带当前 `tenant_id+user_id`。V20 不把个人记忆提升为租户级或全局记忆。
