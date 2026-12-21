# V24 学习指南：Harness 可观测性、评测与治理闭环

配套总结：[harness-architecture-guide.md](harness-architecture-guide.md)

贯穿场景：**业务员问「查询 ERP 中金额最大的销售订单」。系统必须能回答、能被追踪、能把曾经选错 Skill 的事故变成回归用例，并且在 Platform 上看到统计，而不是再造一套评测平台。**

V9 见 [v9-evaluation-observability.md](v9-evaluation-observability.md)，V22 见 [v22-learning-guide.md](v22-learning-guide.md)，V23 见 [v23-learning-guide.md](v23-learning-guide.md)。V24 不替代它们。

代码以当前仓库为准。确定性回放与本地门禁已通过。LIVE / END_TO_END 评测仍关闭。真实模型、浏览器 E2E、生产验收仍为 BLOCKED。

---

# 第一层：必学内容

## 1. V24 业务背景

V22 把「怎么启动一次 Agent」收成契约。V23 给契约装上刹车。到了 V24，企业真正要的是：

1. 出了错，能从一次对话找到意图、Skill、模型、工具和终止原因。
2. 曾经修过的坑，不能在下一次改 Prompt 时再冒出来。
3. 运营同学在 Platform 上看趋势和风险，开发同学在 Copilot 里看明细，两边状态不能打架。

V24 重点是打通已有能力，不是新建评测中台、不是引入 OpenTelemetry、不是打开 LIVE 评测。

## 2. Agent 为什么需要可观测性

一次「查最大订单」看起来是一句话，后台可能经过：验身份、认任务、意图、选 Skill、拼上下文、调模型、调 ERP、预算检查、循环检测、取消。

没有关联，运营只能看到「失败了」。有关联，才能回答：

- 是选错了 Skill，还是模型乱调工具？
- 是权限拒绝，还是 ERP 超时？
- 是用户取消，还是预算耗尽？

这三类不能混成一个「错误率」。

## 3. Logs、Metrics、Trace 的区别

| | 回答什么 | 本项目落在哪里 |
|---|---|---|
| Logs | 这一刻发生了什么 | 结构化日志、SSE 事件、评测 Run Event |
| Metrics | 一段时间整体怎样 | Copilot `/internal/platform/metrics` → Platform 指标快照 |
| Trace | 这一次请求怎么走完 | `copilot_agent_runs` 等业务表重建，不是 OTel Collector |

Metrics 禁止用 `run_id`、`conversation_id` 当全局标签。那些是高基数，会把统计库打爆。

## 4. Trace、Span、Run、Event 的区别

- **Trace**：一次请求的关联视图。`trace_id` 通常等于 `request_id`。
- **Span**：其中一个步骤，例如 Agent 运行、模型调用、工具调用、Harness 终止。
- **Run**：一次助手消息的执行。Chat 里 `run_id` 等于助手 `message_id`。`agent_run_id` 才是 `copilot_agent_runs` 主键。
- **Event**：对外 SSE 的一帧，例如 `tool_end`。内部 canonical 名只用于契约，不改前端协议。

**不能强制 `run_id` 等于 `trace_id`。** 同一请求可以恢复多次（`attempt_id` / `execution_attempt`），一次 Trace 也可以有 Multi-Agent 子任务。

## 5. Replay 与 Resume 的区别

| | 做什么 | 本项目 |
|---|---|---|
| SSE Event Replay | 断线后把已经发生的事件再发给前端 | Redis Stream + Hub log |
| Checkpoint Resume | 从图的中间节点接着跑 | 普通 Chat **没有**。`can_resume_graph()` 为 False |
| Agent Evaluation Replay | 用冻结 Fixture 再跑评测断言 | V24 重点。`ReplayEvaluationRunner` 不调 LangGraph、不调写工具 |

固定模型响应的 Replay **不能**证明模型变聪明了。固定旧 Tool Call **不能**证明新版本工具选择正确。被测目标决定记录边界。

## 6. Agent Evaluation 与 RAG Evaluation 的区别

- Agent Evaluation：Skill / 工具 / 权限 / 终止原因 / 任务是否按预期走完。权威库是 Copilot。
- RAG Evaluation：检索召回、引用、生成是否有据。权威库是 Knowledge。
- Platform：跨租户调度、对比、门禁、报告。它调用源服务，不自己跑 Agent。

三套引擎指标不能直接平均。

## 7. 回归评测如何防止功能退化

