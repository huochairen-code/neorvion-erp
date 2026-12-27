# Platform V7 学习指南

配套实现：[v7-development-summary.md](v7-development-summary.md)

贯穿场景：**管理员用同一冻结数据集，比较两个模型（或两个 Prompt、两种 RAG 策略）。页面能看到进度、通过率差、修复/新增回归，以及「预期配置 vs 实际调用的模型」是否一致。**

先读第一层，再按推荐顺序打开源码。第三层不阻塞开发。

---

# 第一层：必学内容

## 1. 开发背景

V1 解决「去哪看评测对象」。V2 解决「这一次卡在哪」。V3 解决「两次运行能不能比」。V4 解决「调用链是不是真的」。V5 解决「线上用坏的例子能不能变成评测题」。V6 解决「评测是不是真的跑了被测系统」。V7 解决「一次实验里多个方案是否公平、配置是否真的换了」。

实验管理不是第二套评测引擎。它只编排 Baseline 与 Variant，真正执行仍是 EvalJob + 源服务 LIVE/E2E。

## 2. 整体流程

```mermaid
flowchart TD
  A[选择 Copilot 或 Knowledge] --> B[绑定冻结数据集]
  B --> C[设置 Baseline]
  C --> D[添加 Variant]
  D --> E{单变量还是组合变量?}
  E -->|组合| F[提示无法单因子归因]
  E -->|单变量| G[确认预算]
  F --> G
  G --> H[冻结配置并启动]
  H --> I[每个方案独立 EvalJob]
  I --> J{源服务}
  J -->|Copilot| K[运行级 Adapter + 主回答 Prompt]
  J -->|Knowledge| L[检索参数 / 生成 Prompt overrides]
  K --> M[ModelCall / Trace 证据]
  L --> M
  M --> N[Evaluation Engine 打分]
  N --> O[方案对比与样本差异]
  O --> P[不自动发布到生产]
```

## 3. 源码调用链

```text
POST /api/v1/eval/experiments/{id}/start
  → ExperimentService.start
      → 冻结 shared config + variant snapshot
      → 每个 Variant × 重复次数：
          EvaluationHubService.create_job(experiment_overrides=...)
          ExperimentRun(eval_job_id=...)
  → worker.schedule_eval
  → execute_job
      Copilot: _start_copilot
          POST /internal/platform/evaluation/runs
              config.model_name / prompt_content / temperature
          LiveEvaluationRunner._workflow_for
              build_experiment_workflow()  ← 新 Adapter，不改全局缓存
              PersistentChat + Harness
              pack_live_evidence.actual_model ← ModelCall
      Knowledge: _start_knowledge
          POST experiments/{id}/run  带 strategy/top_k/rerank/generation_prompt/chat_model
          RetrievalService.search / build_rag_messages / build_chat_client
  → collect_job → Evaluation Engine
  → ExperimentService.sync_job 核对预期 vs 实际
GET /api/v1/eval/experiments/{id}/compare
  → EvalGovernanceService.compare（复用 V3/V6 对比）
```

## 4. 实验状态

```mermaid
stateDiagram-v2
  [*] --> DRAFT
  DRAFT --> RUNNING: start 冻结
  DRAFT --> CANCELLED
  RUNNING --> SUCCESS
  RUNNING --> PARTIAL
  RUNNING --> FAILED
  RUNNING --> CANCELLED
  SUCCESS --> [*]
  PARTIAL --> [*]
  FAILED --> [*]
  CANCELLED --> [*]
```

DRAFT 可编辑。启动后冻结。单个方案失败记 PARTIAL，不丢其他方案结果。重复点击 start 用同一幂等键，不会重复调度同一方案。

## 5. 三种实验怎么做

### 5.1 模型对比

1. 打开 http://localhost:8020 → 评测中台 → 实验管理 → 创建实验。
2. 选择 Copilot 冻结数据集。执行模式选 LIVE 或 E2E。
3. Baseline 填当前模型；Variant 填另一个源服务兼容端点可接受的模型名、Temperature、Max Tokens。
4. 确认预算后启动。任务详情与 ModelCall 必须出现 Variant 的模型名。
5. 若实际模型与预期不符，页面标记可比性受限。

