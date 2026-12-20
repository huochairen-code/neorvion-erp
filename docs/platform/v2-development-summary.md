# Platform V2 开发说明

配套学习：[v2-learning-guide.md](v2-learning-guide.md)

代码以当前仓库为准。V2 在 V1 三个中台上补齐：**可靠采集 → 执行链路 → 异常检测 → 失败归因 → 回归评测 → 版本对比 → 质量门禁**。不新增微服务，不引入 Kafka / Flink / ClickHouse / Elasticsearch / Prometheus / Grafana。

## 1. V2 解决的问题

V1 已经能看指标、调度评测、登记风险事件，但闭环不完整：

1. 同步用单调 ID 游标，源记录更新会漏；任务状态没有租约，重启和并发不安全。
2. Copilot / Knowledge 的运行记录没有统一执行视图，无法判断「哪一步慢、哪一步错」。
3. 评测结果会随当前配置漂移；两次运行不能公平对比；失败没有归因；没有回归样本和质量门禁。
4. 风险每次扫描都可能重复建事件；没有告警冷却；与 Trace 对不上。
5. V1 审查确认的身份问题仍在：ERP Token audience 过宽、会话未回源核验、bootstrap 静默提权、敏感 IO 默认可见。

V2 把这些问题修在同一条治理链路上，而不是再堆 CRUD 页面。

## 2. 实际完成功能

### 2.1 V1 P0/P1 身份与授权（优先修复）

| 问题 | V2 处理 |
|---|---|
| ERP Token 可带 `neorvion-platform` audience | 登录按 `app_context` 签发：ERP 用业务 audience，Platform 用 `neorvion-platform`。Cookie 也按上下文分开。 |
| JWT 通过后不核验会话 | Platform `get_principal` 必须带 `sid`，回源 IAM `PlatformGrantService.authorize`：ACTIVE、未强制改密、会话有效、token_version 一致。 |
| bootstrap 已存在用户静默提权甚至复活 | 默认跳过。只有 `IAM_BOOTSTRAP_ALLOW_PROMOTE=true` 且账户 ACTIVE 才允许提权。 |
| 内部改角色无操作者 | `set_role` 必须 `X-Platform-Actor-User-Id`，且 actor 必须是 ACTIVE ADMIN。 |
| VIEWER 默认可看敏感评测/IO | VIEWER 默认只有 `platform:access` / `data:read` / `audit:read`。`eval:sensitive:read`、`trace:io:read` 单独授权。 |
| Token 指标被当密钥脱敏 | `input_tokens` 等指标键白名单，不再被 `_token` 后缀误伤。 |

约束仍然成立：普通 ERP 租户账户不能因租户 OWNER 获得平台权限；跨租户由后端 `ScopeService` 过滤；源服务不依赖 Platform 做实时门禁。

### 2.2 数据采集可靠性

- 全量初始化：无游标时从源服务第一页拉起。
- 增量：`(updated_at, id)` 复合游标；无 `updated_at` 的流仍用 ID。
- 重叠窗口：`sync_overlap_seconds`（默认 30s），避免同秒多条和延迟写入丢数据。
- 游标只在本页成功 upsert 之后推进。
- 幂等：`platform_runtime_events` unique `(source_service, source_record_id, event_type)`，ON CONFLICT 更新状态/耗时。
- 同步任务：`attempt` / `max_attempts` / `worker_id` / `lease_until` / `timeout_at`。
- 并发：PostgreSQL CAS 抢租约 + Redis 锁；Redis 不可用时 CAS 仍有效。
- 重启：`recover_loop` 只捞 `QUEUED` 或租约过期的 `RUNNING`。
- 部分失败：租户级提交，流失败记 `PARTIAL`，不推进失败流的游标。
- 前端：同步状态、数量、失败原因、延迟、历史、手动重试。

### 2.3 统一可观测性

**不是 OpenTelemetry 采集。** Platform 根据源业务记录重建执行视图，`provenance=RECONSTRUCTED`。

- Copilot：Agent Run / Tool Run / Skill Run / Model Call / Task Run。`trace_id` 优先用 `request_id`。
- Knowledge：RetrievalLog 持久化 `request_id`，导出 query preview、hash 和真实 stages。
- Trace 详情：执行树、时间、状态、错误、模型/工具、授权后的 IO。
- 性能：请求量、成功率、P50/P95、模型/工具次数、Token、估算成本。缺失显示无数据，不当作 0。
- 敏感 IO 需 `trace:io:read`；否则 `strip_io`。

### 2.4 评测治理