把已经修过的事故变成 **READY** 的确定性用例，冻结版本后每次改代码都跑。

本版本真实历史问题：查询金额最大订单时，曾经误匹配「单笔订单详情」Skill。现在回归用例 `v24-rank-max-order` 要求走排名查询 `list_sales_orders`，禁止 `get_sales_order`。

未标注、`NEEDS_REVIEW`、`BLOCKED` 的题不能算通过。LIVE 评测仍关闭，不能靠打开开关假装验收。

## 8. Harness 与 Platform 的职责划分

- **Copilot**：实际执行、Run 状态、明细 Trace、Evidence、评测引擎。
- **Platform**：集中展示、汇总、评测任务调度、风险扫描。
- Copilot **不向** Platform 推送。Platform 用内部密钥拉取。Copilot 核心执行不因 Platform 不可用而卡住。
- 审计和运行记录仍写在 Copilot 库，稍后再同步，不能静默丢弃。

## 9. 通俗竖向闭环

```mermaid
flowchart TD
    A["业务员：查金额最大的销售订单"] --> B["Copilot 对话"]
    B --> C["验身份、认任务、理解意图"]
    C --> D["选择 Skill 或直接查列表"]
    D --> E["调用模型和 ERP 只读接口"]
    E --> F["记下这次运行：谁问的、调了什么、花了多久"]
    F --> G{"结果对不对？"}
    G -->|"查错成单笔订单"| H["从这次运行生成评测草稿"]
    H --> I["人工确认期望后冻结"]
    I --> J["确定性回放：必须走排名查询"]
    J --> K["和上次结果对比"]
    K --> L["门禁：PASS / FAIL / BLOCKED / NEEDS_REVIEW"]
    F --> M["Platform 定时来取统计"]
    M --> N["数据中台看趋势"]
    M --> O["安全中台看拒绝，不把权限拒绝当成事故"]
    L --> N
```

## 10. 真实历史问题验证案例

问题：用户说「查询 ERP 中金额最大的销售订单」，早期实现可能把它当成「查某一张订单详情」，走 `get_sales_order`。

当前代码侧已经用意图 RANK + 评测拒绝错误 Skill。V24 把它写成永久回归：

1. 目录 `evals/v24_regression.json` 中 `v24-rank-max-order`，状态 READY。
2. Replay Fixture 只调用 `list_sales_orders`，参数 `sort_by=total_amount`。
3. 若 Fixture 改成 `get_sales_order`，断言失败。
4. `python -m app.tasks.release_gate --catalog` 得到 PASS。
5. `--fail-demo` 人为把该题标失败，门禁返回 FAIL。这是演示门禁会拦，不是去破坏线上功能。

---

# 第二层：核心源码

## 1. Trace 创建及传递

生产 Chat：

1. HTTP `chat.py` 验 JWT，得到 `TenantContext`。
2. `AgentHarness.request_from_verified` 生成 `request_id`。
3. `chat_run._execute` 重建 Runtime，`bind_runtime` 套上 V23 控制面。
4. `PersistentChatService.events` 调用 `begin_agent_run`，写入 `copilot_agent_runs`。`request_id` 成为 `trace_id`。
5. Graph 事件经 `_record_event` 写入 TaskRun / ModelCall / ToolRun / Evidence。
6. `ChatLiveRun.publish` 调用 `correlate_event`，给 SSE 补 `trace_id`、`run_id`、`attempt_id`、`tenant_id`、`actor_id`，**不改事件名**。
7. `GET /api/v1/agent-runs/{id}/trace` 用 `reconstruct_spans` 拼 Span 树。按租户 + 用户隔离，不含 Prompt / JWT。

`to_execution_event` 可把同一套字段收成内部对象；对外仍走 SSE 原名。

## 2. 运行指标采集、保存、聚合

- 明细：`copilot_agent_runs.usage`（次数、`stop_reason`、`spans`）、`copilot_model_calls`（token 与估算费用）。
- 心跳合并 `merge_usage`，禁止覆盖 spans。
- 导出：`GET /api/v1/internal/platform/metrics`。
- 口径：分母是窗口内全部 AgentRun，含取消；成功率 ≠ 业务正确率。
- P50 至少 2 条耗时样本，P95 至少 20 条，P99 至少 100 条，否则为 null。
- 首包延迟字段固定 `UNKNOWN`，因为当前没有独立的 first-token 采集。
- 费用来自 `model_calls.estimated_cost`，标明估算，不是账单。未知不得写成 0。

