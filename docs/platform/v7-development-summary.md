# Platform V7 开发说明

配套学习：[v7-learning-guide.md](v7-learning-guide.md)  
总览：[platform-architecture-guide.md](platform-architecture-guide.md)

代码以当前仓库为准。V7 在评测中台增加 **AI 实验管理**：用同一冻结数据集比较模型、Prompt 或 RAG 策略。不重写 Agent Runtime、RAG 检索引擎或评测引擎，不引入新的独立微服务。

## 1. V7 解决的问题

V6 已经能 LIVE 跑 Copilot / Knowledge，也能对比两次 EvalJob。但两次任务的模型、Prompt、检索参数仍主要来自源服务全局配置。管理员无法在一次实验里明确声明 Baseline 与 Variant，也无法证明「页面上写的模型就是这次真正调用的模型」。

V7 补的是 **实验编排 + 运行级配置覆盖 + 配置冻结与核对**，不是再做一套评分器。

## 2. 能力复用矩阵（审查结论）

| 已有能力 | 实际位置 | V7 复用方式 | 是否新建 |
|---|---|---|---|
| EvalTarget / EvalJob / CaseResult / EvaluatorResult | Platform V1～V6 | 每个 Variant 生成独立 EvalJob | 否 |
| Evaluation Engine | `app/eval_engine/` | 实验只调度，评估仍走引擎 | 否 |
| EvalComparison 修复/回归/不可比 | `eval_governance.compare` | 实验对比页直接调用 | 否 |
| 异步 Worker / 锁 / 租约恢复 | `tasks/worker.py`、`lock:eval:{job_id}` | 实验不新增队列主题 | 否 |
| Copilot LIVE Runner | `evaluation/live.py` + PersistentChat | 按 Run 创建独立 Workflow/Adapter | 扩展 |
| Copilot ModelCall | `copilot_model_calls` | 作为实际模型证据 | 否 |
| Knowledge EvaluationExperiment / Run | Knowledge V4 评测 | `experiments/{id}/run` 增加 RAG/Prompt/模型 overrides | 扩展 |
| Knowledge 检索参数 | `RetrievalService.search` | strategy / top_k / rerank / candidate_k 等 | 否 |
| Prompt 版本管理 | 源服务只有常量版本号 | Platform 新增实验用 Prompt 版本表 | **新建** |
| 实验编排实体 | 无 | `platform_experiments` / variants / runs | **新建** |
| Chunk Size / Embedding / 独立索引 | 需重建索引 | 明确标记暂不支持 | 否 |
| Query Rewrite | Knowledge 未实现 | 明确标记暂不支持 | 否 |

前置未完成项对本版本的影响：未配置真实 Chat 端点时 LIVE 模型实验为 BLOCKED，不得伪造对比结论。Knowledge 缺金标时 Recall 仍为 SKIPPED。

## 3. 实验与评测的关系

```text
Experiment → Variants → ExperimentRun → EvalJob → EvalCaseResult
```

- 实验管理负责：方案、冻结、预算、进度、对比叙事。
- 评测引擎负责：真实执行与打分。
- 历史证据 REPLAY 不能用来证明新模型或新 Prompt 的实际运行效果。
- 启动后冻结配置；已运行方案不能再改。可按历史配置 clone 成新的 DRAFT。

## 4. 配置如何真正生效

不允许改全局环境变量，也不替换 `get_chat_adapter()` / `get_chat_client()` 的缓存单例。

**Copilot**

1. 实验 overrides 写入 EvalJob `config_snapshot.requested.experiment_overrides`。
2. `_start_copilot` 把 `model_name` / `temperature` / `prompt_content` 放进源 Run `config`。
3. `AgentEvaluationService.create_run` 把模型写入 `AgentEvaluationRun.model_name`，而不是永远用 `settings.chat_model`。
4. `LiveEvaluationRunner` 用 `build_experiment_workflow()` 创建**本次** Adapter + 主回答 Prompt。
5. `ModelCall.model_name` 与证据包 `actual_model` 记录实际调用，并与预期核对。

**Knowledge**

1. `experiments/{id}/run` 接收 strategy / top_k / rerank / context_budget_chars / generation_prompt / chat_model。
2. `freeze_run_config` 对 `experiment_override_keys` 中的身份字段保留实验值，同时记录 `runtime_identity`。
3. 检索走已有 `RetrievalService.search`；生成走 `build_rag_messages(system_prompt=...)` + `build_chat_client(model=...)`。
4. Chunk Size、Overlap、Embedding Model、Query Rewrite、独立索引版本：**暂不支持**，拒绝伪装切换。

## 5. 数据库与 Redis

迁移：`services/platform/alembic/versions/20261227_0007_platform_v7.py`

- `platform_prompt_versions`
- `platform_experiments`
- `platform_experiment_variants`
- `platform_experiment_runs`（关联 `platform_eval_jobs`）

Copilot / Knowledge **无新表**。Redis：**未新增 Key**。最终状态仍以 PostgreSQL 为准。Worker 重启后按 EvalJob 租约恢复，实验 Run 用 `exp:{id}:var:{id}:r:{n}` 幂等，避免重复调度同一方案。

## 6. 安全

- 创建 / 启动 / 取消需要平台管理员（`eval:run` / `eval:experiment`）。
- LIVE 仍禁止写工具；评测身份保持 V6 剥离。
- 实验之间用独立 EvalJob / 源 Run / 会话，不改共享全局模型实例。
- 不存储、不展示 API Key。
- 审计：`EXPERIMENT_CREATED` / `UPDATED` / `STARTED` / `CANCELLED`、`PROMPT_VERSION_CREATED`。
- 实验结果不得自动变更生产模型或 Prompt。

## 7. 测试状态

| 项 | 状态 |
|---|---|
| 单变量 / 组合变量 / REPLAY 禁证 / 预算 / Prompt 哈希 / 不支持的 RAG 变量 | 已通过 `tests/test_v7_experiments.py`（9） |
| Copilot 实验配置进入 LIVE schema、独立 Adapter、ModelCall 证据 | 已通过 `test_v6_live_evaluation.py`（8，含增补） |
| Knowledge Prompt 覆盖不泄漏金标、freeze 保留 chat_model | 已通过 `test_generation_eval.py`（17，含增补） |
| Platform V6 回归 | 已通过 `test_v6_eval_engine.py` 与 V7 合计 24 |
| Alembic | 需执行 `20261227_0007` |
| 浏览器创建/对比页 | 代码已接入评测中台菜单，需启动后手测 |
| 两个真实模型 LIVE 对比 | 缺真实模型时 **BLOCKED** |
| 两个真实 Prompt LIVE 对比 | 缺真实模型时 **BLOCKED** |
| 两个 RAG 策略真实检索对比 | 可走 Knowledge 现有评测；缺金标指标 SKIPPED |
| 生产验收 | 未验证 |

## 8. 未完成 / 可接受局限

- Intent / Judge Prompt 本版本不闭环，仅允许 AGENT_ANSWER 与 RAG_GENERATION。
- 不能通过请求参数切换 Embedding 或 Chunk 切分。
- 大模型实验不能保证完全确定性复现。
- 效果更好也不能自动发布。
- LIVE 实验默认并发 1，适配 4 核 4G。

## 9. 推荐提交说明（不要自动执行）

```text
feat(platform): 实现 AI 实验管理及模型、Prompt、RAG 策略对比
```
