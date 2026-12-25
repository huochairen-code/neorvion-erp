# Platform V5 开发说明

配套学习：[v5-learning-guide.md](v5-learning-guide.md)  
总览：[platform-architecture-guide.md](platform-architecture-guide.md)

代码以当前仓库为准。V5 在 V1～V4 数据中台、评测中台、安全风控、OTel Trace 之上，补齐 **用户反馈 → 样本池 → 清洗 → 标注 → 审核 → 评测集回归** 闭环。不新增微服务，不引入 Kafka / ES。

## 1. V5 解决的问题

V4 能顺着 Trace 看一次请求卡在哪，V3 能把失败运行变成回归候选。但仍缺：

1. Copilot / Knowledge 回答区没有点赞点踩，真实用户问题进不了治理池。
2. 评测回归案例只有 DRAFT/CONFIRMED，没有清洗、脱敏、动态数据标记和标注工作台。
3. 负面反馈、工具失败、RAG 质量问题、评测失败、Trace 手工选取没有统一样本池。
4. 未审核样本可能被误写入正式评测集。

V5 补的是 **数据治理闭环**，不是再做一套评测引擎，也不是模型微调。

## 2. 能力复用矩阵（审查结论）

| 已有能力 | 实际位置 | V5 复用方式 | 是否新建 |
|---|---|---|---|
| 用户反馈 | Copilot / Knowledge **原先没有** | 源服务落库 + Platform 同步 | 是：源表 + 同步流 |
| Trace / Run / request_id | `platform_traces`、AgentRun、RetrievalLog | 反馈和样本只存引用与结构化快照 | 否 |
| 回归候选 | `platform_eval_regression_cases` | 继续给评测失败草稿用；治理样本独立生命周期 | 否，不复用该表当标注台 |
| 评测数据集 / freeze / 加 case | Copilot/Knowledge `platform_export` | 审核通过后写入源数据集并冻结**新**版本 | 否 |
| 脱敏 | `app.core.redaction` | 清洗 Pipeline 调用并扩展身份证/地址/口令残留检测 | 扩展 |
| RBAC / 租户范围 | `ScopeService` + IAM grant | 治理接口全部走 TenantScope；写操作 ADMIN | 否 |
| 异步任务 | Platform worker + recover_loop | 清洗任务 `schedule_clean` | 扩展 |
| 审计 | `PlatformAuditLog` | 采集/清洗/标注/审核/发布都写审计 | 否 |

V4 未完成项对本闭环的影响：默认 OTel 关闭、Jaeger 内存存储、浏览器 E2E 先前未跑。治理样本以业务 Trace / request_id / run_id 为准，OTel ID 只作附加引用。

## 3. 实际完成功能

### 3.1 用户反馈

Copilot `PUT /conversations/{id}/messages/{id}/feedback`，Knowledge 同路径。同一用户同一消息幂等更新。点踩必须选原因。提交失败不影响对话。只允许反馈自己会话里的助手消息。

### 3.2 样本采集

来源：负面反馈同步、Agent/工具失败、RAG 检索、评测失败、Trace 手工选取、手工导入。`source_key` 去重，已发布样本不覆盖。

### 3.3 清洗

异步任务。原始快照保留，清洗结果写入 `clean_runs`。脱敏失败的样本不得把敏感原文送进标注页。库存等动态数据打标，禁止当作永久正确答案。

### 3.4 标注 / 审核 / 发布

按 COPILOT / RAG 校验不同字段。规则预标注 `RULE_ASSIST` 未确认不能进评测集。`lock_version` 防并发覆盖。审核通过后才能发布。重复发布同一评测对象幂等。冻结只新增版本。

## 4. 数据库与 Redis

迁移：

- `services/copilot/alembic/versions/20261225_0025_v5_message_feedback.py`
- `services/knowledge/alembic/versions/20261225_0015_v5_message_feedback.py`
- `services/platform/alembic/versions/20261225_0005_platform_v5.py`

V5 **未新增 Redis Key**。清洗任务状态在 PostgreSQL；现有 Redis 锁仍只用于同步/调度，不承担治理状态。

## 5. 测试状态

| 项 | 状态 |
|---|---|
| 反馈校验、去重键、清洗、状态机、标注校验 | 已通过（Platform 12、Copilot 3、Knowledge 2） |
| Copilot 回答区反馈按钮渲染 | 已通过（ChatMessage vitest 含在 97 条内） |
| 源服务反馈 API 真实库联调 | 已通过：会话 44 消息 298 幂等点踩写入 `copilot_message_feedbacks` |
| 同步反馈流 + 发布到冻结数据集 | 已通过：样本 #1 `USER_FEEDBACK` → 清洗 PASSED → 审核 APPROVED → 发布到 Copilot 数据集 `V5-Agent回归-低库存查询` 并冻结 version 1 |
| 浏览器 | Copilot 回答区点踩表单、Platform 治理看板与样本详情已用真实数据打开；Wujie 内「提交点踩」点击被输入框遮挡，改由已登录会话 API 提交 |
| 评测中台 REPLAY | 任务已真实创建并跑起来（job 4 RUNNING，source_run_id=2，已有 1 条 case）；此前失败原因是 Platform 导出用 user_id=0 读不到租户数据集/版本/Run，已修 |

## 6. 未完成 / 可接受局限

- 未接真实 LLM 预标注，只用规则从执行证据生成建议。
- 近似语义去重只预留 hash 扩展，当前是精确 hash + source_key。
- 未把治理样本自动改 Prompt / 微调模型。
- 小规模运营，无复杂会签工作流。

## 7. 推荐提交说明（不要自动执行）

```text
feat(platform): 实现 AI 数据治理闭环（反馈、清洗、标注、审核、评测接入）
```