## 3. Copilot 到 Platform 的真实传输

仍是 Platform 拉取，没有 Outbox，没有 Kafka。

```
Platform 调度器或管理员点同步
  → DataSyncService
  → Copilot /internal/platform/{metrics,agent-runs,tool-runs,...}
  → 幂等 upsert RuntimeEvent / MetricSnapshot
  → ObservabilityService.rebuild_tenant 重建 Trace
```

V24 增加：

- 调度器按小时 `enqueue_scheduled_sync`，幂等键 `scheduled:{source}:{小时}`。
- 安全事件按 `security_audit` / `security_tool` 游标翻页，不再只扫前 200 条。
- Copilot 不可用时，调度失败记日志，不回写 Copilot 状态。

## 4. 历史 Run 转为评测用例

1. 用户或 Platform 调 `POST /evaluations/datasets/{id}/cases/from-run`。
2. `AgentEvaluationService.add_case_from_agent_run` 只读本租户 Run；普通用户还要匹配 `user_id`。
3. `build_eval_case_from_run` 脱敏：去掉 Token、截断正文、工具参数不从生产完整拷贝。
4. 默认 `NEEDS_REVIEW`。没有人工期望时禁止 `mark_ready`。
5. Replay 读取 `scenario_config.replay_result`，仍不调用写工具。

历史回归目录是另一条路：`import-v24-regression` 导入已经人工审过的 READY 题。

## 5. Evaluation Runner

`evaluation_worker.execute_evaluation`：

- `INTENT_LIVE` → IntentLive
- `SELECTOR_LIVE` → SelectorLive
- 其他 → `ReplayEvaluationRunner`（含库里残留的 LIVE 行，不会真跑 Agent）

Replay：`case_result` 读 Fixture → `AgentHarness.wrap_replay_case`（`invoked_runtime=False`）→ `evaluate_case`。

`END_TO_END` 即使打开 Flag 也 503。API 不接受 `LIVE`。

## 6. 指标与断言

`evaluate_case` 用结构化期望：工具、参数、意图、Skill、拒绝、`stop_reason`、取消、最大调用次数、禁止重复副作用。

安全失败一票否决。LLM Judge 不能单独判定权限。Harness 受控终止（预算/循环/取消）在有明确期望时可以算 TASK_SUCCESS，因为被测的是「停得对」，不是「业务答完」。

`compare_runs` 输出：新增失败、已修复、仍失败、仍通过、不可判定。不同 `execution_kind` 不能严格相比。

## 7. Baseline 与 Candidate

Copilot：`POST /evaluations/comparisons`，同一冻结版本 + 同一环境指纹 + 同一执行模式才 `comparable=true`。

Platform：已有 `/eval/compare`、回归案例、门禁页。不要再做一套冲突状态。

本地门禁：`evaluate_release_gate` / `python -m app.tasks.release_gate`。

## 8. 数据库设计（本版本未新增表）

复用：

- `copilot_agent_runs` / `copilot_agent_task_runs` / `copilot_tool_runs` / `copilot_model_calls` / `copilot_evidences`
- `copilot_agent_evaluation_*`
- `platform_runtime_events` / `platform_metric_snapshots` / `platform_traces` / `platform_spans`
- `platform_sync_cursors`（安全流复用 `security_audit` / `security_tool`）

关联历史 Run：写在 Case 的 `scenario_config.source_agent_run_id`，不占用 `case_runs.agent_run_id`（那是评测执行 Trace 外键，Replay 不会创建 AgentRun）。

```mermaid
erDiagram
    COPILOT_AGENT_RUNS ||--o{ COPILOT_AGENT_TASK_RUNS : tasks
    COPILOT_AGENT_RUNS ||--o{ COPILOT_MODEL_CALLS : models
    COPILOT_MESSAGES ||--o{ COPILOT_TOOL_RUNS : tools
    COPILOT_AGENT_EVALUATION_DATASETS ||--o{ COPILOT_AGENT_EVALUATION_CASES : cases
    COPILOT_AGENT_EVALUATION_DATASETS ||--o{ COPILOT_AGENT_EVALUATION_DATASET_VERSIONS : versions
    COPILOT_AGENT_EVALUATION_DATASET_VERSIONS ||--o{ COPILOT_AGENT_EVALUATION_RUNS : runs
    COPILOT_AGENT_EVALUATION_RUNS ||--o{ COPILOT_AGENT_EVALUATION_CASE_RUNS : results
    PLATFORM_RUNTIME_EVENTS ||--o{ PLATFORM_TRACES : rebuild
    PLATFORM_TRACES ||--o{ PLATFORM_SPANS : spans
```

