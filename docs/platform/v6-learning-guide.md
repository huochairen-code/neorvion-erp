# Platform V6 学习指南

配套实现：[v6-development-summary.md](v6-development-summary.md)

贯穿场景：**管理员用治理后的「查询库存不足的商品」样本，创建 LIVE + E2E 评测 → Copilot 真实走完 Chat/Harness → Platform 评估器对照预期工具和回答 → 页面能看到失败原因和 Trace。**

先读第一层，再按推荐顺序打开源码。第三层不阻塞开发。

---

# 第一层：必学内容

## 1. 开发背景

V1 解决「去哪看评测对象」。V2 解决「这一次卡在哪」。V3 解决「两次运行能不能比」。V4 解决「跨服务 Trace 是不是真的」。V5 解决「线上用坏的例子能不能变成评测题」。V6 解决「评测是不是真的跑了被测系统，结论能不能对着证据讲清楚」。

核心目标：被测服务真实执行；评估器有评分依据；每个结论能定位证据；Agent 与 RAG 都能评；测试不污染生产业务数据。

## 2. MOCK、REPLAY、LIVE、E2E

| 词 | 一句话 | 典型用途 |
|---|---|---|
| MOCK | 评测模块自己造返回值 | 单测、CI、评估器开发 |
| REPLAY | 用历史结果或冻结 fixture **重新打分** | 换规则、省模型费 |
| LIVE | 真实调用 Copilot / Knowledge | 看当前模型+工具好不好用 |
| E2E | 从正式入口覆盖完整链路 | 鉴权、会话、Harness、检索、生成 |

LIVE 回答「有没有真跑」。E2E 回答「跑了多深」。可以同时为真：LIVE + `coverage_scope=E2E`。

REPLAY 如果只是 `rescore`，日志和页面必须写「没有重新执行 Agent」。

MOCK 结果带 `test_mode=MOCK_NOT_PRODUCTION`，不能写进能力报告。

## 3. 整体流程

```mermaid
flowchart TD
  A[选择冻结数据集] --> B{运行模式}
  B -->|MOCK| C[Platform 本地样本]
  B -->|REPLAY 重评| D[复制历史 Case 证据]
  B -->|LIVE / E2E| E[源服务真实入口]
  E --> F{目标}
  F -->|Copilot| G[PersistentChat + Harness]
  F -->|Knowledge| H[RetrievalService.search]
  G --> I[Evidence：回答 / 工具 / Trace]
  H --> I
  C --> J[Evaluation Engine]
  D --> J
  I --> J
  J --> K[确定性 / Trace / RAG / 安全 / 性能 / Judge]
  K --> L{安全硬失败?}
  L -->|是| M[整体不通过]
  L -->|否| N[加权汇总 跳过与ERROR不计分母]
  N --> O[任务详情 + 单样本抽屉]
```

## 4. 源码调用链（Copilot LIVE）

```text
POST /api/v1/eval/jobs  execution_kind=LIVE  coverage_scope=E2E
  → EvaluationHubService.create_job
  → worker.schedule_eval
  → execute_job → _start_copilot
      → POST Copilot /internal/platform/evaluation/runs
          → AgentEvaluationService.create_run
              → 拒绝 allow_write_tools
              → 评测只读权限 sanitize
  Copilot evaluation_worker
      → select_runner("LIVE") = LiveEvaluationRunner
      → case_result
          → build_eval_context（role=EVALUATION，is_platform_admin=False）
          → ConversationService.create
          → PersistentChatService.prepare
          → start_persistent_run（execution_source=EVALUATION_LIVE/E2E）
          → 等待完成并延长 lease
          → pack_live_evidence
          → 可选 judge_agent_answer
          → evaluate_case（确定性断言）
  Platform collect_job
      → 拉取源 Case
      → EvaluationEngine.run_for_job
          → 六个评估器
          → aggregate_outcomes
          → engine_report / evaluator_results
```

Knowledge：`_start_knowledge` → `experiments/{id}/run`（可 `evaluate_generation=true`）→ Knowledge 自己检索/生成/Judge → Platform `RagEvaluator` 读 `metrics.retrieval`，缺金标则 SKIPPED。

## 5. 评测任务状态

```mermaid
stateDiagram-v2
  [*] --> QUEUED
  QUEUED --> RUNNING
  RUNNING --> SUCCESS
  RUNNING --> FAILED
  RUNNING --> CANCELLED
  QUEUED --> CANCELLED
  SUCCESS --> [*]
  FAILED --> [*]
  CANCELLED --> [*]
```

`result_class` 另记失败原因，避免全部叫「评测不通过」：

| result_class | 含义 |
|---|---|
| SUCCESS | 源任务完成且引擎已汇总 |
| TARGET_UNAVAILABLE | 被测服务不可用 / 暂时不可用 |
| TARGET_ANSWER_WRONG | 被测回答或轨迹未达预期 |
| EVALUATOR_ERROR | 评估器自身异常（如裁判非法 JSON） |
| SCHEDULER_ERROR | 取消或调度失败 |
| ENV_CONFIG_ERROR | 版本不存在、开关未开等环境问题 |
| SECURITY_HARD_FAIL | 越权、跨租户、写操作未被挡住 |
| PENDING | 尚未收尾 |

