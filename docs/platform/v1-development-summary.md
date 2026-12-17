# Platform V1 开发说明

统一数据、评测、安全风控中台。独立后端 `services/platform`（8014）与独立前端 `apps/platform`（8020），逻辑库 `neorvion_platform`，不混入 Copilot / Knowledge 库。

## 解决了什么问题

ERP、Knowledge、Copilot 已经各自有业务数据和部分评测/审计，但平台管理员无法在一个入口里：

1. 看跨租户业务指标和 Agent 运行数据。
2. 调度已有 RAG / Agent 评测并看失败样本。
3. 把权限拒绝、工具失败等事件收成可处理的风险记录。

V1 不建数仓、不引入 Kafka/ClickHouse，也不改写 Copilot Runtime。三个中台共用一个 FastAPI 进程，模块边界分开。

## 能力复用清单

| 已有能力 | 所属服务 | Platform 如何复用 | 是否需要修改源服务 |
|---|---|---|---|
| 用户、密码、Refresh Cookie、JWT RS256 | IAM | Platform 登录走 IAM `/auth/login`；Access Token audience=`neorvion-platform` | 是：`users.platform_role`、JWT audience、内部 identity API |
| 租户列表 | IAM | 内部接口列出 ACTIVE 租户；“全部租户”由后端计算 | 是：`/api/v1/internal/platform/tenants` |
| 平台管理员引导 | IAM `bootstrap_platform_admin` | 引导账号写入 `platform_role=ADMIN` | 是：同步 `is_platform_admin` |
| 销售/售后/库存概览 | ERP `AnalyticsService.overview` | 只读导出 `/internal/platform/metrics` | 是：新增导出路由 |
| 知识库/文档/检索统计 | Knowledge overview + usage | 只读导出 metrics 与 retrieval-logs | 是：新增导出路由 |
| RAG 评测实验与运行 | Knowledge EvaluationService / EvaluationRunService | Platform 只引用并触发 `experiments/{id}/run` | 是：内部触发，不改执行器 |
| Agent Run / Tool Run / ModelCall | Copilot | 增量拉取事件；指标来自聚合查询 | 是：新增导出路由 |
| Agent 评测数据集与 REPLAY | Copilot `AgentEvaluationService` | 触发 `evaluation/runs`，源服务硬编码 `safety_write_tools=False` | 是：内部触发 |
| 治理审计、工具 403 | Copilot `AIGovernanceAudit` / ToolRun | 导出为安全事件 | 是：security-events 导出 |
| Redis 锁思路 | Copilot Worker | Platform 只用锁和可选队列；状态在 PostgreSQL | 否 |
| 前端认证刷新 | `@neorvion/shared` `createSessionRefresh` | Platform 自己 refresh，不依赖 ERP Shell | 否 |
| 主题与 UI | `@neorvion/theme`、antd | 独立布局复用主题 | 否 |

## 认证与跨租户

- 普通租户 OWNER/ADMIN **不能**进入 Platform。必须 `platform_role` 为 `VIEWER` 或 `ADMIN`。
- 前端传的 `tenant_id` 只能是单个正整数。不传表示全部授权租户，由 `ScopeService.resolve_tenant_ids` 向 IAM 拉取后过滤。
- 修改类接口（同步、评测、处置、改规则、改角色）要求 `ADMIN`。
- Platform 不可用时，ERP / Knowledge / Copilot 现有业务接口不受影响；它们不回调 Platform。

## 数据中台

同步任务：`platform_sync_jobs`。游标：`platform_sync_cursors`。事件幂等：`(source_service, source_record_id, event_type)`。指标幂等：服务+租户+指标+时间窗。

金额保留 `currency_code`，跨租户不同币种在概览里显示不可用，不直接相加。Token 成本来自 `copilot_model_calls.estimated_cost`，界面说明是估算。

## 评测中台

Platform 保存 `EvalTarget` / `EvalJob` / `EvalCaseResult` 引用。题目和执行仍在源服务。

- Knowledge：复用实验运行。
- Copilot：默认 REPLAY，不创建真实采购单、不改库存。

判定类型：`DETERMINISTIC` / `LLM_JUDGE` / `HUMAN`。模型自评不是唯一依据。

## 安全风控

已实现规则：高频工具调用、连续失败、权限拒绝、Token 超阈值、基础敏感字段形态。

预留且默认关闭：Prompt Injection、跨租户实时阻断。实时阻断仍在 IAM / ToolPolicy / 审批门禁。

事件处置：OPEN → IN_PROGRESS / RESOLVED / FALSE_POSITIVE，写 `platform_risk_actions` 和 `platform_audit_logs`。

## Redis

| Key | 类型 | TTL | 用途 |
|---|---|---|---|
| `platform:lock:sync:{job_id}` | STRING | 300s | 同步互斥 |
| `platform:lock:eval:{job_id}` | STRING | 300s | 评测互斥 |
| `platform:jobs:v1` | LIST | 无 | 可选队列，V1 实际用进程内 `asyncio.create_task` |

Redis 不可用时锁获取失败会放行，靠数据库状态机和进程内 `_inflight` 防重。任务最终状态只写 PostgreSQL。

## 开源组件评估（V1 不接入）

| 方案 | 能解决什么 | 为何本版不用 |
|---|---|---|
| Langfuse / Phoenix | Trace 可视化 | 与 Copilot Agent Run / Trace 重复，需额外服务 |
| OpenTelemetry | 分布式追踪 | 已有 request_id / run_id，不必为中台再部署 Collector |
| Ragas / DeepEval | RAG 指标 | Knowledge 已有评测执行器，Platform 只调度 |
| Kafka / ClickHouse | 大规模事件与 OLAP | 当前增量拉取足够，增加运维成本 |

Harness（Context Builder、Runtime、Guardrail、Approval）属于 Copilot 执行层；Platform 是治理层。二者不合并。

## 启动

```bash
# 已有 PostgreSQL 实例上建库（数据卷若早已初始化，init 脚本不会再跑）
psql -U postgres -c "CREATE DATABASE neorvion_platform;"

cd services/platform
uv sync
uv run alembic upgrade head
uv run python -m app

# 另一个终端
pnpm --filter @neorvion/platform dev
```

浏览器打开 http://localhost:8020 。使用 IAM 中 `platform_role=ADMIN` 的账号。本地引导账号由 `python -m app.scripts.bootstrap_platform_admin` 创建。

IAM 必须包含 `JWT_AUDIENCES=...neorvion-platform`，且 `INTERNAL_SERVICE_KEY` 与 Platform / 源服务导出密钥一致。修改后需要重启 IAM。
