# Platform V3 开发说明

配套学习：[v3-learning-guide.md](v3-learning-guide.md)  
总览：[platform-architecture-guide.md](platform-architecture-guide.md)

代码以当前仓库为准。V3 是 Platform 当前阶段的收尾版本：把 V1 采集、V2 Trace/对比/门禁/风控，串成**可调度、可回归、可门禁、可报告**的质量治理闭环。不新增微服务，不引入 Kafka / Flink / Airflow / Celery / ClickHouse。

## 1. V3 解决的问题

V2 已经能看 Trace、手动跑评测、对比两次运行、登记风险。但仍缺运营闭环：

1. 评测靠人手点「创建任务」，不能按计划回归。
2. 线上失败不会自动变成待确认案例。
3. 确认回归案例不会写入源数据集新版本。
4. 质量门禁没有策略版本，也没有发布评估记录。
5. 没有基于真实统计的日/周治理报告。
6. 调度没有窗口去重、频率限制和预算字段。

V3 把这些接在同一条链上，而不是再堆 CRUD 中台。

## 2. 能力复用矩阵（审查结论，不是规划假设）

| 已有能力 | 实际实现位置 | V3 复用方式 | 是否需要完善 |
|---|---|---|---|
| 平台/租户身份隔离 | IAM `platform_role` + `ScopeService` | 继续后端强制 scope | 否 |
| 跨租户授权 | `services/platform/app/services/scope.py` | 计划/报告/门禁全部走 TenantScope | 否 |
| 同步幂等与恢复 | `data_sync.py` + `claim.py` + `recover_loop` | 评测任务沿用 CAS 租约 | 补 max_attempts / 超时失败 |
| Trace/Span 真实来源 | RuntimeEvent 重建，`view_kind=RECONSTRUCTED` | 候选案例扫描 Trace/事件 | 仍非 OTel |
| 评测真实执行 | `EvaluationHubService` 调 Copilot/Knowledge | 计划触发仍走源执行器 | 持续评测只允许 REPLAY |
| 数据集/配置快照 | `config_snapshot` / `dataset_content_hash` | 拆 requested/runtime/archived | 未知配置不得回推 |
| 版本对比 | `EvalGovernanceService.compare` | 发布评估复用对比 | 否 |
| 回归案例 | `platform_eval_regression_cases` | 自动发现 + 确认写入源数据集 | V2 确认不回写，V3 补齐 |
| 风险与告警 | `SecurityHubService` | 风险→安全案例，关闭≠评测通过 | 否 |
| 质量门禁 | `apply_quality_gate` | 策略版本 + 发布评估 + CI 查询 | 补百分点口径、安全未执行 INCONCLUSIVE |
| 后台任务 | asyncio worker + recover_loop | 增加轻量 scheduler_loop | V2 无 cron，V3 用间隔调度 |

## 3. 实际完成功能

### 3.1 持续评测计划

管理员可创建计划：对象、冻结版本、REPLAY、基线任务、门禁策略、间隔、超时、重试、并发、Token/费用预算、暂停。

触发：手动、定时（interval）、显式版本事件、受控候选。无法可靠检测的版本变更不伪造自动触发。

去重：`(plan_id, trigger_key)` 部分唯一索引。同一窗口重复调度返回已有任务。

### 3.2 调度与执行

- 调度器 `scheduler_loop` 发现 `next_run_at <= now` 的启用计划。
- Worker `schedule_eval` 领取并执行。
- 源服务评测执行器不变。
- 错过窗口：只补一个到期槽，随后跳到当前之后，不回放成 N 次。
- 暂停恢复：不把积压窗口一次性打出。
- Redis 锁只防并发；PostgreSQL 状态和唯一键才是真相。

### 3.3 候选案例与回归

从 RuntimeEvent / 失败评测样本 / 风险事件 / 失败 Trace 生成 **DRAFT**。文本相似不跨租户合并。确认后可写入**该租户**源数据集并冻结**新**版本，不改历史冻结快照，不复制到全局集。

评测计划自己产生的失败不会再触发同类候选评测，避免回路。

### 3.4 质量门禁与发布评估

门禁结果：PASSED / FAILED / INCONCLUSIVE。未完成、样本不足、口径不兼容、安全评测未执行不得 PASSED。

发布评估：选候选运行 → 对比基线 → 执行门禁 → 人工批准/拒绝/豁免。严重安全失败不可豁免。提供 `GET /eval/gates/query` 给未来 CI/CD，本版不部署服务。

### 3.5 治理报告

确定性 Markdown 模板。窗口、租户范围、数据来源和缺失项写在报告里。估算 Token 与实际消耗分开。不引入自动修代码 Agent。

## 4. 数据库与 Redis

迁移：`services/platform/alembic/versions/20261220_0003_platform_v3.py`

新表：`platform_eval_plans`、`platform_quality_gate_policies`、`platform_quality_gate_results`、`platform_release_assessments`、`platform_governance_reports`。

扩展：`platform_eval_jobs` 计划/触发键/超时/预算；`platform_eval_regression_cases` 来源/指纹/提升版本。

Redis Key：

| Key | 类型 | TTL | 原因 |
|---|---|---|---|
| `platform:lock:eval:{id}` | STRING | 300s | 评测互斥 |
| `platform:lock:scheduler:tick` | STRING | 25s | 多实例调度互斥 |
| `platform:jobs:v1` | LIST | 无 | 仍无消费者，不是真相 |

计划、门禁、发布、报告只写 PostgreSQL。

## 5. 测试状态

| 项 | 状态 |
|---|---|
| 调度窗口去重、错过窗口一次追赶 | 单元测试 |
| 频率/并发限制、REPLAY 门禁 | 单元测试 |
| 门禁 INCONCLUSIVE/FAILED/PASSED | 单元测试 |
| 百分点 vs 相对百分数 | 单元测试 |
| 候选指纹不跨租户 | 单元测试 |
| 报告模板不含编造因果 | 单元测试 |
| 多实例 CAS + Redis | 已实现，本环境未跑满集成 |
| 真实模型评测 | 未在本环境执行 |
| 浏览器端到端 | 未在本环境执行 |
| 生产验收 | 未执行 |

## 6. 未完成 / 可接受局限

- 服务身份 JWT 仍未全面替代 `X-Internal-Key`。
- 不自动检测 Git/镜像版本变化，只提供显式 trigger。
- LIVE / END_TO_END 持续评测继续禁用。
- 报告不发送外部渠道。
- 千万级 Trace 存储、ClickHouse、完整 CI/CD 不属于本阶段。

## 7. 推荐提交说明（不要自动执行）

```text
feat(platform): 完成 V3 持续评测、回归治理与质量门禁闭环
```
