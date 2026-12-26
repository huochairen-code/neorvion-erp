# Platform V6 开发说明

配套学习：[v6-learning-guide.md](v6-learning-guide.md)  
总览：[platform-architecture-guide.md](platform-architecture-guide.md)

代码以当前仓库为准。V6 把评测中台从「调度源服务 + 展示结果」推进到 **真实执行、真实判断、真实追踪**。不在 Platform 内重写 Agent 或 RAG，不引入 Celery / Kafka / 独立评测微服务。

## 1. V6 解决的问题

V1～V5 已有评测对象、任务、对比、门禁、治理样本。但 Copilot 默认仍是 **REPLAY**：读冻结 fixture，走 `AgentHarness.wrap_replay_case`，**不进入 LangGraph**。`END_TO_END` 在 V24 是环境能力门禁，不是完整 Chat 链路。Knowledge RAG 评测已经真实检索，但 Platform 侧缺少统一评估器、失败分类和 LIVE/E2E 配置表达。

V6 补的是 **统一 Evaluation Engine + Copilot LIVE 执行器 + 多维度评估器 + 可追溯报告**，不是再堆一套指标名称。

## 2. 能力复用矩阵（审查结论）

| 已有能力 | 实际位置 | V6 复用方式 | 是否新建 |
|---|---|---|---|
| 评测对象 / 任务 / Case 结果 | `EvalTarget` / `EvalJob` / `EvalCaseResult` | 扩展字段，不换表 | 扩展 |
| REPLAY 执行 | Copilot `ReplayEvaluationRunner` | 默认仍用它；wrap_replay 仅 REPLAY | 否 |
| SELECTOR_LIVE / INTENT_LIVE | Copilot 部分真实选型 / 意图 | 保留；与 LIVE 分流 | 否 |
| Knowledge RAG 评测 | `EvaluationRunService` + RetrievalService.search | Platform 触发实验 Run，RagEvaluator 读源指标 | 扩展 overrides |
| Harness / PersistentChat | Copilot V24 | LIVE Runner 调 `prepare` + `start_persistent_run` | 否，不复制 Prompt |
| ToolPolicy / 审批 / 写工具黑名单 | Harness + `WRITE_TOOLS` | LIVE 强制 `forbid_write_tools` | 否 |
| 异步任务 | Platform `worker.schedule_eval` + Copilot `evaluation_worker` | 延长 LIVE 租约，限制并发 | 扩展 |
| 对比 / 回归候选 | `EvalComparison` / `EvalRegressionCase` | 增加维度、时延、评估器版本不可比提示 | 扩展 |
| OTel Trace | V4 `platform_traces` | 评测流量 `request_type=EVAL`，有记录才跳转 | 否 |
| 治理样本 → 冻结数据集 | V5 发布 | LIVE/REPLAY 都吃冻结版本 | 否 |
| Redis | 评测队列 `copilot:evaluations:v1`、Platform 锁 | 不新增主题 | 否 |

前置未完成项对本版本的影响：默认 OTel 可能关闭；未配置 Copilot `EVALUATION_SERVICE_*` 时 LIVE 工具调用会按现有 40373 失败并如实记录，不伪造成功。

## 3. 模式定义（必须按此理解结果）

| 模式 | 实际做什么 | 不得描述成 |
|---|---|---|
| MOCK | Platform 本地固定样本，标记 `MOCK_NOT_PRODUCTION` | 真实模型能力报告 |
| REPLAY | 源服务回放冻结 fixture，或 Platform 对历史证据 **重跑评估器** | 重新执行了 Agent |
| LIVE | 真实调用 Copilot Chat/Harness 或 Knowledge 检索入口 | Platform 内部模拟 Agent/RAG |
| E2E | **覆盖范围**：鉴权、会话、Context、意图、Skill、Harness、工具、Trace、结果读取 | 与 LIVE 互斥的另一种开关 |

配置上：`execution_kind` 表示怎么跑，`coverage_scope=SOURCE|E2E` 表示测多深。选 `END_TO_END` 时自动把覆盖范围设为 E2E。持续评测计划仍只允许 REPLAY，避免定时任务打真实模型和写路径。

## 4. 实际完成功能

### 4.1 统一 Evaluation Engine

