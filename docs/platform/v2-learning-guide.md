# Platform V2 学习指南

配套实现：[v2-development-summary.md](v2-development-summary.md)

贯穿场景：**平台管理员看到 Copilot 查销售订单答错了，要能顺着 Trace 找到失败步骤，做成回归案例，再评测对比，同时确认有没有风险事件。**

不要按天数拆章。先读第一层，再按推荐顺序打开源码。

---

# 第一层：整体理解

## 1. 为什么需要 V2

V1 把三个中台放进一个后台，解决「去哪看」。V2 解决「看了以后怎么办」：数据是否同步完整、一次 Agent 调用卡在哪、这次改动能不能和上次公平比较、同样的风险会不会刷屏。

没有可靠采集，Trace 是空的。没有 Trace，评测失败只能看分数。没有评测对比，优化是感觉。没有风控聚合，安全页是噪音。

## 2. 为什么 AI 项目需要可观测性

传统接口失败有 HTTP 状态码。Agent 失败可能是意图错、工具参数错、检索没命中、模型胡编，表面都是「回答不对」。必须把一次请求拆成步骤，才能定位。

## 3. Trace 和 Span 通俗解释

- **Trace**：一次完整请求，例如用户问「哪个订单金额最大」。
- **Span**：其中一步，例如意图识别、选 Skill、调 `sales.list_orders`、调模型。

本项目的 Trace **多数是重建视图**：把 AgentRun / ToolRun / RetrievalLog 按 `request_id` 拼起来，并标明 `RECONSTRUCTED`。不要把它说成源服务已经埋了 OpenTelemetry。

## 4. 采集、评测、风险如何联动

```mermaid
flowchart TD
  A[源服务真实执行 Copilot 或 Knowledge] --> B[业务表写入 Run 或 RetrievalLog]
  B --> C[Platform 增量同步]
  C --> D[幂等写入 RuntimeEvent]
  D --> E[重建 Trace 与 Span]
  E --> F[数据中台查看链路和性能]
  E --> G[评测失败归因与回归案例]
  E --> H[确定性风险扫描]
  G --> I[版本对比与质量门禁]
  H --> J[指纹聚合与告警冷却]
  I --> K[判断优化是否回退]
  J --> L[人工调查处理审计]
```

## 5. V1 与 V2 架构对比

相同：一个 Platform 前端（8020）、一个后端（8014）、独立库 `neorvion_platform`、三个模块、复用 IAM。

V2 增加：任务租约与复合游标、重建 Trace、评测快照/对比/回归/门禁、风险指纹与告警、独立 Platform Cookie 与 audience。

## 6. 实际操作

1. 用 **Platform 登录页** 登录（`app_context=platform`），不要用 ERP Token。
2. 确认 IAM `platform_role` 为 VIEWER 或 ADMIN。
3. 数据源页手动同步 Copilot / Knowledge。
4. 在 Copilot 问真实销售订单问题，或走 Knowledge 问答。
5. 再同步，打开「AI 运行记录」按 request_id 进 Trace。
6. 评测对象页启动已有数据集；完成后看门禁和归因。
7. 版本对比选 baseline / candidate。
8. 从失败样本建回归案例，确认脱敏后再入库。
9. 安全测试触发权限拒绝或连续失败，看事件是否聚合、告警是否冷却。

## 7. 面试题（结合本仓库）

### 数据采集与可靠性

**Q1 如何保证增量同步不丢、不重复？**  
复合游标 `(updated_at, id)`，成功持久化后再推进；重叠时间窗覆盖同秒和延迟写；目标表 unique + upsert。重复同步只会更新同一行。

**Q2 为什么不能只靠 Redis 保存任务状态？**  
Redis 锁会丢、TTL 会过期、重启会空。`platform_sync_jobs.status` 和 `lease_until` 在 PostgreSQL。Redis 只防并发。

**Q3 相同 updated_at 会怎样？**  
游标带最后一条 ID。下一页条件是 `updated_at > cursor` 或 `updated_at = cursor AND id > last_id`，再加 overlap。

**Q4 多 Worker 如何抢任务？**  
`claim_sync_job` 用 `UPDATE ... WHERE status in (QUEUED, 过期 RUNNING) RETURNING`。抢到才跑。Redis 锁是第二层。

**Q5 源服务不可用怎么办？**  
该流失败，任务可记 PARTIAL；失败流游标不前进；可手动重试。业务系统不依赖 Platform 可用性。

**Q6 删除记录怎么处理？**  
源没有 tombstone 就不猜删除。更新走 upsert。禁止为了「完整」伪造删除事件。

**Q7 游标为什么不能提前推进？**  
提前推进等于承认「这些记录已经安全落库」。若随后写库失败，下次增量会跳过，造成永久空洞。

### AI 可观测性与 Trace

**Q1 Trace 和 Span 的区别？**  
Trace 是一次请求；Span 是步骤。本项目 Span 来自 Agent/Tool/Skill/Model/Retrieval 记录，不是 SDK 自动插桩。

