# Platform V1 学习指南

配套实现：[v1-development-summary.md](v1-development-summary.md)

代码以当前仓库为准。不要按「第几天学哪一章」拆开读。贯穿场景：**平台管理员要确认 Copilot 查销售订单这件事有没有跑起来、评测过没有、有没有越权。**

---

# 第一层：必学内容

## 1. 为什么建设统一中台

业务系统各自记账：ERP 记订单，Knowledge 记检索，Copilot 记 Agent Run。平台管理者问三个问题时，要分别登录三个后台：

1. 这一周 Agent 跑了多少次、花了多少 Token？
2. RAG / Agent 评测最新一轮失败在哪条样本？
3. 有没有工具被权限拒绝，谁处理了？

中台把「看数、评测、风控」收成一个入口。它不替代 Copilot 聊天，也不替代 ERP 下单。

## 2. 三个中台分别解决什么

- **数据中台**：把源服务只读指标和运行事件拉到 Platform 库，按租户展示。
- **评测中台**：引用 Knowledge / Copilot 已有数据集，调度它们的执行器，把结果标准化展示。
- **安全风控**：接入已有拒绝日志，跑少量确定性规则，给人处理，而不是实时拦请求。

## 3. 为什么三个中台合成一个后端

团队和流量都还小。拆三个微服务要三套迁移、三套鉴权、三次联调。V1 用**模块化单体**：一个 FastAPI、一个 PostgreSQL 逻辑库，目录按 `data` / `evaluation` / `security` 分开。以后数据量上来再拆库或拆服务。

## 4. 为什么用平台级权限

租户管理员只能管自己的店。平台管理员要看多家店，但不能让店长自己给自己加「看全部租户」的权限。所以 IAM 增加 `users.platform_role`：`NONE` / `VIEWER` / `ADMIN`，和租户 RBAC 分开。

## 5. Platform 与 Agent Harness

Harness 保证**这一次 Agent 执行**稳定、可恢复、受 ToolPolicy 约束。Platform 保证**很多租户、很多次执行**可以被看见、被评测、被人工处置。交集是 Run ID / Trace ID，不是同一套代码。

## 6. 总流程

```mermaid
flowchart TD
    A["平台账号登录 IAM"] --> B["JWT audience=neorvion-platform"]
    B --> C["Platform 向 IAM 读取 platform_role"]
    C --> D{"角色"}
    D -->|NONE| E["403 拒绝"]
    D -->|VIEWER/ADMIN| F["按授权租户工作"]
    F --> G["数据同步"]
    F --> H["调度源评测"]
    F --> I["扫描安全事件"]
    G --> J["指标与事件页"]
    H --> K["失败样本与报告"]
    I --> L["人工处置 + 审计"]
```

## 7. 三个闭环

**数据**：Copilot 真实聊天产生 Agent Run → Platform 点同步 → 按 Run ID 找到事件 → 再同步不会插入重复行。

**评测**：同步评测对象 → 创建任务 → 源服务 REPLAY/实验跑完 → 详情页看汇总和失败样本。

**安全**：源服务拒绝越权 → 扫描接入 → 规则可再记一条 → 标记已解决或误报。

## 8. 实际操作

1. 确认 IAM 已引导平台管理员，且 `JWT_AUDIENCES` 含 `neorvion-platform`。
2. 启动 IAM、ERP、Knowledge、Copilot、Platform 后端、Platform 前端。
3. 打开 http://localhost:8020 登录。租户管理员应被拒绝。
4. 数据源页同步 `copilot`，指标分析按 Run ID 过滤。
5. 评测对象页从源服务同步，选一条创建并执行，打开运行详情。
6. 安全概览点扫描，打开事件，标记处理中/已解决。

---

# 第二层：核心实现

## 1. 登录与权限调用链

1. 调用方：`apps/platform/src/pages/LoginPage.tsx` 的 `onFinish`。
2. 输入：邮箱、密码。
3. 执行：`loginAccount` → IAM `POST /api/v1/auth/login`；`fetchIamProfile` → IAM `GET /api/v1/auth/me`。若 `platform_role` 不是 ADMIN/VIEWER，立即登出。
4. 进入工作台后：`getMe` → Platform `GET /api/v1/me`。
5. 下一步：`app/api/deps.py` 的 `get_principal` 校验 JWT，再 `ScopeService.identity` 向 IAM `GET /api/v1/internal/platform/identity` 读角色。前端角色字段不被信任。