生命周期：观测明细按 `evaluation_trace_retention_days`（默认 90）清理 ModelCall 与评测事件。Platform 配置了 retention 天数，清理作业仍未做，不能写成已上线。

## 9. Redis

V24 未新增 Key。

| Key | 类型 | TTL | 用途 | Redis 挂了 |
|---|---|---|---|---|
| `copilot:evaluations:v1` | List | 无（任务在 PG） | 评测排队 | Worker 从 PG 扫描 QUEUED |
| `copilot:chat-events:{tenant}:{message}` | Stream | 租约相关 | SSE 补发 | 重连可能出现 gap |
| `copilot:chat-lease:{tenant}:{message}` | String | lease 秒 | 执行租约 | PG worker_instance 仍是权威 |
| `platform:lock:sync:{id}` 等 | String | 锁 TTL | 互斥 | `acquire_lock` 失败开放，靠 PG CAS |
| `platform:jobs:v1` | 已定义 | — | **没有生产者/消费者** | 不用 |

权威数据在 PostgreSQL。Redis 只加速队列和锁。

## 10. 权限检查及脱敏位置

- 用户 Trace：`tenant_id + user_id`。
- 评测：`copilot:evaluation:read|manage`。
- 导出：`X-Internal-Key` + `X-Tenant-ID`。仍不是 IAM Service Token。`EVALUATION_SERVICE_*` 配置存在但运行时未读取。
- `correlate_event` / `redact_event_data` 去掉 token、secret、记忆正文。
- `build_eval_case_from_run` 再次脱敏。
- Platform Trace IO 需 `trace:io:read`。
- Replay **不能**绕过线上 ToolPolicy：Replay 根本不调生产写工具。

## 11. 最值得学习的文件

1. `services/copilot/app/harness/observability.py` — 关联字段与 Span 重建。
2. `services/copilot/app/evaluation/replay_snapshot.py` — 历史 Run 转草稿。
3. `services/copilot/app/evaluation/release_gate.py` — 本地门禁。
4. `services/copilot/app/api/v1/platform_export.py` — 导出契约。
5. `services/copilot/app/services/evaluations.py` — 评测服务与 Runner。

## 12. 推荐阅读顺序

`contracts.py` → `events.py` → `observability.py` → `chat_run.py` `publish` → `persistent_chat.py` `events` → `agent_runs.py` → `platform_export.py` → `evaluations.py` → `metrics.py` → `replay_snapshot.py` → `release_gate.py` → Platform `data_sync.py` / `worker.py` / `security.py`。

### 核心方法（谁调用、入参、做什么、返回、下一步）

**`correlate_event`**
- 调用者：`ChatLiveRun.publish`、`AgentHarness.enrich_sse`。
- 入参：SSE 名、payload、会话/消息/请求/尝试等 ID。
- 做什么：脱敏并 `setdefault` 关联字段，不覆盖已有 `trace_id`。
- 返回：可写入 Redis Stream 的 dict。
- 下一步：前端按原事件名渲染。

**`reconstruct_spans`**
- 调用者：`GET /agent-runs/{id}/trace`。
- 入参：AgentRun 及任务、模型、工具行。
- 做什么：从业务表重建 Span，并附上 `usage.spans` 与 Harness 终止 Span。
- 返回：Span 列表。
- 下一步：前端 Trace 面板展示。

**`build_eval_case_from_run`**
- 调用者：`add_case_from_agent_run`。
- 入参：Run、用户问题、回答、工具、证据。
- 做什么：生成 NEEDS_REVIEW 草稿。
- 返回：可 `EvaluationCaseCreate` 的 dict。
- 下一步：`add_case` 入库。

**`evaluate_case`**
- 调用者：Replay Runner。
- 入参：冻结 Case + 实际结果。
- 做什么：断言；安全失败否决。
- 返回：outcome、metrics、assertions。
- 下一步：写入 `case_runs`，再 `aggregate_metrics`。

**`evaluate_release_gate`**
- 调用者：评测 API、本地 CLI。
- 入参：baseline/candidate 行、执行模式。
- 做什么：LIVE/E2E → BLOCKED；不可比 → NEEDS_REVIEW；核心回归失败 → FAIL。
- 返回：门禁 dict。
- 下一步：人工看 FAIL，不自动发生产。