- 启动时写入 `config_snapshot` / `dataset_content_hash`。
- 版本对比检查数据集哈希和指标口径；不兼容标记 `INCOMPATIBLE`。
- 失败归因：AUTO / LLM_ASSIST / HUMAN；证据不足 `UNKNOWN`。
- 回归案例：脱敏 + 人工确认后才能进数据集；不自动把线上客户原文复制到全局集。
- 质量门禁：`PASSED` / `FAILED` / `INCONCLUSIVE`。样本不足不得判定通过。本版不阻断部署。

### 2.5 安全风控

新增确定性规则：工具重复调用、模型失败率、耗时、权限拒绝频率、同步延迟。

事件指纹 `risk_type:tenant_id:entity`，重复扫描更新 `occurrence_count` / `last_seen_at`。告警冷却默认 30 分钟。事件可看关联 Trace；Trace 可看风险事件。Platform 仍不实时拦截工具调用。

### 2.6 源服务最小埋点

- Copilot 导出：`updated_after`、Skill/Model/Task、ToolRun 通过 Message.request_id 关联。
- Knowledge：middleware `request_id` 写入 RetrievalLog；导出 stages。
- 未改 Copilot Runtime、V16 持久化、V17/V18 上下文。

## 3. 开源组件取舍

| 方案 | 结论 |
|---|---|
| OpenTelemetry | 不部署 Collector。Trace 字段对齐常见语义，数据来自业务记录重建。 |
| Langfuse / Phoenix | 不引入。会重复 Agent Run，且要把业务数据送出进程。 |
| Ragas / DeepEval | 不引入。Knowledge / Copilot 已有评测执行器。 |
| LangGraph 观测 | 不替换现有 Harness。 |
| Kafka / ClickHouse / ES / Prometheus | 当前增量拉取和 PostgreSQL 足够。 |

## 4. 数据库与 Redis

迁移：

- IAM `20261220_0005_platform_v2_auth`
- Knowledge `0014`（RetrievalLog.request_id）
- Platform `20261220_0002_platform_v2`

新增或扩展表：`platform_traces` / `platform_spans` / `platform_eval_comparisons` / `platform_eval_regression_cases` / `platform_risk_alerts`；任务租约、游标、指纹、快照、门禁字段挂在原表。

Redis：

| Key | 类型 | TTL | 用途 |
|---|---|---|---|
| `platform:lock:sync:{id}` | STRING | 300s | 同步互斥 |
| `platform:lock:eval:{id}` | STRING | 300s | 评测互斥 |
| `platform:lock:stream:{source}:{tenant}:{stream}` | STRING | 300s | 单流通用锁 |
| `platform:jobs:v1` | LIST | 无 | 可选队列，实际调度仍是进程内 task |

最终状态只写 PostgreSQL。Trace 保留 `trace_retention_days`（默认 30）。

## 5. 前端菜单

平台概览；数据中台（概览/数据源/同步/运行/性能）；评测中台（对象与任务/版本对比/回归案例）；安全风控（概览/事件/规则/告警/审计）；平台管理。Trace 详情从运行记录进入，无独立空菜单。

## 6. 端到端场景（设计路径）

**Copilot：** 问「哪个销售订单金额最大？」→ Agent Run → Platform 增量同步 → 数据中台 Trace → 评测/回归/门禁 → 安全规则与事件关联。

**Knowledge：** 真实问答 → RetrievalLog stages → 重建 Trace → RAG 评测对比。

不得用假运行数据充当真实验收。本仓库单元测试已覆盖游标、门禁、归因、脱敏、bootstrap；真实模型和浏览器验收见测试表。

## 7. 测试状态

| 项 | 状态 |
|---|---|
| 复合游标编解码 | 单元测试 |
| 质量门禁样本不足 INCONCLUSIVE | 单元测试 |
| 失败归因 UNKNOWN / PERMISSION / RECALL | 单元测试 |
| Token 指标不被脱敏误伤 | 单元测试 |
| bootstrap 不静默提权 | 单元测试 |
| 风险指纹稳定 | 单元测试 |
| 多实例 CAS + Redis 锁 | 已实现，集成未在本环境跑满 |
| 真实模型评测 | 未在本环境执行 |
| 浏览器端到端 | 未在本环境执行 |
| 生产验收 | 未执行 |

## 8. 未完成 / 边界

- 服务身份 JWT 仍未全面替代 `X-Internal-Key`（内部导出继续用内部密钥 + actor header）。
- 质量门禁不接入 CI/CD。
- 无外部告警渠道。
- 删除记录：源导出未提供 tombstone 时，Platform 不猜测删除。
- 不采集模型隐藏思维链。

## 9. 推荐提交说明（不要自动执行）

```text
feat(platform): 完成 V2 采集可靠性、Trace 治理与评测风控闭环

fix(iam): 按应用上下文签发 audience 并核验平台会话
```