跨租户：`get_tenant_scope` 读可选 `tenant_id`。`ScopeService.resolve_tenant_ids` 列出 IAM 全部 ACTIVE 租户；未传则返回全部；传入但不在列表则 403。

## 2. 数据同步调用链

1. 调用方：`DataSourcesPage` → `syncSource`。
2. 输入：`service_code`（erp/knowledge/copilot），可选 `tenant_id`。
3. 执行：`data.trigger_sync` → `DataSyncService.enqueue_sync` 写入 `platform_sync_jobs` → `worker.schedule_sync`。
4. `DataSyncService.run_job`：Redis 锁 `platform:lock:sync:{id}`；按租户 `SourceClient.get("/api/v1/internal/platform/metrics")`；Copilot 再拉 agent-runs / tool-runs；Knowledge 拉 retrieval-logs。
5. 事件 `ON CONFLICT DO NOTHING`，指标 `ON CONFLICT DO UPDATE`。游标只在本页成功后前进。
6. 返回：任务状态 SUCCESS / PARTIAL / FAILED。源服务不可用记 PARTIAL 或 FAILED，不伪造数字。

## 3. 评测调度调用链

1. 调用方：`EvalTargetsPage` → `syncEvalTargets` / `createEvalJob`。
2. `EvaluationHubService.sync_targets` 读 Knowledge experiments 与 Copilot datasets，upsert `platform_eval_targets`。
3. `create_job` 用 `idempotency_key` 防重复创建。
4. `execute_job` 调源服务：
   - Knowledge：`POST .../evaluation/experiments/{id}/run`
   - Copilot：`POST .../evaluation/runs`，`execution_kind=REPLAY`
5. `collect_job` 拉运行状态、metrics、case 结果，失败样本进详情页。
6. Copilot 源服务创建评测时 `safety_write_tools=False`，避免评测写真实库存。

## 4. 安全事件调用链

1. 调用方：`scanSecurity` → `SecurityHubService.ingest_and_detect`。
2. 拉取 Copilot `security-events`（治理审计拒绝 + 工具 403）。
3. 再跑已实现规则。预留规则即使开关被点开也会被 `patch_rule` 拒绝启用。
4. `handle_event` 写处置记录和审计。

脱敏：`app/core/redaction.py` 的 `redact`，禁止把 Token / API Key 原文入库。

## 5. 数据库要点

主键都是自增 `id`。跨库源记录只用逻辑引用，没有跨库外键。

幂等：

- 同步任务 `idempotency_key`
- 评测任务 `idempotency_key`
- 运行事件 `(source_service, source_record_id, event_type)`
- 安全事件 `(source_service, source_event_id)`

保留：事件 90 天、指标 180 天、审计 365 天（配置项，V1 未做自动清理作业）。

```mermaid
erDiagram
    platform_data_sources ||--o{ platform_sync_jobs : syncs
    platform_eval_targets ||--o{ platform_eval_jobs : runs
    platform_eval_jobs ||--o{ platform_eval_case_results : cases
    platform_security_events ||--o{ platform_risk_actions : handled
    platform_risk_rules ||--o{ platform_security_events : detects
```

## 6. 优先阅读的文件

1. `services/platform/app/api/deps.py` — 平台身份与租户范围。
2. `services/platform/app/services/data_sync.py` — 增量、去重、部分失败。
3. `services/platform/app/services/evaluation.py` — 适配源评测，不重写引擎。
4. `services/platform/app/services/security.py` — 已实现 vs 预留规则。
5. `services/iam/app/services/platform_grants.py` — 平台角色与租户角色分离。

---

# 第三层：深入研究

第三层不阻塞 V1。

- **一致性**：同步不是两阶段提交。源服务在拉数后仍会新增 Run；下次增量游标继续。指标按时间窗覆盖，不是流水账。
- **游标**：先写事件再前进游标。若中途崩溃，可能重复拉取，但 unique 约束让插入成为空操作。
- **并发**：同一 job 进程内 `_inflight` + Redis 锁。管理员连点两次同步会建两个 job，这是两次手工任务，不是重复计算同一窗口外的新事件。
- **评测规模**：V1 串行调度源服务。大规模需要独立 worker 池和租户级并发上限。
- **OLTP vs OLAP**：现在 PostgreSQL 既存作业又存指标。数据量上来可把 `platform_runtime_events` 迁到分析库，API 不变。
- **事件驱动**：源服务出站 webhook / 队列可以取代拉取。要先保证幂等键不变。
- **实时风控**：继续留在源服务。Platform 做离线检测。Platform 挂了不能让下单和聊天一起挂。

