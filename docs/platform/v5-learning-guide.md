# Platform V5 学习指南

配套实现：[v5-development-summary.md](v5-development-summary.md)

贯穿场景：**用户问「查询库存不足的商品」，Agent 错误地要求补充 SKU → 用户点踩「意图理解错误」→ 管理员顺着 Trace 把样本清洗、标注正确意图与工具 → 审核发布到 Agent 回归评测集 → 现有评测中台跑 REPLAY。**

先读第一层，再按推荐顺序打开源码。第三层不阻塞开发。

---

# 第一层：必学内容

## 1. 开发背景

V1 解决「去哪看数据」。V2 解决「这一次卡在哪」。V3 解决「以后能不能自动回归」。V4 解决「调用链是不是真的跨服务」。V5 解决「线上真实用坏的例子，能不能变成高质量评测题，而不是停留在吐槽」。

## 2. 整体业务流

```mermaid
flowchart TD
  A[用户在 Copilot/Knowledge 提问] --> B[助手回答]
  B --> C{点赞或点踩}
  C -->|点踩+原因| D[源服务反馈表幂等更新]
  D --> E[Platform 同步 feedbacks]
  E --> F[待治理样本池 COLLECTED]
  G[失败运行 / 评测失败 / Trace 手工选取] --> F
  F --> H[清洗 Pipeline]
  H -->|通过| I[PENDING_LABEL]
  H -->|脱敏失败/缺字段| J[INVALID]
  I --> K[人工标注]
  K --> L[PENDING_REVIEW]
  L -->|通过| M[APPROVED]
  L -->|驳回| I
  M --> N[写入源评测数据集并冻结新版本]
  N --> O[评测中台 REPLAY]
  O --> P[查看结果与样本关联]
```

这不是模型自动学习，只是把人工确认过的样本送进回归集。

## 3. 样本生命周期

```mermaid
stateDiagram-v2
  [*] --> COLLECTED
  COLLECTED --> CLEANING
  CLEANING --> PENDING_LABEL
  CLEANING --> CLEAN_FAILED
  CLEANING --> INVALID
  CLEAN_FAILED --> CLEANING
  PENDING_LABEL --> LABELED
  LABELED --> PENDING_REVIEW
  LABELED --> REJECTED
  PENDING_REVIEW --> APPROVED
  PENDING_REVIEW --> REJECTED
  REJECTED --> PENDING_LABEL
  APPROVED --> PUBLISHED
  PUBLISHED --> ARCHIVED
```

未审核不能 PUBLISHED。已发布只能归档，不能改标注覆盖历史评测。

## 4. 操作指南：从点踩到回归评测

1. Copilot 对错误回答点「没帮助」，选「意图理解错误」或「工具选择错误」。
2. Platform 同步 Copilot 数据源，或打开「用户反馈」确认记录和 Trace。
3. 管理员在 Trace 详情点「加入治理样本」，或等负面反馈自动入库。
4. 样本工作台执行清洗。
5. 填写正确意图（如低库存查询）、预期工具，保存并提交审核。
6. 审核通过后选择 Agent 评测对象，发布并冻结新版本。
7. 评测中台对该对象创建 REPLAY 任务，查看结果。`platform_sample_publications` 保存治理样本与评测 case 的关联。

库存数量只作为当时证据快照。标注里应写能力预期（该走哪类查询），不要把过期库存数字写成永久答案。

## 5. Redis

V5 没有新 Redis Key、TTL 或队列主题。清洗任务以 PostgreSQL `platform_sample_clean_jobs` 为准。现有 Platform Redis 锁仍只保护同步/调度。

## 6. 面试题（通俗回答）

**Q1：为什么反馈要写在 Copilot/Knowledge，而不是只写 Platform？**  
用户权限和会话所有权在源服务。Platform 挂了，对话和点踩仍应可用。Platform 只同步治理视图。

**Q2：为什么去重不能只按用户问题文本？**  
同一句「查库存不足」可能对应不同意图、工具结果和测试目的。hash 含 run、意图和工具列表。

**Q3：为什么 AI 预标注不能直接进评测集？**  
评测集是回归标准。规则/LLM 建议会错，必须人工确认，否则污染基线。

**Q4：发布时冻结数据集为什么不会改历史分数？**  
freeze 生成新版本快照。旧评测任务仍指向旧 version id。

**Q5：动态库存为什么不能当标准答案？**  
库存会变。样本应固化当时证据，并标注「应调用低库存查询能力」，而不是「当时是 12 件」。

**Q6：并发两个人同时标注会怎样？**  
提交带 `lock_version`。不一致返回 409，不会静默覆盖。

**Q7：Platform 为什么一度同步不到 Copilot 评测集？**  
导出上下文 `user_id=0`。数据集按创建人过滤时，服务账号什么都看不见。无 user_id 时应按租户列出，不能冒充成某个用户。

