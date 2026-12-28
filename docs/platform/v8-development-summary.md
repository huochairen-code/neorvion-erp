# Platform V8 开发说明

配套学习：[v8-learning-guide.md](v8-learning-guide.md)  
总览：[platform-architecture-guide.md](platform-architecture-guide.md)

代码以当前仓库为准。V8 把 V1～V7 已有的失败候选、样本治理、真实评测、实验管理和质量门禁，串成 **失败发现 → 治理样本 → 冻结回归 → 真实候选评测 → CI/CD 门禁** 的持续优化闭环。不新增微服务，不引入 Kafka / Celery / Airflow，不另起一套回归案例、评测任务或门禁结果表。

## 1. V8 解决的问题

V3 能发现候选、跑计划和做发布评估。V5 能把反馈洗成评测题。V6 能 LIVE 跑 Agent。V7 能对比实验配置。但仍缺：

1. 失败来源没有统一分类，基础设施故障和评估器错误可能被当成能力回归。
2. 评测失败可能再次触发评测，形成死循环。
3. 修复生命周期和治理样本、回归集、候选版本没有绑在一起。
4. 历史证据重评可能被误当成新代码已通过。
5. CI/CD 只有查询入口，没有服务身份、幂等触发、超时退出码和生产工作流接入标记。

V8 补的是 **关联、状态、真实验证和发布约束**，不是第二套评测引擎。

## 2. 能力复用矩阵（审查结论）

| 已有能力 | 实际位置 | V8 复用方式 | 是否新建表 |
|---|---|---|---|
| 回归候选 | `EvalRegressionCase` + `CandidateDiscoveryService` | 扩展失败分类、出现次数、证据引用、修复状态 | 否，扩列 |
| 样本治理 | `GovernanceSample` + V5 生命周期 | 失败案例转样本；严重程度、关键样本、数据集种类 | 否，扩列 |
| EvalPlan / Job / Worker | `eval_plans` / `schedule` / worker | Commit/Prompt/模型/RAG 显式触发；受信任 LIVE | 否 |
| EvalComparison | `eval_governance.compare` | 持续通过/修复/新增回归/未执行/不可比较 | 否 |
| Quality Gate / ReleaseAssessment | `quality_gate` / `release` | 规则扩列；制品 SHA/Digest 绑定；豁免审计 | 否，扩列 |
| 实验 | V7 `platform_experiments` | 从回归分析关联实验，实验通过 ≠ 发布通过 | 否 |
| CI | `ci.yml` / `deploy-production.yml` | 增加 Platform 确定性测试 + 可选门禁脚本 | 否 |
| Redis | eval 锁 / scheduler 锁 / 租约 | 不新增主题 | 否 |

**为什么没有新的回归案例表、评测任务表、门禁表：** 这些职责已由 `platform_eval_regression_cases`、`platform_eval_jobs`、`platform_quality_gate_results`、`platform_release_assessments` 承担。V8 缺的是制品标识、修复状态和 CI 幂等键，扩列即可。

## 3. 修改前后流程

修改前：失败扫描生成 DRAFT → 人工确认 → 计划 REPLAY → 门禁记录。CI 只能查询，生产部署不看 AI 质量。

修改后：失败按五类归档并去重 → 仅能力/安全问题可转入治理样本 → 审核后冻结新数据集版本 → 候选版本 LIVE/E2E 或确定性回归 → 与基线按相同数据集/评估器/执行模式对比 → 门禁 PASSED 才允许 CI 进入生产部署（未激活环境标记 BLOCKED，不伪造成功）。

## 4. 实际完成功能

### 4.1 失败样本自动发现

统一接入负面反馈、运行失败、评测失败、安全事件、失败 Trace。记录租户、来源、trace/run、分类、问答、脱敏证据、模型/Prompt 版本、首次/最近发现时间和重复次数。

五类：`AI_CAPABILITY` / `INFRA` / `EVALUATOR` / `SECURITY` / `USER_FEEDBACK`。评测计划产生的失败标记 `*_EVAL`，不再触发 CANDIDATE 计划。

### 4.2 回归样本治理

复用 V5 清洗、脱敏、标注、审核、冻结。失败案例可转入样本池。动态库存/金额不得当永久标准答案。数据集种类：REGULAR / CRITICAL / SECURITY / HOLDOUT。禁止改历史冻结版本。

### 4.3 三类验证

| 类型 | verification_class | 用途 |
|---|---|---|
| 确定性测试 | DETERMINISTIC | 规则、fixture、代码行为 |
| 真实候选评测 | LIVE_CANDIDATE | 即将发布版本的 LIVE/E2E |
| 历史证据重评 | HISTORICAL_RESCORE | 只重跑评估器，不能证明新代码改善 |

定时计划仍默认 REPLAY。受信任发布候选可在预算内跑 LIVE。

### 4.4 质量门禁与 CI

可配置：通过率、百分点下降、新增回归、关键样本、安全硬失败、覆盖率、评估器错误、P95、Token 增长。示例策略：通过率 ≥ 90%、下降 ≤ 2pt、关键新增回归 0、安全硬失败 0、必测样本全部执行。

CI 使用 IAM SERVICE Token（`eval:ci:read` / `eval:ci:gate`），脚本 `scripts/ci/platform-quality-gate.py` 幂等触发、轮询、超时、非 0 退出。生产工作流默认 **未激活 BLOCKED**，不破坏现有部署。

## 5. 数据库与 Redis

迁移：`services/platform/alembic/versions/20261228_0008_platform_v8.py`

扩展：`platform_eval_regression_cases`、`platform_governance_samples`、`platform_eval_jobs`、`platform_eval_plans`、`platform_release_assessments`。门禁结果状态增加 PENDING。

Redis：**未新增 Key**。调度锁、评测租约沿用 V3/V6。PostgreSQL 仍是状态真相。

## 6. 测试状态

| 项 | 状态 |
|---|---|
| 失败分类、租户去重、评测回路不自动进样本 | 单元测试 `test_v8_optimization.py` |
| 修复生命周期、不足证据不能结案 | 单元测试 |
| 门禁 PASSED/FAILED/PENDING/INCONCLUSIVE | 单元测试（含 V3 回归） |
| 新增回归、安全硬失败、评估器故障、SHA 不匹配、历史重评 | 单元测试 |
| Commit 触发幂等键 | 单元测试 |
| Platform pytest | 需在 `services/platform` 执行 |
| CI 脚本未启用时不拦截 | `platform-quality-gate.py` dry-run |
| 真实模型 LIVE | 未在本环境执行；缺环境应 BLOCKED |
| 浏览器端到端 | 代码已接入菜单，需启动后手测 |
| 生产验收 | 未执行；生产门禁默认未激活 |

## 7. 未完成 / 可接受局限

- 没有独立测试环境时，生产 AI 门禁保持 BLOCKED，不得伪造通过。
- 未自动检测 Git/镜像变化，Commit 触发仍需显式 event_key。
- 语义近似去重仍是问题文本精确归一化哈希。
- 实验通过不会自动改生产模型或 Prompt。

## 8. 推荐提交说明（不要自动执行）

```text
feat(platform): 打通失败样本治理、持续回归评测与 CI/CD 质量门禁
```