---

# 面试题与回答模板

回答必须结合本仓库实现，不要编造生产 QPS。

## 平台架构及跨租户治理

**1. 为什么模块化单体而不是三个微服务？**  
V1 三个中台共享认证、租户范围、审计和后台任务。拆服务要先有独立扩容理由。当前用目录分模块，一个进程、一个库，降低联调成本。

**2. 为什么复用 IAM 而不是 Platform 自建登录？**  
密码加密、Refresh Cookie、JWT 轮换已经在 IAM。再做一套会分叉。Platform 只增加 `platform_role` 和 audience `neorvion-platform`。

**3. 如何保证跨租户数据安全？**  
JWT 只证明人是谁。角色从 IAM 内部接口读取。租户列表也从 IAM 来。查询一律 `tenant_id IN authorized`。URL 改 `tenant_id` 会 403。

**4. 普通租户管理员为什么进不来？**  
`get_principal` 要求 `platform_role in {ADMIN, VIEWER}`。租户 OWNER 的 `platform_role` 默认 `NONE`。

**5. Platform 挂了为什么业务还能跑？**  
源服务不调用 Platform。同步和评测是 Platform 主动拉。风控实时阻断仍在 IAM / ToolPolicy。

**6. 全部租户为什么不能前端传 ALL？**  
后端把「未传 tenant_id」解释为授权全集。前端无法伪造超范围 ID。

## 数据中台

**1. 为什么不直连各业务库？**  
写权限和表结构会泄漏。导出接口用内部密钥 + 租户头，Platform 无业务库账号。

**2. 增量同步和幂等怎么做？**  
游标是源表自增 ID。事件 unique 约束。指标按窗口 upsert。重复同步更新同一窗口，不叠两条。

**3. 多币种金额为什么不能加？**  
ERP 报表本身禁止跨币种合计。Platform 保留 `currency_code`，跨租户概览对金额显示不可用。

**4. Token 成本是账单吗？**  
不是。来自 Copilot `estimated_cost` 和 `pricing_version`，文案写明估算。

**5. 源服务暂时不可用怎么办？**  
`SourceClient` 转 503。该租户记入 `failed_tenants`，任务 PARTIAL，数据源 DEGRADED。已成功租户数据保留。

**6. 为什么现在不上 Kafka？**  
拉取能覆盖 V1 验收场景。上队列要先有稳定事件契约和运维，收益不够。

## AI 评测中台

**1. 如何统一 RAG 和 Agent 评测？**  
统一的是对象、任务、运行、样本展示。执行仍走源服务。不适用的指标不算。

**2. 怎样判断 Agent 对不对？**  
优先数据集里的确定性断言（工具、参数、禁止动作）。LLM-as-a-Judge 和人工覆盖分开字段，不把自评当唯一正确答案。

**3. 评测副作用怎么隔离？**  
Copilot 评测 `safety_write_tools=False`，默认 REPLAY。不调用真实写订单工具。

**4. 重复点击创建任务？**  
`idempotency_key` unique。相同 key 返回原任务。

**5. Platform 为什么不重写评测引擎？**  
Knowledge / Copilot 已有运行器和数据集版本。重写会双份维护，且容易绕过源服务安全开关。

## AI 安全风控中台

**1. 风控和 Guardrail / ToolPolicy 有何区别？**  
ToolPolicy 在请求路径上拒绝。Platform 事后收录拒绝事件，给人处理。V1 不做实时阻断。

**2. Harness 和 Platform 有何区别？**  
Harness 管单次执行的上下文、工具、审批、恢复。Platform 管跨服务、跨租户的数据、评测和治理。

**3. 为什么不说已经解决 Prompt Injection？**  
只做了密钥形态脱敏和预留规则。真实注入要结合工具白名单、权限和审批，那是源服务的事。

**4. 规则如何避免重复告警？**  
`source_event_id` 按规则+租户+窗口或源记录生成，冲突则忽略。

**5. 敏感信息怎么处理？**  
入库前 `redact`。源导出也不返回 Token 原文。

**6. 数据增长后怎么扩？**  
先加归档和只读副本；事件表拆分；同步改推送。不必第一步上 ClickHouse。