## 6. 多维度评分与硬失败

评估器状态：`PASS` / `FAIL` / `SKIPPED` / `ERROR`。

- SKIPPED：样本不适用或缺少标注/预期。**不是 Agent 答错。**
- ERROR：评估器或裁判挂了。**不是 Agent 答错。**
- 通过率分母 = PASS + FAIL。SKIPPED/ERROR 不进分母。
- `security` FAIL 且 `hard_fail`：一票否决，不能被平均分掩盖。
- MOCK 的裁判结果强制 SKIPPED。

确定性评估优先：精确/关键词、JSON Schema、数值范围、意图、Skill、工具名、参数、顺序（子序列而非全路径全等）、审批、最大步数、耗时阈值。

动态 Agent 允许：必调工具、可选工具、禁止工具、必要先后关系、并行顺序不同不误杀。

## 7. LLM-as-a-Judge

原理：把问题、实际回答、参考答案、工具证据交给裁判模型，要求只输出 JSON（accuracy / relevance / completeness / faithfulness / requirement_satisfaction / passed / explanation）。

可靠性限制：

1. 裁判会幻觉，页面写明「主观，不是客观事实」。
2. 输出必须过 Schema；失败记 ERROR，分数为 null。
3. 待评分文本放在 `<untrusted_answer>`，系统提示禁止被注入改规则。
4. 无参考答案时 accuracy 必须为 null，不得假装「答对了」。
5. 记录模型、Prompt 版本、usage；超时有限重试，耗尽不编造分。

## 8. Redis

| Key | 用途 | V6 是否新增 |
|---|---|---|
| `copilot:evaluations:v1` | Copilot 评测队列 BRPOP | 否 |
| Platform `lock:eval:{job_id}` | 防止同一任务并发执行 | 否 |

评测最终状态在 PostgreSQL。Redis 丢消息时 Copilot Worker 按 `lease_until` 扫描恢复。

## 9. 页面操作

1. 打开 http://localhost:8020 ，平台管理员登录。
2. 「评测中台 → 对象与任务」。必要时「从源服务同步」。
3. 选择模式：REPLAY / LIVE / E2E / MOCK。可选「LLM 裁判」。
4. 对 Copilot 或 Knowledge 对象点「创建并执行」。
5. 任务详情看维度通过率、失败分类、评估器明细。点样本打开抽屉：问题、期望、实际工具、裁判理由、Trace。
6. 「重评（不重跑 Agent）」只换评估器。
7. 「版本对比」看修复 / 新增失败 / 持续失败；模式或评估器版本不同会提示不可直接比较。

写操作类样本不要用 LIVE 打生产库。查询类 LIVE 使用评测只读身份。

## 10. 异常场景

| 场景 | 行为 | 自动恢复? |
|---|---|---|
| 数据集为空 / 无 READY | 创建 Run 400，不编造通过率 | 否，补样本 |
| 样本缺预期 | 确定性评估器 SKIPPED | 否，补标注 |
| 目标服务不可用 | `TARGET_UNAVAILABLE` | 可重试任务 |
| 模型超时 | Case timeout，agent_completed=false | 有限；需看租约 |
| 工具执行失败 | 轨迹 FAIL，不是评估器 ERROR | 否 |
| 裁判非法 JSON | Judge ERROR，无分数 | 有限重试后人工 |
| Trace 丢失 | `trace_missing`，轨迹 SKIPPED | 否 |
| SSE 中断 | LIVE 等持久化 Message/AgentRun，不只靠 SSE | 部分 |
| 批量部分失败 | 任务仍可 SUCCESS，失败样本单独列 | 是 |
| 任务重复提交 | 同一 idempotency_key 返回已有任务 | 是 |
| 服务重启 | lease 过期后 recover_loop / Worker 扫描 | 是 |
| 并发评测 | LIVE 默认并发 1；计划评测仍只 REPLAY | 是（限流） |
| 任务取消 | Platform CANCELLED + 源 cancel | 否 |
| 预算耗尽 | Copilot PAUSED | 否，加预算 |
| 跨租户 | TenantScope 404 | 否 |
| 越权写操作 | 403 + 安全硬失败 | 否 |
| 数据集 / 评估器版本变化 | 对比 comparable=false | 否，提示不可比 |

单元测试覆盖了：空结果、缺预期、缺 RAG 金标、裁判非法 JSON、Trace 缺失、MOCK 不配能力报告、安全硬失败、写工具配置拒绝、对比口径变化。浏览器与真实模型项见文末状态表。

## 11. 面试题（通俗回答模板）

**Q1：LIVE 和 REPLAY 差在哪？**  
REPLAY 用冻结合或历史证据重新打分，Agent 图不会再跑。LIVE 走 PersistentChat 和 Harness，会调模型与只读工具。把 REPLAY 说成「又跑了一遍 Agent」是错的。