**Q2 如何追踪一次 Agent 完整执行？**  
用 `request_id` 关联 AgentRun、ToolRun、SkillRun、ModelCall、TaskRun，在 Platform 重建树。不要用 ToolRun.trace_id（历史字段实际是 tool_call_id）。

**Q3 日志和 Trace 的区别？**  
日志是离散文本。Trace 有父子、耗时、状态，能画瀑布图。审计日志给合规，Trace 给排障。

**Q4 如何保护 Trace 敏感信息？**  
密钥字段 `[REDACTED]`；邮箱手机脱敏；IO 长度限制；无 `trace:io:read` 时 `strip_io`。不采集隐藏思维链。

**Q5 Platform 和 Agent Harness 的区别？**  
Harness 保证这一次执行可恢复、受 ToolPolicy 约束。Platform 保证很多次、多租户能被看见和治理。交集是 Run ID / request_id。

**Q6 跨服务 Trace 如何传播？**  
优先复用已有 `request_id`。trace_id 不是身份凭证。异步任务用业务 ID 回挂，不把 Platform 变成调用链中间人。

**Q7 为什么不直接上 Langfuse？**  
会重复存储运行记录，要把订单/知识片段送出，还要额外部署。当前规模用重建视图更可控。

### AI 评测与回归治理

**Q1 如何保证两次评测可公平比较？**  
启动时冻结数据集哈希、模型/检索/指标配置。对比前检查兼容性。集合不同只能标 INCOMPATIBLE 或给出匹配子集。

**Q2 如何判断优化是否回归？**  
看新增失败、已修复、持续失败、持续成功。不能只看平均分。

**Q3 如何处理 LLM Judge 不确定性？**  
区分 DETERMINISTIC / LLM_JUDGE / HUMAN。门禁在样本不足时 INCONCLUSIVE。归因证据不足标 UNKNOWN。

**Q4 失败如何归因？**  
Copilot 看 error_code、断言名、权限 403、timeout。Knowledge 看 recall/hit_rate、rerank 失败、引用指标。不够就 UNKNOWN，不编根因。

**Q5 回归案例为什么要人工确认？**  
线上问题可能含客户数据。自动进全局集会扩散敏感信息。

**Q6 质量门禁为什么允许 INCONCLUSIVE？**  
「没跑完」不能当成「通过」。否则 CI 或发布会被空跑放行。

**Q7 评测会不会改生产数据？**  
Copilot 走已有 REPLAY，源服务关闭写工具。Platform 只调度，不自己执行工具。

### AI 安全风控

**Q1 如何设计自动检测和告警去重？**  
规则有窗口和阈值。事件指纹 `type:tenant:entity`。重复更新次数和时间。告警 `cooldown_until`。

**Q2 工具重复调用为什么不能一律判风险？**  
分页、列表刷新是合法循环。规则看同一 Trace、同一工具、短窗口次数，并排除明显列表类名称。

**Q3 Platform 不可用时源服务怎么办？**  
源服务 IAM / Guardrail / ToolPolicy / Approval 继续工作。Agent 不同步调用 Platform。

**Q4 如何从当前架构扩到更大规模？**  
先保留模块边界。事件量表可拆库或上消息队列；查询可上 OLAP。不要先拆三个微服务。

**Q5 `[REDACTED]` 为什么不是泄漏？**  
那是脱敏后的占位。V2 敏感检测不再把占位符当密钥。

**Q6 风险事件如何关联 Trace？**  
事件保存 `trace_id` / `run_id`。详情接口嵌套关联运行与处理历史。

---

# 第二层：核心源码

## 1. 真实调用链

### 登录与授权

1. `apps/platform/src/api/auth-client.ts` 带 `X-App-Context: platform` 登录。
2. IAM `AuthService._issue_tokens` 按 `app_context` 选 audience 和 Cookie。
3. Platform `app/api/deps.py:get_principal` 验 JWT `neorvion-platform`。
4. 回源 `GET /api/v1/internal/platform/identity?user_id&sid&token_version`。
5. `PlatformGrantService.authorize` 查用户、会话、版本。
6. `ScopeService.resolve_tenant_ids` 计算租户范围。空 scope 不是全部。

### 同步

1. 前端 `syncSource` → `DataSyncService.enqueue_sync` 写 `QUEUED`。
2. `schedule_sync` → `claim_sync_job` CAS 租约。
3. 按租户拉流，upsert 事件，成功后 `encode_cursor`。
4. `ObservabilityService.rebuild_tenant` 重建 Trace。
5. `recover_loop` 恢复过期租约。

### 评测

1. `EvaluationHubService` 启动源评测，写入 snapshot。
2. 收集结果时 `attribute_*`。
3. `apply_quality_gate`。
4. `EvalGovernanceService.compare_jobs` / `create_regression_case`。

### 风控

1. Worker 或手动扫描 `SecurityService` 规则。
2. `_fingerprint` + ON CONFLICT 更新次数。
3. 冷却后写 `RiskAlert`。