Platform `app/eval_engine/`：Loader（从 Case 证据装包）→ Evaluator（只判断）→ Aggregator（SKIPPED/ERROR 不计通过率分母，安全硬失败一票否决）→ 写入 `engine_report` 与 `platform_eval_evaluator_results`。

执行器在源服务；Platform 不调用模型生成业务回答。

### 4.2 Copilot LIVE / E2E

`LiveEvaluationRunner`：创建评测会话 → `PersistentChatService.prepare` → `start_persistent_run` → 等待完成并续租约 → 采集 Message / AgentRun / ToolRun / SkillRun / ModelCall。评测身份 `role=EVALUATION`，写权限被丢掉，Platform 管理员不能冒充租户业务权限。

### 4.3 LLM-as-a-Judge

Copilot `evaluation/judge.py`：待评分内容放在 `<untrusted_*>` 中；非法 JSON / 超时不得伪造分数。Platform `LlmJudgeEvaluator` 把裁判失败标 ERROR，未运行标 SKIPPED。

### 4.4 Knowledge

内部 `experiments/{id}/run` 可覆盖 `evaluate_generation`、`coverage_scope`。检索指标仍由 Knowledge 计算；缺金标时 Platform 标 SKIPPED，不编造 Recall。

### 4.5 调度与隔离

- 单样本：`config.case_keys`
- 批量：冻结版本全部 READY
- 重评：`POST /jobs/{id}/rescore`，`execution_kind=REPLAY` + `replay_of_job_id`
- 取消：Platform 置 CANCELLED 并尝试取消源 Run
- LIVE 租约默认 420 秒；LIVE 并发默认 1
- 流量标记 `EVALUATION`；写工具默认禁止
- 结果分类：`TARGET_UNAVAILABLE` / `TARGET_ANSWER_WRONG` / `EVALUATOR_ERROR` / `SCHEDULER_ERROR` / `ENV_CONFIG_ERROR` / `SECURITY_HARD_FAIL`

## 5. 数据库与 Redis

迁移：`services/platform/alembic/versions/20261226_0006_platform_v6.py`

- `platform_eval_jobs`：`coverage_scope`、`result_class`、`engine_report`、`evaluator_versions`、`traffic_mark`、`replay_of_job_id`
- `platform_eval_case_results`：`failure_class`、`hard_failed`、`dimension_scores`
- 新表 `platform_eval_evaluator_results`

Copilot / Knowledge **无新表**。LIVE 证据写已有 Message、AgentRun、ToolRun。

Redis：沿用 `copilot:evaluations:v1` 与 Platform 锁。V6 **未新增 Redis Key**。

## 6. 测试状态

| 项 | 状态 |
|---|---|
| Platform 评估器 / 汇总 / 硬失败 / 对比不可比 | 已通过 `tests/test_v6_eval_engine.py`（含 V3 对比回归共 28） |
| Copilot LIVE schema、身份剥离写权限、证据打包、工具顺序、裁判隔离 | 已通过 `tests/test_v6_live_evaluation.py` + V24（14） |
| Copilot 评测中心渲染 | 已有 vitest：空状态不编造 100% |
| Alembic | 本机 `neorvion_platform` 已升到 `20261226_0006` |
| MOCK 任务浏览器 | 已通过：任务 #5 SUCCESS，流量标记 MOCK |
| Copilot LIVE 真实模型 | 已通过：任务 #6 / Copilot Run #3，样本 `gov-1-feedback:1` 真实回答后因未调用 `erp.inventory.list_low_stock` 记为 TARGET_ANSWER_WRONG |
| Knowledge 真实检索评测 | 复用源实验 Run；缺金标时 SKIPPED，不编造 Recall |
| 生产环境验收 | 未验证 |

## 7. 未完成 / 可接受局限

- 裁判模型评分是主观辅助，页面明确标注，不是客观事实。
- 未把 LIVE 评测自动变成发布门禁（留给后续版本）。
- 写操作完整 E2E 仍禁止打生产数据；没有靠事务回滚假装安全。
- Copilot 评测 Worker 是独立进程，API 进程 reload 不会带上它。
- Token / 成本在来源不明时标记未知或估算，不填 0 冒充实测。

## 8. 推荐提交说明（不要自动执行）

```text
feat(platform): 实现真实评测引擎（LIVE/E2E、多维评估器、LLM 裁判与可追溯报告）
```