**Q8：点踩失败能不能让对话 500？**  
不能。反馈表未迁移时会话详情应降级为空反馈，提交失败只提示、不中断聊天。

---

# 第二层：核心实现

## 1. 最值得学习的文件

1. `services/platform/app/services/governance_data.py` — 采集到发布的业务编排。
2. `services/platform/app/services/cleaning.py` — 脱敏、去重 hash、完整性、动态数据。
3. `services/platform/app/services/sample_lifecycle.py` — 合法状态转换。
4. `services/copilot/app/services/feedback.py` — 租户内幂等反馈与执行证据快照。
5. `services/platform/app/api/v1/governance_data.py` — 治理 API 与权限边界。

## 2. 方法级调用链（点踩）

```text
MessageFeedback.submit
  → PUT /api/v1/conversations/{id}/messages/{id}/feedback
  → FeedbackService.upsert
      → ConversationRepository.get（会话属于当前用户）
      → 校验助手消息且非 RUNNING
      → _evidence_snapshot（上一问、AgentRun、ToolRun、Skill、Intent）
      → copilot_message_feedbacks 插入或更新
Platform DataSyncService._sync_tenant
  → GET /internal/platform/feedbacks
  → RuntimeEvent upsert
  → GovernanceDataService.ingest_synced_feedbacks
      → upsert_feedback_payload
      → collect_from_feedback（DOWN 才进样本池）
```

清洗：`POST /samples/{id}/clean` → `enqueue_clean` → `worker.schedule_clean` → `execute_clean_job` → `clean_snapshot` → `SampleCleanRun`。

发布：`publish` → 校验 APPROVED + 人工确认标注 → Copilot/Knowledge `evaluation/datasets/{id}/cases` → 可选 `freeze` → `SamplePublication`。

## 3. 数据库 ER

```mermaid
erDiagram
  copilot_messages ||--o{ copilot_message_feedbacks : feedback
  conversations ||--o{ message_feedbacks : feedback
  platform_ai_feedbacks ||--o| platform_governance_samples : collect
  platform_governance_samples ||--o{ platform_sample_clean_runs : history
  platform_governance_samples ||--o{ platform_sample_clean_jobs : async
  platform_governance_samples ||--o{ platform_sample_annotations : versions
  platform_governance_samples ||--o{ platform_sample_reviews : audit
  platform_governance_samples ||--o{ platform_sample_publications : eval_link
  platform_eval_targets ||--o{ platform_sample_publications : dataset
```

源反馈表在租户库。治理表在 `neorvion_platform`。

## 4. 异常与并发

| 场景 | 行为 |
|---|---|
| 重复反馈 | 同一 `(tenant,user,message)` 更新 |
| 重复采集 | `source_key` 唯一；已 PUBLISHED 不覆盖 |
| 脱敏失败 | 清洗 REJECTED/INVALID，标注页只见 `[REDACTED]` |
| 清洗失败 | `CLEAN_FAILED`，可 retry 新任务 |
| 跨租户 | TenantScope；发布时 target.tenant_id 必须等于样本 |
| 无权限审核 | 写接口 `AdminPrincipal` |
| 并发标注 | `lock_version` + 409 |
| 重复发布 | `(sample_id, target_id)` 返回已有记录 |
| Trace 缺失 | 仍可手工导入；清洗记 MISSING_SOURCE |
| 已冻结数据集 | 只 freeze **新**版本，不改旧快照 |

---

# 第三层：深入研究

- 与 V3 `EvalRegressionCase` 的分工：回归候选仍服务评测失败草稿；V5 样本服务线上反馈与标注质量。
- 清洗规则版本 `CLEAN_RULE_VERSION`，历史 `clean_runs` 不可变。
- 近似去重可在 `content_hash` 旁加 embedding，当前未做。
- 4 核 4G：清洗在现有 asyncio worker 内同步跑正则，不另起进程池。

## 测试结果与未验证项

已通过：

- 单元：Platform 12、Copilot 反馈 3、Knowledge 反馈 2、Copilot ChatMessage vitest。
- 真实库：会话 44 / 消息 298 点踩幂等更新；Platform 同步后样本 #1 清洗 PASSED、标注审核、发布并冻结 Copilot 数据集 version 1。
- 评测中台 REPLAY job 4：`source_case_id=gov-1-feedback:1` 判定 PASSED（确定性规则），任务仍可能继续收尾。
- 浏览器：Copilot 反馈表单（意图理解错误等 9 类原因）、Platform 治理看板真实指标、样本详情可跳转 Trace。

局限：

- Copilot 嵌在 Wujie 里时，「提交点踩」容易被底部输入框挡住，本环境用同一登录会话的 API 完成提交。
- Platform 导出原先用 `user_id=0` 读不到租户数据集/冻结版本/Run，已改为无 user_id 时按租户查询。
- 未接真实 LLM 预标注；近似语义去重未做。
- 三个库的 Alembic 需分别 `upgrade head`（本机已升）。