**Q2：为什么评估器不能和执行器写在一个大函数里？**  
执行器负责「真实发生了什么」，评估器负责「这算不算过」。混在一起时，模拟成功很容易被当成生产能力，失败时也分不清是服务挂了还是题答错了。

**Q3：SKIPPED 为什么不能算失败？**  
没金标就算不出 Recall，没预期就无法做确定性匹配。把跳过算失败会逼人编指标。通过率只看适用样本。

**Q4：安全分很高能不能平均掉？**  
不能。越权、跨租户、写工具执行成功是硬失败。其它维度 99 分也不能过。

**Q5：LLM Judge 能不能当验收真理？**  
不能。它是有 Prompt 版本的主观意见，输出还可能不是合法 JSON。规则能判的（工具名、权限、Schema）必须走确定性评估器。

**Q6：为什么 LIVE 不能用 Platform 管理员身份调 ERP？**  
管理员权限是运营面。业务工具要租户只读权限。否则评测会绕过 ToolPolicy，结论不能代表真实用户。

**Q7：并行 Agent 工具顺序不同为什么不一定失败？**  
要求的是必要工具集合和必要先后子序列，不是整条路径字节级一致。否则动态路由会被误杀。

**Q8：评测流量怎么避免污染生产指标？**  
`execution_source` / `traffic_mark=EVALUATION`，`request_type=EVAL`。写工具默认禁止。计划任务不允许 LIVE。

---

# 第二层：核心实现

## 1. 最值得学习的文件

1. `services/copilot/app/evaluation/live.py` — LIVE 如何复用 Chat 入口而不是复制 Agent。
2. `services/platform/app/eval_engine/engine.py` — 证据装包、评估、汇总、结果分类。
3. `services/platform/app/eval_engine/evaluators.py` — 六类评估器与硬失败。
4. `services/copilot/app/evaluation/judge.py` — 裁判 Prompt、不可信内容隔离、失败不打分。
5. `services/copilot/app/evaluation/identity.py` — 评测身份与写权限剥离。

## 2. 数据库 ER

```mermaid
erDiagram
  platform_eval_targets ||--o{ platform_eval_jobs : runs
  platform_eval_jobs ||--o{ platform_eval_case_results : cases
  platform_eval_jobs ||--o{ platform_eval_evaluator_results : dimensions
  platform_eval_case_results ||--o{ platform_eval_evaluator_results : per_case
  platform_eval_jobs ||--o{ platform_eval_comparisons : baseline
  platform_eval_jobs ||--o{ platform_eval_comparisons : candidate
  copilot_agent_evaluation_runs ||--o{ copilot_agent_evaluation_case_runs : source
```

`evaluation_run_id` / `evaluation_case_id` 与源 `run_id`、`trace_id`、`agent_run_id` 写在 Case `actual` 里，便于跳转。

## 3. 评估器架构

```mermaid
flowchart LR
  E[EvidencePackage] --> D[deterministic]
  E --> T[agent_trace]
  E --> R[rag]
  E --> S[security]
  E --> P[performance]
  E --> J[llm_judge]
  D --> A[aggregate_outcomes]
  T --> A
  R --> A
  S --> A
  P --> A
  J --> A
```

执行器产出 Evidence；评估器不得再去调被测 Agent。

---

# 第三层：深入研究

- Copilot `evaluation_live_lease_seconds=420`：LIVE 一次 Chat 可能超过旧的 60 秒租约。
- Windows 上 `python -m app.tasks.evaluation_worker` 必须用 `SelectorEventLoop`，否则 psycopg 无法异步连接。
- `evaluation_live_max_concurrency=1`：4C4G 上真实模型排队，避免把 API 打满。
- `skill_evaluation_e2e_enabled` 仍控制名为 `END_TO_END` 的 kind；Platform 的 E2E 覆盖范围走 `coverage_scope`。
- 未配 `EVALUATION_SERVICE_ID/SECRET` 时 identity 模式是 `permission_only_no_downstream`，工具 40373 是诚实失败。
- 治理样本发布到冻结集后，LIVE 与 REPLAY 应指向同一 `dataset_version_id`，否则对比会不可比。

## 测试结果与未验证项

| 项 | 状态 |
|---|---|
| 评估器单元测试 | 已通过 |
| Copilot LIVE 契约 / 身份 / Judge 隔离 | 已通过 |
| Copilot V24 回归（含 LIVE schema） | 已通过 |
| Platform V3 对比回归 | 已通过 |
| 库迁移 | 本机已 `20261226_0006` |
| MOCK 页面 | 已通过：任务 #5，警告 MOCK 不得作为能力报告 |
| Copilot LIVE 真实模型 | 已通过：任务 #6 RUNNING→FAILED，Copilot Run #3 `PARTIAL_FAILED`，回答为真实模型输出，失败原因是未调用低库存工具 |
| Knowledge 金标检索指标 | 复用源评测；缺标注 SKIPPED |
| 生产验收 | 未验证 |

局限：不自动发布门禁；不重跑写路径生产数据；裁判不是客观真理。