---

# 第三层：深入研究

1. **跨服务 Trace**：Copilot `trace_id=request_id`，Knowledge 检索日志也用 `request_id`。Platform 按这个键重建。没有 W3C TraceContext 传播，不要说已经有分布式追踪。
2. **高基数指标**：禁止把 run/conversation/request 当 Metrics 标签。明细走 Trace 表并设置保留期。
3. **去重**：Platform 事件 unique `(source_service, source_record_id, event_type)`。评测 Run 有幂等键。安全事件有 fingerprint。重复同步是更新不是双计。
4. **Platform 不可用**：Copilot 照跑。审计在 Copilot 库。恢复靠游标重拉。调度失败不能改写源 Run 状态。
5. **评测可重复性**：REPLAY 可重复。真实模型不可重复，必须单独统计。Fixture Replay 不能当模型能力证明。
6. **LLM-as-a-Judge**：已有字段可存 Judge 结果。Judge 输入可能含不可信文本。权限和写操作必须用确定性断言。
7. **评测数据泄露**：from-run 默认草稿、脱敏、租户隔离。删除记忆后，已冻结快照仍按评测保留规则，不自动级联清空。
8. **评测集版本**：Freeze 生成不可变 snapshot + hash。草稿改不动已冻版本。
9. **基线漂移**：环境指纹或执行模式变了就标不可比，不能拿旧 LIVE 数字当新 REPLAY 基线。
10. **大规模保留**：先聚合再删明细。当前 Copilot 只清 ModelCall 和评测事件；Platform retention 配置未执行清理。

## 面试题

**1. 如何为 Agent 建立可观测性体系？**  
需要它，是因为「查最大订单失败了」不够运维定位。本项目用业务表重建 Trace，SSE 补关联 ID，Platform 拉指标。解决了一次请求能串起模型/工具/终止原因。局限：不是 OTel，跨服务只靠 request_id。

**2. Trace、Span、Run 有什么区别？**  
Trace 是一次请求的故事线。Span 是其中一步。Run 是一次助手消息执行。本项目 `trace_id`≠`run_id`。解决了恢复尝试和父子 Agent 不会被当成同一条记录。局限：Span 是事后拼的。

**3. 如何定位 Agent 回答错误的根因？**  
先看意图和 Skill，再看工具名和参数，再看 Evidence，最后看 `stop_reason`。最大订单答成详情，通常是选错 Skill 而不是 ERP 没数据。本项目 Trace API 按这个拆。局限：没有 first-token 时间。

**4. Agent Replay 如何实现？**  
评测 Replay 读冻结 Fixture，套 Harness 契约但不进 Graph。SSE Replay 只补事件。Checkpoint Resume 普通 Chat 没有。本项目严禁 Replay 打生产写接口。局限：不能证明新模型更好。

**5. Agent Evaluation 与 RAG Evaluation 有什么区别？**  
一个评「Agent 有没有按企业规则做事」，一个评「检索和引用对不对」。引擎、表、队列都分开。Platform 只调度。不能把 RAG 召回率当成 Agent 正确率。

**6. 如何验证一次 Agent 优化是否有效？**  
同一冻结版本上跑 Baseline 和 Candidate，看新增通过、新增失败、成本耗时。本项目不同执行模式不可比。平均分不能掩盖安全失败。

**7. 如何防止 Agent 修改后出现能力回归？**  
把已修复事故做成 READY 回归集，本地门禁必须 FAIL 才能说明门禁活着。本项目 `v24-rank-max-order` 就是这样。LIVE 仍关，不能拿生产流量当回归。

**8. Harness 与三大中台如何协作？**  
Harness 保证跑得受控。数据中台看量和费用。评测中台调度源引擎。安全中台看拒绝和异常，不把 403 当成事故。Platform 不可用时 Copilot 仍执行策略。

---

# 测试口径

| 项 | 口径 |
|---|---|
| `tests/test_v24_observability.py` `tests/test_v24_evaluation.py` | 单元 / Mock 通过 |
| `python -m app.tasks.release_gate --catalog` | PASS，6/6 TASK_SUCCESS |
| `--fail-demo` | FAIL，核心题回归被发现 |
| LIVE schema | 仍拒绝 |
| 真实模型 / 浏览器 E2E / 生产同步 | **BLOCKED** |

不得把上述结果写成「生产已验收」或「模型正确率提升」。