### 5.2 Prompt 对比

1. 先保存两个 AGENT_ANSWER（Copilot）或 RAG_GENERATION（Knowledge）Prompt 版本。
2. Baseline / Variant 绑定不同版本。不得选择 INTENT / JUDGE（本版本不闭环）。
3. LIVE 启动。Copilot 主回答使用 `CopilotWorkflow(system_prompt=...)`；Knowledge 生成使用 `build_rag_messages(system_prompt=...)`。
4. 记录 prompt_hash。Prompt 实验不能绕过 ToolPolicy、Harness、IAM、租户隔离。

### 5.3 RAG 策略对比

1. 选择 Knowledge 评测对象（已有源实验）。
2. Baseline：例如 HYBRID + rerank 关；Variant：KEYWORD 或打开 rerank、改 Top-K。
3. 这些参数会进入 Knowledge Run `config_snapshot` 并传给 `RetrievalService.search`。
4. Recall@K / MRR / nDCG 缺金标时为 SKIPPED，不编造。
5. Chunk Size、Embedding Model、Query Rewrite：创建时直接拒绝，不假装切换。

## 6. Redis

| Key | 用途 | V7 是否新增 |
|---|---|---|
| `copilot:evaluations:v1` | Copilot 评测队列 | 否 |
| Platform `lock:eval:{job_id}` | 防止同一 EvalJob 并发执行 | 否 |

实验报告不另做 Redis 缓存。

## 7. 异常场景

| 场景 | 行为 | 自动恢复? |
|---|---|---|
| 数据集缺失 / 无 READY | 源服务 400，实验方案 FAILED，其他方案继续 | 否 |
| 源服务不可用 | EvalJob `TARGET_UNAVAILABLE`，实验 PARTIAL 或 FAILED | 可重试任务 |
| 模型调用失败 | 该方案失败，不丢其他方案 | 有限 |
| 部分样本失败 | 方案仍可 SUCCESS，失败样本单独列 | 是 |
| 重复启动 | 同一 idempotency_key 返回已有 Job/Run | 是 |
| 实验取消 | 取消未完成 EvalJob | 否 |
| Worker 重启 | EvalJob 租约恢复；实验 Run 幂等键防重 | 是 |
| 并发实验配置隔离 | 每方案独立 Adapter/Run，不改全局 settings | 是 |
| 跨租户 | TenantScope 404 | 否 |
| 预算超限 | 启动前 400 | 否 |
| 安全硬失败 | 对比中单独标记，不被平均分抵消 | 否 |
| 实际配置不匹配 | `config_match=false` + 可比性提示 | 否 |
| REPLAY 做模型/Prompt 实验 | 拒绝 | 否 |
| 组合变量 | 可跑，但提示不能单因子归因 | 否 |

缺少真实模型时标记 **BLOCKED**，不得填写假的「模型 A 优于模型 B」。

## 8. 面试题（通俗回答模板）

**Q1：实验管理与评测引擎有什么区别？**  
评测引擎回答「这次跑得对不对」。实验管理回答「在同一套题目和规则下，A 方案和 B 方案差在哪」。引擎仍然打分，实验只负责编排和冻结。

**Q2：为什么需要 Baseline 和 Variant？**  
没有基准，涨了 3 分不知道是模型变好还是题目变了。Baseline 是对照，Variant 只改声明过的变量。

**Q3：如何保证不同方案公平比较？**  
同一数据集版本、同一评分规则、同一执行模式和覆盖范围。样本用稳定 Case Key 对齐。模式或评估器版本不同就标不可比。

**Q4：Prompt 和模型配置如何传递到源服务？**  
写进该次 EvalJob 的 overrides，再放进 Copilot/Knowledge 的 Run config。Copilot 用这次新建的 Adapter，而不是改 `.env` 或替换全局单例。Knowledge 检索参数进 `search()`，生成 Prompt 进 `build_rag_messages`。