## 2. 推荐阅读顺序

1. `services/iam/app/services/auth.py` 与 `platform_grants.py`
2. `services/platform/app/api/deps.py`
3. `services/platform/app/services/data_sync.py` 与 `cursors.py`
4. `services/platform/app/tasks/claim.py` / `locks.py` / `worker.py`
5. `services/platform/app/services/observability.py`
6. `services/platform/app/services/eval_governance.py`
7. `services/platform/app/services/security.py`
8. `services/platform/app/core/redaction.py`
9. Copilot / Knowledge `platform_export.py`

## 3. 最值得学习的文件

1. `services/platform/app/services/data_sync.py` — 游标、幂等、部分失败。
2. `services/platform/app/services/observability.py` — 重建与真实采集的边界。
3. `services/platform/app/services/eval_governance.py` — 可比性、归因、门禁。
4. `services/platform/app/services/security.py` — 指纹与冷却。
5. `services/iam/app/services/platform_grants.py` — 平台身份与租户身份分离。

## 4. 数据库要点

- 主键：各大表 `BIGSERIAL`。
- 同步幂等：`(source_service, source_record_id, event_type)`。
- 评测幂等：`eval_jobs.idempotency_key`；案例 `(job_id, source_case_id)`。
- 风险指纹：`fingerprint` + 冷却时间。
- 租户：事件、Trace、评测任务都带 `tenant_id`，查询走授权列表。
- 事务：按租户提交同步，避免一户失败整批回滚却推进游标。
- 保留：`event_retention_days=90`，`trace_retention_days=30`。

```mermaid
erDiagram
  DataSource ||--o{ SyncJob : queues
  SyncJob ||--o{ SyncCursor : advances
  RuntimeEvent }o--|| PlatformTrace : reconstructs
  PlatformTrace ||--o{ PlatformSpan : contains
  EvalTarget ||--o{ EvalJob : runs
  EvalJob ||--o{ EvalCaseResult : scores
  EvalJob ||--o{ EvalComparison : compared
  EvalRegressionCase }o--o| EvalJob : sourced
  SecurityEvent ||--o{ RiskAction : handled
  SecurityEvent ||--o{ RiskAlert : alerts
```

## 5. Redis

见开发说明表。无 Redis 时 `acquire_lock` 返回 True，**必须**依赖数据库 CAS，否则多实例会双跑。这是刻意降级，不是「锁失败就跳过任务」。

## 6. 状态流转

同步 / 评测：`QUEUED → RUNNING → SUCCESS | FAILED | PARTIAL(同步)`。RUNNING 且租约过期可被其他 Worker 回收。

风险：`OPEN → IN_PROGRESS → RESOLVED | FALSE_POSITIVE`。

门禁：`PENDING → PASSED | FAILED | INCONCLUSIVE`。

## 7. 异常处理

- 源 5xx：该流失败，不推进该流游标。
- JWT audience 不对：401/403，ERP Token 进不了 Platform。
- 无敏感权限看 IO：字段变 `[REDACTED_IO]`，不是 500。
- 对比口径不一致：返回不兼容，而不是硬算差值。

---

# 第三层：深入研究

第三层不阻塞 V2 交付。实现时已做最小必要选择，完整优化可后续做。

## 增量同步一致性

`updated_at` 不是 CDC。同时间戳、时钟回拨、延迟提交、历史补录都会造成空洞或重复。复合游标 + overlap + upsert 是 PostgreSQL 可实现的折中。真要精确删除/乱序，需要源 WAL 或事件表。

## Trace 跨服务传播

当前可信边界是源服务写入的 `request_id`。Platform 生成的 span_id 只在重建视图内有效。不要把 Platform span_id 回写进 Copilot 当权威。

## 异步任务与链路

评测 Worker、同步 Worker 与用户请求不在同一进程。关联靠 `source_run_id` / `trace_id`，不是靠线程局部 Context。

## 存储增长

RuntimeEvent 会先膨胀。保留周期和按时间分区是下一步。不要先上 ES。

## 评测误差与可比性

改了题目集合、Judge 提示词或检索 `top_k`，分数不可比。哈希只覆盖能拿到的快照字段；源服务没导出的 Prompt 版本无法假装冻结。

## LLM Judge 局限

同一答案两次 Judge 可能不同。门禁应优先确定性指标；Judge 分数做参考。HUMAN 覆盖才是仲裁。

## 误报与漏报

重复调用规则会误报合法轮询；阈值过高会漏掉异常风暴。指纹去重会把「恢复后又发生」合并或拆开，需看 `recovered_at`。

## 高并发部署

CAS + lease 支持多实例。`_inflight` 只防单进程重复调度。多副本必须靠数据库租约。Redis 锁 token 用 Lua 释放，避免误删别人的锁。

## 自研 vs 开源观测

自研适合数据不出域、复用已有 Run 表。开源适合已经有 OTel 和独立观测团队。本仓库选前者，字段尽量对齐后者，便于以后导出。