**Q5：如何避免并发实验互相影响？**  
每个方案独立会话、独立 Run、独立 Adapter。禁止改全局模型实例。LIVE 默认并发 1。流量标记仍是 EVALUATION。

**Q6：如何保证实验的可追溯性和复现性？**  
启动时冻结快照和配置哈希；记录计划配置与 ModelCall/config_snapshot 中的实际配置。可按历史配置 clone。大模型仍有随机性，不能承诺完全确定复现。

**Q7：为什么实验效果更好也不能直接发布到生产环境？**  
评测集不是全量生产流量，裁判是主观辅助，安全硬失败不能被平均分抵消，Prompt 还受权限和审批约束。发布必须另走人工门禁。

**Q8：REPLAY 能不能用来对比两个新模型？**  
不能。REPLAY 只是对历史证据重新打分，模型根本没被调用。新模型 / 新 Prompt 必须 LIVE。

---

# 第二层：核心实现

## 1. 最值得学习的文件

1. `services/platform/app/services/experiments.py` — 创建、冻结、启动、取消、对比。
2. `services/platform/app/services/experiment_config.py` — 单变量/组合变量、预算、不支持的 RAG 变量。
3. `services/copilot/app/evaluation/live.py` — 运行级 Workflow，不碰全局 `get_workflow()`。
4. `services/copilot/app/ai/factory.py` — `build_chat_adapter()` 每次新建客户端。
5. `services/knowledge/app/services/evaluation_run.py` — RAG 参数与生成 Prompt 真正进检索/生成。

## 2. 数据库 ER

```mermaid
erDiagram
  platform_eval_targets ||--o{ platform_experiments : target
  platform_experiments ||--o{ platform_experiment_variants : variants
  platform_experiments ||--o{ platform_experiment_runs : runs
  platform_experiment_variants ||--o{ platform_experiment_runs : execute
  platform_prompt_versions ||--o{ platform_experiment_variants : optional
  platform_eval_jobs ||--o{ platform_experiment_runs : one_run
  platform_eval_jobs ||--o{ platform_eval_case_results : cases
```

一个 Experiment 多个 Variant；一个 Variant 可多次 Repeat；每次 Repeat 对应一个 EvalJob。

## 3. 页面操作

1. 评测中台 → 实验管理。
2. 创建：选系统 → 选冻结数据集 → Baseline → Variant → 检查变量 → 保存草稿。
3. 确认预算后启动。配置冻结，进度条按方案更新。
4. 对比页看通过率、耗时、Token/成本、修复与新增回归、安全硬失败、预期/实际配置。
5. 点 Case Key 看各方案回答、工具/检索差异，并跳转评测任务 / Trace。
6. 「按配置创建新实验」生成新的 DRAFT，不改历史实验。

---

# 第三层：深入研究

- LIVE 实验并发默认 1，与 Copilot `evaluation_live_max_concurrency` 一起保护 4C4G。
- 组合变量仍允许跑，避免「系统拒绝科学上合法的析因实验」；但文案必须写清不能单因子归因。
- Knowledge `freeze_run_config` 以前会把 `chat_model` 盖成当前环境值，V7 对 `experiment_override_keys` 放行，否则模型实验只写库不调用。
- Specialist / Supervisor Prompt 仍用内置模板。本版本只闭环 Agent 主回答与 RAG 生成。
- `platform_prompt_versions` 只服务实验，不替代 Copilot 线上 `_SYSTEM_PROMPT`。保存版本 ≠ 发布。

## 测试结果与未验证项

| 项 | 状态 |
|---|---|
| Platform 实验配置单元测试 | `test_v7_experiments.py` |
| Copilot 运行级模型配置与证据 | 已补测试 |
| Knowledge Prompt/模型 freeze | 已补测试 |
| 库迁移 | 需升到 `20261227_0007` |
| 浏览器端到端 | 需本地启动后按「三种实验」操作 |
| 真实双模型 / 双 Prompt LIVE | 无模型时 BLOCKED |
| 生产验收 | 未验证 |

局限：不自动发布；不重建索引；不保证大模型确定性复现。
