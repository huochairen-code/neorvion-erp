# Neorvion Platform V1 架构、身份认证及业务能力审查

日期：2026-12-17。基于当前本地源码、迁移、配置、测试、V1 开发及学习文档。仅审查，未改业务代码、未执行 Git 写操作。下文路径简写：P=services/platform/app，I=services/iam/app，F=apps/platform/src，E/K/C=services/erp、knowledge、copilot/app（各自服务的 app 目录）。行号对应审查时源码。静态确认不等于生产验收。

## 1. 结论和业务定位

整体方向合理：统一后端、独立 React 前端、独立 PostgreSQL 逻辑库、IAM 统一账户、源服务保留业务和评测引擎。V1 是供应商运营治理后台原型，不应开放普通租户，尚不具备生产级跨租户控制能力。

| 领域 | 已实现的真实能力 | 未完成 |
|---|---|---|
| 数据 | ERP 指标、Knowledge 概览/检索日志、Copilot Agent/Tool/ModelCall 聚合，人工同步、增量 ID 游标、快照 | 更新删除、可靠并发、统一指标口径、清理、完整链路 |
| 评测 | 同步 Knowledge 实验/Copilot 数据集，调用源评测启动接口，收集结果 | 幂等恢复、配置版本冻结贯通、正确状态、真实模型验收 |
| 安全 | Copilot 审计/拒绝记录导入、离线规则、人工处置审计 | 完整分页、规则生效、全面 IAM/其他源事件、实时阻断 |
| 身份 | IAM 全局用户、独立 NONE/VIEWER/ADMIN、后端实时角色检查 | 独立会话凭证、会话撤销检查、租户范围/敏感权限、最小服务授权 |

```mermaid
flowchart TD
 A[供应商员工打开 Platform] --> B[IAM 验证身份]
 B --> C[检查平台授权]
 C -->|无| D[拒绝平台业务访问]
 C -->|有| E[确定允许管理哪些租户]
 E --> F[数据中台 查询或同步指标]
 E --> G[评测中台 调度源服务评测]
 E --> H[安全中台 扫描记录及人工处置]
 F --> I[源服务使用各自租户数据库]
 G --> I
 H --> J[读取源审计及本地事件]
 I --> K[平台库保存摘要和任务结果]
 J --> K
 K --> L[展示运营数据]
```

## 2. 账户 123@qq.com 与身份认证

**不能根据邮箱猜测权限。** 输入密码成功仅表示 IAM 账户认证通过；Platform API 另要求 platform_role=ADMIN 或 VIEWER。用户是全局 IAM User，不是 ERP 专属账户。若新登录完整经过 profile 检查且 /api/v1/me 返回 200，则当时用户具备平台角色；若只是刷新/已有登录态打开布局，则恢复流程不检查角色，不能据此认定真实授权。

三条实际授权来源：

1. services/iam/alembic/versions/20261217_0004_platform_role.py:18-28 新列默认 NONE，并把历史 is_platform_admin=1 的所有用户迁移 ADMIN，与租户角色无关。
2. I/scripts/bootstrap_platform_admin.py:11-48 main：配置邮箱及密码后，如果邮箱已经存在，会提升 is_platform_admin=True、platform_role=ADMIN，甚至重新启用禁用用户；现有用户不验证该配置密码。docker-compose.yml:93 启动时调用脚本。当前本地 IAM .env、根配置未发现该邮箱 bootstrap 设置，历史/部署配置未知。
3. I/services/platform_grants.py:29-60 PlatformGrantService.set_role：由 IAM PlatformAdmin 路由或 Platform 的内部转调进行显式授予。普通注册 I/services/auth.py:45-73 明确 is_platform_admin=False，platform_role 默认 NONE；I/scripts/migrate_from_erp.py:55 亦 False。I/services/tenant.py:50/143/201/271 与 rbac.py:122/295/373 的租户创建、邀请、成员角色管理不写平台角色。未发现租户 OWNER 自动获平台权限的分支。

真实账户 BLOCKED：本机 127.0.0.1:3306 不可连接。请仅在自己的 IAM 数据库执行以下只读 SQL（不输出哈希/Token）：

```sql
USE neorvion_iam;
SELECT id,email,status,platform_role,is_platform_admin,must_change_password,created_at,updated_at,last_login_at
FROM users WHERE email='123@qq.com';
SELECT tm.id,tm.tenant_id,tm.role,tm.status
FROM tenant_members tm JOIN users u ON u.id=tm.user_id WHERE u.email='123@qq.com';
SELECT mr.tenant_id,r.code,r.name FROM member_roles mr
JOIN roles r ON r.id=mr.role_id AND r.tenant_id=mr.tenant_id
JOIN tenant_members tm ON tm.id=mr.member_id AND tm.tenant_id=mr.tenant_id
JOIN users u ON u.id=tm.user_id WHERE u.email='123@qq.com';
SELECT version_num FROM alembic_version;
SELECT s.public_id,s.created_at,s.expires_at,s.revoked_at,s.revoke_reason
FROM auth_sessions s JOIN users u ON u.id=s.user_id WHERE u.email='123@qq.com';
```

ADMIN 且旧标志为真不能唯一分辨迁移/bootstrap/后续授权，需查历史备份和服务启动日志（当前授权审计不完整）。NONE 时请看 Platform /me、/overview HTTP 状态，不要仅凭 IAM /auth/me 200；核对实际连接的 IAM/Platform 版本。

### 2.1 当前源码调用链

```mermaid
flowchart TD
 A[独立登录表单] --> B[通用 IAM auth/login]
 B --> C[一次性挑战解密及 Argon2id]
 C --> D[签发多应用 audience 的 JWT]
 D --> E[通用 Refresh 和 CSRF Cookie]
 E --> F[IAM auth/me 获取平台角色]
 F -->|NONE| G[退出通用会话]
 F -->|ADMIN 或 VIEWER| H[平台界面]
 E --> R[刷新页面 restoreSession]
 R --> S[刷新成功即 authenticated 未查平台角色]
 S --> H
 H --> I[Platform 后端验签和 USER 类型]
 I --> J[IAM 内部 identity 实时查询]
 J -->|无平台角色| K[403]
 J -->|有角色| L[读接口或 ADMIN 写接口]
 L --> M[取所有 ACTIVE 租户并按请求过滤]
```

| 顺序 | 文件/类/方法 | 输入、处理、输出及下一步 |
|---|---|---|
| 1 | F/pages/LoginPage.tsx:18-32 onFinish、F/api/auth.ts:7-23 loginAccount/fetchIamProfile | 邮箱密码→encryptAuthPassword→IAM /auth/login，Access 存 Zustand→IAM /auth/me 读取角色→导航或登出 |
| 2 | I/api/v1/auth.py:117-138 login→I/services/auth.py:75-104 AuthService.login | email/encrypted_password/challenge/key_id→解锁、UserRepository.get_by_email、Argon2id、ACTIVE→_issue_tokens |
| 3 | I/services/auth.py:232-287 _issue_tokens、I/core/security.py:43-65、I/core/jwt_keys.py:34-41 | user_id/token version/sid→RS256；auth_sessions 持久化 refresh jti hash、CSRF hash、family；返回 access，auth.py:19-65 写 cookie |
| 4 | I/api/deps.py:54-83 get_current_user→AuthService.get_profile:199 | IAM /me 验 JWT、sid、Redis token version、账号状态和强制改密→UserOut |
| 5 | F/api/client.ts:25-85 createSessionRefresh/restoreSession | 通用 refresh→access，401 适配器自动重试；不检查平台会话上下文 |
| 6 | P/api/deps.py:28-51 get_principal→P/core/iam.py:19-26 jwt_verifier | Bearer→共享 JwtVerifier 验签、issuer/aud/exp/type→拒绝非 USER→ScopeService.identity |
| 7 | P/services/scope.py:34-36→P/clients/http.py:14-20/54-89 SourceClient._request→I/api/v1/internal.py:174-186 platform_identity→I/services/platform_grants.py:16-20 identity | user_id→X-Internal-Key→数据库 User→ACTIVE 和 ADMIN/VIEWER→PlatformPrincipal |
| 8 | P/api/deps.py:57-80 require_admin/get_tenant_scope→P/services/scope.py:13-32 resolve_tenant_ids | principal、可选 tenant_id→IAM 全部 ACTIVE 租户→requested 只能缩小列表→scope.ids 给查询服务 |

JWT issuer=neorvion-iam，Platform audience=neorvion-platform；I/core/config.py:27-28 与 jwt_keys.py:34-41 给**所有通用用户**签发 IAM/ERP/Knowledge/Copilot/Platform 多 audience JWT。因此 ERP 登录 token 若有平台角色可直接访问 Platform；真正 ERP-only audience 会被拒。Platform 登录所得通用 token 也可尝试业务 API，业务仍要求成员权限。默认 Access 30 分钟、Refresh 7 天。无专属 app_context/scope/session family。相同 IAM hostname 时 Cookie 不按端口隔离，neorvion_refresh(/api/v1/auth) 与 neorvion_csrf(/) 通用，两个应用刷新/登出/切身份可能互相影响。

角色撤销后下一请求实时回源，立即拒绝；但 P/get_principal 不验证 sid revoked/token_version/must_change_password，旧 Access 注销后仍可能有效至 exp；已有任务和前端缓存也不随撤销自动清除。IAM 不可用则调用失败 503，未发现绕过。平台身份与租户身份不是同一概念；数据 tenant_id 指归属，非操作者身份。

### 2.2 建议架构

```mermaid
flowchart TD
 A[独立平台入口] --> B[IAM 验证统一账户]
 B --> C[核对平台授权及必要 MFA]
 C -->|无| D[403 不创建平台会话]
 C -->|有| E[创建 PLATFORM 独立会话和 Refresh family]
 E --> F[仅 Platform audience 的 Access]
 F --> G[后端检验签名和会话当前状态]
 G --> H[查权限和租户授权集合]
 H --> I[操作权与敏感数据权限分别校验]
 I --> J[仅对授权租户查询或派发任务]
 J --> K[IAM 短效最小权限 Service Token]
 K --> L[源服务验证 scope audience tenant resource]
 L --> M[绑定租户 Session 并审计]
```

不要再建密码表：复用 IAM users，生产建议为供应商工作人员专门创建 IAM 账户（可以不属于任何租户），个人开发可同一 User 明确获得两种身份。IAM 增 app_context 专属登录/刷新登出、cookie 名/path、AuthSession context；共享 issuer/JWKS/password/challenge。角色/会话撤销实时核验。平台角色候选 OWNER 管授权，ADMIN 管运营，OPERATOR 同步/评测/处置，AUDITOR 审计，VIEWER 脱敏指标；不机械创建五种，可先 ADMIN/VIEWER 加权限码 platform:access、data:read、data:sync、eval:run、eval:sensitive:read、risk:manage、audit:read、grant:manage。平台 grant 包含 ALL_ACTIVE 或 EXPLICIT_IDS，默认无权；空列表不是全部。只在 IAM 中管理平台 grant，租户 RBAC 不可写；独立敏感权限、actor/old/new/reason 审计、最后 OWNER 防并发撤销，一次性显式 bootstrap 不静默提升已有账户。

复用 I/services/service_identities.py:140-162 ServiceIdentityService.authorize_claims/require_resources（现有 allowed_audiences/scopes/tenant_ids/resources），不重复建 Service Token 签发机制。平台请求必须经源服务验证再绑定租户数据库，不能仅认共享 X-Internal-Key。

## 3. 身份与数据库设计

IAM 真实表来自 I/models/{user,tenant,rbac,session,service_identity,authz}.py：

```mermaid
erDiagram
 USERS ||--o{ TENANT_MEMBERS : user_id
 TENANTS ||--o{ TENANT_MEMBERS : tenant_id
 USERS ||--o{ AUTH_SESSIONS : user_id
 USERS ||--o{ TENANTS : owner
 TENANTS ||--o{ ROLES : tenant_id
 TENANT_MEMBERS ||--o{ MEMBER_ROLES : composite_fk
 ROLES ||--o{ MEMBER_ROLES : composite_fk
 ROLES ||--o{ ROLE_PERMISSIONS : composite_fk
 PERMISSIONS ||--o{ ROLE_PERMISSIONS : permission_id
 USERS ||--o{ SERVICE_IDENTITIES : created_by
 USERS {
   bigint id PK
   string email UK
   string status
   boolean is_platform_admin
   string platform_role
 }
 TENANT_MEMBERS {
   bigint id PK
   bigint tenant_id FK
   bigint user_id FK
   string role
 }
 ROLES {
   bigint id PK
   bigint tenant_id FK
   string code
 }
 AUTH_SESSIONS {
   bigint id PK
   string public_id UK
   bigint user_id FK
   string family_id
   datetime revoked_at
 }
 SERVICE_IDENTITIES {
   bigint id PK
   json tenant_ids
   json allowed_audiences
   json allowed_scopes
 }
```

tenant_members UNIQUE(tenant_id,user_id)，roles UNIQUE(tenant_id,code)，member_roles、role_permissions 使用复合 tenant FK。users.platform_role 是单值列，未见独立平台授权表或范围；authz_revisions、authz_outbox 属于现有租户失效机制，不代表平台 session。后续确需细粒度时在 IAM 新增 platform_grant、grant_tenant 与 platform_role/permission 关系（小规模也可 enum+grant），不要与租户 roles 混用。

Platform 独立 PostgreSQL 逻辑库，P/models/{data,evaluation,security}.py 定义 12 业务表，另有 platform_alembic_version。跨服务 user/tenant/source ID 是逻辑引用，不直接 FK 联其他数据库。下图为物理关联：

```mermaid
erDiagram
 PLATFORM_EVAL_TARGETS ||--o{ PLATFORM_EVAL_JOBS : target_id_RESTRICT
 PLATFORM_EVAL_JOBS ||--o{ PLATFORM_EVAL_CASE_RESULTS : job_id_CASCADE
 PLATFORM_SECURITY_EVENTS ||--o{ PLATFORM_RISK_ACTIONS : event_id_CASCADE
 PLATFORM_DATA_SOURCES { bigint id PK }
 PLATFORM_SYNC_CURSORS { bigint id PK }
 PLATFORM_SYNC_JOBS { bigint id PK }
 PLATFORM_METRIC_SNAPSHOTS { bigint id PK }
 PLATFORM_RUNTIME_EVENTS { bigint id PK }
 PLATFORM_RISK_RULES { bigint id PK }
 PLATFORM_AUDIT_LOGS { bigint id PK }
```

| 表（platform_ 前缀；均 bigint id PK） | 核心字段、约束/索引和生命周期 |
|---|---|
| data_sources | service_code UNIQUE，base_url/status/last_sync_at，启动种子增改 |
| sync_cursors | UNIQUE(source_service,tenant_id,stream_name)，cursor_value 最近来源 ID；页 flush，最终事务 commit |
| sync_jobs | idempotency_key UNIQUE、created_at 索引，tenant_ids JSONB、actor、stats/status CHECK；QUEUED→RUNNING→SUCCESS/PARTIAL/FAILED，无取消 |
| metric_snapshots | UNIQUE(source,tenant,metric_key,window_start,window_end)，source/tenant/captured_at 索引，Numeric(24,6)、currency/unit/availability；同步保存，查询最新 |
| runtime_events | UNIQUE(source_service,source_record_id,event_type)，tenant/time、run/trace 索引；insert ignore，payload JSONB；无更新删除 |
| eval_targets | source/tenant/type/dataset/experiment UNIQUE，RAG/AGENT CHECK，sync upsert，无消失归档 |
| eval_jobs | target_id FK RESTRICT、tenant/source/dataset/version/run/actor、key UNIQUE、status/created 索引及状态 CHECK；创建/启动/收集，无本地 cancel |
| eval_case_results | job_id CASCADE FK、(job_id,source_case_id) UNIQUE、job/status 索引；expected/actual/metrics/judge_type 收集 upsert |
| risk_rules | code UNIQUE、enabled/severity/threshold/source_services/tenant_scope/detection_status CHECK；启动种子、管理员修改 |
| security_events | UNIQUE(source_service,source_event_id)，status/time 和 tenant/time 索引，状态 CHECK、trace/rule/payload；扫描 insert ignore、处置更新 |
| risk_actions | event_id FK CASCADE，event/time 索引；每次人工操作追加 |
| audit_logs | created_at 索引、actor/action/target/tenant_scope/detail；安排同步/评测、规则/事件更新追加 |

没有明显无意义表；eval_jobs 冗余 tenant/target 信息是执行快照，但建议复合 tenant FK 防误配。来源唯一键需视源 ID 是否全局唯一补 tenant_id；当前自增全局 ID 的流可避免部分冲突。retention 参数无实际清理。迁移 services/platform/alembic/versions/20261217_0001_init_platform.py:19-26 调当前 Base.metadata.create_all/drop_all，使历史迁移可能随模型演变；应冻结 DDL。P/db/session.py async pool 5+5、statement timeout 8s。独立库与账号配置存在；真实迁移及 DB grant 未验证。

## 4. Redis 真实使用

| Key | 类型及 value | TTL | 使用 |
|---|---|---|---|
| platform:lock:sync:12 | STRING 随机 uuid hex | 默认 300s | run_job SET NX EX；结束 GET 比较 DEL |
| platform:lock:eval:9 | STRING 同上 | 300s | execute_job 同上 |
| platform:jobs:v1 | LIST，enqueue(payload:str) | 无 | 仅定义 LPUSH helper，未发现调用/消费者，不是实际队列 |

P/core/config.py:51-64、P/tasks/locks.py:25-63、P/tasks/worker.py:17-98。真实调度 asyncio.create_task + 本进程 _inflight，PostgreSQL 持久化 QUEUED/RUNNING，recover_loop 每 max(10,3*10)=30 秒重新调度。Redis 不可用 acquire_lock 返回 True；并未实现数据库 CAS。锁 TTL 无续租、GET+DEL 非原子；按 job 而不是 source/tenant/stream，不同 job 仍冲突。Redis 不存业务结果/租户缓存，安全扫描不使用 Redis 锁。建议先 PG claim/lease/heartbeat/fencing、流分区锁、稳定幂等和有限重试，而非增加 Redis 集群或新队列。

## 5. 三个中台真实调用链、流程与操作

### 5.1 数据中台：业务指标中心 + 轻量数据集成/AI 可观测性

```mermaid
flowchart TD
 A[管理员选择数据源和租户] --> B[保存 QUEUED 同步任务]
 B --> C[后台领取并标 RUNNING]
 C --> D[逐租户读源真实指标]
 D --> E[按 ID 分页拉取运行事件]
 E --> F[保存指标事件及游标]
 F --> G[任务成功 部分成功或失败]
 G --> H[页面查询统计及运行记录]
```

| 实际路径/方法 | 输入、处理、输出及下一步 |
|---|---|
| F/pages/data/DataHubPage.tsx:61-98→F/api/platform.ts:30-47 syncSource/getMetrics/getEvents | code、filter tenant_id→POST /data/sources/{code}/sync |
| P/api/v1/data.py:85-96 trigger_sync→P/services/data_sync.py:52-81 DataSyncService.enqueue_sync | AdminPrincipal/scope.ids→SyncJob+审计同事务 commit→worker.schedule_sync(job.id) |
| P/tasks/worker.py:27-39/57-62→DataSyncService.run_job:83-144 | job_id→Redis lock、RUNNING commit→逐租户 _sync_tenant |
| P/services/data_sync.py:152-174→P/clients/http.py:54-89 | tenant_id→source metrics、agent-runs/tool-runs/retrieval-logs |
| E/api/v1/platform_export.py:39-90 export_metrics→E/services/analytics.py:570-583 AnalyticsService.overview | X-Internal-Key、X-Tenant-ID→绑定 tenant session→销售/售后/库存聚合 |
| K/api/v1/platform_export.py:88-141 export_metrics/export_retrieval_logs | tenant/days/cursor/limit→DocumentService.overview、UsageStatsService.overview、RetrievalLog tenant/id 条件→真实指标和日志分页 |
| C/api/v1/platform_export.py:86-258 export_metrics/export_agent_runs/export_tool_runs | tenant/days/cursor/limit→AgentRun、ToolRun、ModelCall 聚合与分页 |
| P/services/data_sync.py:176-275 _upsert_metrics/_pull_events | source payload→upsert/ignore、游标 flush→run_job 汇总 commit |
| P/api/v1/data.py:117-189→P/services/metrics.py:14-100 MetricsQueryService.latest_by_service/overview/list_events | scope.ids/filter/page→tenant IN、最新指标或事件分页→UI |

真实数据接口，不是 Mock（真实联调未执行）。不直接读取源数据库，保留来源租户 Session。当前 ERP AnalyticsService._sales_currency(:75-101) 对同租户多币种要求指定货币，但 export 不传 currency，会 422 而非合并。Copilot export_metrics 对 estimated_cost SUM 并 MAX(currency/pricing_version)，可能混币；cost_basis 存 source_payload 但 MetricOut 未返回。Platform overview 跨租户 ratio 实际保留首租户，ms 不该平均租户 P95；Platform 自己写 now-7d 窗口，源服务默认周期可能不同，库存又是时点数据。缺指标标 UNAVAILABLE 是优点，不应展示成 0。

不是 CDC：ID>cursor 只能拉新行，RUNNING Run 后续成功不会更新，删除无 tombstone。源 run_id/trace_id 存在不同语义（message_id、tool_call_id），不是完整链路 ID。page 与 cursor 在同事务 flush，最终 commit，崩溃通常整批回滚，不是逐页 durable。SQL 错误 catch 后无 rollback/savepoint，后续及最终 commit 可能失败，HTTP 失败前写入可能随最后 commit 保留。多 job/多实例竞争游标，无真正 CAS、无自动定时同步、retention 未实现。

验证指南（隔离源/测试库）：ADMIN 登录 /data/sources，POST /api/v1/data/sources/erp/sync?tenant_id=A，返回 QUEUED，GET /data/sync-jobs 检查 job 完成。DB 应一条 job、DATA_SYNC_REQUESTED audit、metric snapshot；Redis 有临时 sync 锁随后删除。对 Knowledge/Copilot 查看 cursor、event，再重复同步同一事件验证唯一约束；RUNNING 更新后应重新采集（当前不保证）；源不可用观察 FAILED/PARTIAL。无 SSE，通过 job 状态、request_id 和源 run/trace 验证。

### 5.2 评测中台：不是只同步历史结果

```mermaid
flowchart TD
 A[同步现有实验或数据集] --> B[选择评测对象]
 B --> C[平台保存评测任务]
 C --> D[调用源服务启动评测]
 D --> E[源服务按冻结数据集和配置运行]
 E --> F[平台关联源 run_id]
 F --> G[查询状态指标和样本]
 G --> H[展示失败及来源]
```

| 实际路径/类/方法 | 输入→处理→输出与下一步 |
|---|---|
| F/pages/eval/EvalHubPage.tsx:35-52→F/api/platform.ts:54-65 | tenant filter、target_id、REPLAY、ui timestamp key→POST /eval/targets/sync 或 /eval/jobs |
| P/api/v1/evaluation.py:87-122→P/services/evaluation.py:26-32/80-125 EvaluationHubService.sync_targets/create_job | scope.ids→K experiment/C dataset 第1页→upsert target→校验 target tenant，QUEUED job+audit→schedule_eval |
| P/tasks/worker.py:42-70→P/services/evaluation.py:127-167 execute_job/collect_job | job_id→RUNNING commit→_start_knowledge/_start_copilot→collect_job |
| P/services/evaluation.py:235-245→K/api/v1/platform_export.py:170-181 start_experiment_run→K/services/evaluation_run.py EvaluationRunService.start→K/api/v1/evaluation.py:60 _schedule_eval_run | experiment_id/tenant/actor→创建源 run、冻结 config/dataset snapshot→源调度→RunOut.id |
| P/services/evaluation.py:247-279→C/api/v1/platform_export.py:356-376→C/services/evaluations.py:256-347 AgentEvaluationService.create_run→enqueue_evaluation | dataset version/mode SINGLE/REPLAY/key→数据 hash、配置、模型和 case runs；safety_write_tools=False→源队列 |
| P/services/evaluation.py:281-378 _collect_knowledge/_collect_copilot→K export_run/results、C export_evaluation_run/metrics | tenant+source_run_id→源 status/metrics/cases→upsert case、更新本地 job，commit |
| P/api/v1/evaluation.py:144-166 job_detail→get_job/list_case_results | job_id+scope→校验租户，已知 run 则 collect（GET 会写库）→job/cases/failed_cases→F detail 每4s轮询 |

真实发起执行，但平台不重造评测引擎；Copilot 默认 REPLAY，其余 LIVE 受 feature flag 控制，END_TO_END 在源 create_run:272-283 明确拒绝；硬设 safety_write_tools=False，不能仅凭配置保证所有副作用。源 Knowledge 冻结配置，平台却不完整保存，source_dataset_version_id 在 Knowledge 启动被忽略，Copilot version/id 混用且指定版本找不到 fallback 最后一个。只取前100对象，不处理删除。

重大问题：recover_loop 对 RUNNING 重新执行 execute_job，每次调用 _start；Knowledge 无源幂等键可能重复创建 Run。Copilot create_run 有 tenant/user/key 幂等，但仍 enqueue；source_run_id 仅 flush，collect 才 commit，响应丢失/崩溃需源幂等与 reconciliation。平台全局 idempotency_key 查 existing 未核验原 job tenant/target/config/actor；并发冲突没处理。execution_kind str 无枚举/预算、target 状态校验。PAUSED/PARTIAL_FAILED 等可能错误映射 RUNNING；Knowledge result_status 是执行结果，不等于评测质量，judge_type 固定 DETERMINISTIC 即使人工/LLM，Pending 可能标失败；Copilot _judge_type 有区分但未完成/跳过/断言失败可能错误标 PASSED。RAG 与 Agent metrics 原 JSON 分开保存，未强行混合；样本文本是敏感数据。

验证指南：专用测试数据集先 freeze，管理员同步 /eval/targets/sync，POST /eval/jobs {target_id,execution_kind:REPLAY,idempotency_key:稳定请求标识}；GET /eval/jobs/{id}，核对 platform job/cases/audit、源 run/version/config、Redis 临时 eval 锁。重复相同 key、源运行未结束、网络超时、进程恢复时应只有一个源 Run（当前未保证）；不在真实业务租户调危险工具，真实模型/worker BLOCKED。无本地取消/暂停恢复 API。

### 5.3 安全风控：离线治理和人工事件处置

| 实际路径/类/方法 | 输入→处理→结果与下一步 |
|---|---|
| F/pages/security/SecurityHubPage.tsx:22-41→F/api/platform.ts:78-105 scanSecurity/handleSecurityEvent | tenant filter→POST /security/scan；处置传 action/comment |
| P/api/v1/security.py:93-98→P/services/security.py:209-240 SecurityHubService.ingest_and_detect/_ingest_copilot | ADMIN+scope.ids→GET Copilot security-events(cursor=0,limit=200)→_upsert_event |
| C/api/v1/platform_export.py:261-343 export_security_events | tenant/cursor/limit→AIGovernanceAudit、ToolRun 拒绝码→源 metadata |
| P/services/security.py:242-379 _run_rules/detectors | 已同步 RuntimeEvent/MetricSnapshot、enabled/rule scope→计数、阈值或脱敏标记→_upsert_event:381-415 ON CONFLICT DO NOTHING→commit |
| P/api/v1/security.py:101-142→SecurityHubService.list_events/get_event/handle_event:134-207 | scope/filter/id/action→tenant 检查、状态更新、RiskAction+AuditService.write 同事务 commit |
| P/api/v1/security.py:147-184→SecurityHubService.patch_rule:102-132 | ADMIN 修改 enabled/severity/threshold，拒启 RESERVED，审计；audit 查询全局 |

| 规则 | 实际执行 |
|---|---|
| HIGH_TOOL_CALL_RATE | 最近10分钟40次工具调用；滚动分钟事件ID可能持续告警 |
| CONSECUTIVE_FAILURES | 最近5个 AgentRun snapshot 均 FAILED/TIMED_OUT，可能是旧快照 |
| PERMISSION_DENIED | 源 audit/tool 拒绝直接导入，规则 enabled/严重级未联动 |
| TOKEN_BUDGET_EXCEEDED | 最新 input_tokens snapshot 200000；不是实时预算 |
| BASIC_SECRET_LEAK | 最近50条 payload 中找 [REDACTED]，只是脱敏标记，不证明秘密泄漏 |
| PROMPT_INJECTION/CROSS_TENANT_ACCESS | RESERVED 默认禁用，不是实际检测或实时阻断 |

IAM/RBAC、ToolPolicy、Approval、Guardrail 仍由源服务执行。平台消费部分审计，不替代在线安全策略。源端无发现反向依赖 Platform 的正常业务路径，因此平台不可用理论上不阻断业务，实际停机未验证。安全扫描手动同步 HTTP，租户串行、源异常可能整事务回滚；永远拉首200审计/拒绝记录，源 audits/tool 两个 ID 流共用 max cursor 也不安全；source_services 未完整用于规则过滤，阈值 JSON 无类型/正数检查，事件任意状态转移、无并发控制。RiskAction 存但没有独立历史接口。审计全局 Principal 可读。

验证指南：隔离测试记录/合法已有拒绝审计，先同步 Copilot 再 POST /security/scan?tenant_id=A；查 security_events 同 source ID 重扫不增加，POST /security/events/{id}/handle {action:RESOLVE,comment:测试}→RESOLVED、一条 RiskAction+audit。VIEWER 403、不属于选定范围事件 404、阈值非法应 4xx（当前不保证）。扫描不使用 Redis；不主动触发真实危险工具。

## 6. 跨租户入口逐项核验

| /api/v1 路由 | 约束/缺口 |
|---|---|
| me/tenants | Principal；tenants 取 ACTIVE；无个人范围授权 |
| overview、data/overview、metrics、events | TenantScopeDep→tenant_id.in_(scope.ids)，统计/列表过滤；overview 另读全局 sources/rules |
| data/sources、sync-jobs | Principal 全局读取，包含 tenant_ids/error/stats；sync POST ADMIN+scope |
| eval/overview、targets、jobs | scope.ids；sync/create ADMIN，检查目标 tenant，但 existing key 返回无绑定 |
| eval/jobs/{id}/cases | 先 get_job 检查 job.tenant_id，后查 case；GET 会写库 |
| security/overview、events、detail、handle | 列表/count tenant IN，详情 get+tenant check，handle ADMIN |
| security/rules、audit | 全局规则/日志；规则 patch ADMIN；audit 无 tenant scope |
| admin/users、role、tenants | users/role ADMIN；admin/tenants 普通 Principal 所有租户含禁用；无细分权限 |
| 源 export/internal | X-Internal-Key + 正整数 X-Tenant-ID；保留 tenant session/repo 过滤，但未查 service identity、权限/授权租户；IAM identity/users/grants 同 key-only |
| 导出 | Platform 当前无文件导出 API；内部 export 是取数/评测启动 |
| 后台 | 已保存 tenant_ids 或 job.tenant_id，未重新检查 actor、禁用租户或授权 |
| 缓存 | 无后端租户数据缓存；前端 QueryClient 多数 key 带 tenantId 不带 user/session，登出不清 |

没有发现普通 NONE 用户改 URL/tenant_id 即绕过 Principal 的路径；ADMIN/VIEWER 被定义为拥有全部 ACTIVE 租户，筛选不是个人授权。**真实边界缺陷**：P/clients/http.py:14-20 使用同共享密钥，E/K/C platform_export 的 key+tenant 校验不能证明调用者就是平台；_export_context owner=True，Copilot 甚至全 PermissionCode+is_platform_admin=True。IAM grant 也只凭 key。nginx/nginx.conf:85-91 转发 /api/v1/internal/ 到 IAM，compose 映射端口；外部可达、密钥泄露未验证，不能说已发生泄漏。严禁取消源租户隔离；优先改独立服务身份与最小授权。

## 7. 目录与工程

```text
apps/platform/
  index.html package.json vite.config.ts README.md
  src/
    App.tsx main.tsx
    api/{auth,auth-client,client,http,platform}.ts
    layouts/PlatformLayout.tsx lib/password.ts
    pages/LoginPage.tsx OverviewPage.tsx
    pages/admin/AdminPage.tsx
    pages/data/DataHubPage.tsx
    pages/eval/EvalHubPage.tsx
    pages/security/SecurityHubPage.tsx
    stores/{auth-store,filter-store}.ts
services/platform/
  Dockerfile pyproject.toml alembic.ini README.md
  alembic/env.py versions/20261217_0001_init_platform.py
  app/
    main.py __main__.py
    api/deps.py v1/{router,health,me,overview,admin,data,evaluation,security}.py
    clients/{__init__,http}.py
    core/{config,context,iam,exceptions,event_loop,logging,redaction,request_id}.py
    db/{base,session}.py
    models/{data,evaluation,security}.py
    schemas/{auth,common}.py
    services/{audit,bootstrap,data_sync,evaluation,metrics,scope,security}.py
    tasks/{locks,worker}.py
  tests/{test_metrics_and_eval,test_redaction_and_rules}.py
services/iam/
  app/api/v1/{auth,internal,platform_grants,service_identities}.py
  app/api/deps.py
  app/models/{user,tenant,rbac,session,service_identity,authz}.py
  app/services/{auth,platform_grants,session,snapshots,tenant,rbac,service_identities}.py
  app/scripts/{bootstrap_platform_admin,seed_permissions,migrate_from_erp}.py
  app/core/{config,security,jwt_keys,token_store}.py
  alembic/versions/20261217_0004_platform_role.py
  tests/test_platform_grants.py
docs/platform/
  v1-development-summary.md v1-learning-guide.md v1-architecture-review.md
packages/
  shared/src/auth/{session,request,fetch}.ts
  shared/src/types/{auth,platform}.ts
  python/neorvion_security/neorvion_security/{jwt,authority,tenant,snapshot}.py
  python/neorvion_db/neorvion_db/{sessions,async_support,registry}.py
  theme/src/...
services/{erp,knowledge,copilot}/app/api/v1/platform_export.py
```

技术层结构是 Monorepo 原有规范，models/services/router 已按领域分开。security 423行/evaluation 395行/data_sync 341行，暂可维护；app import 成功，无发现阻断启动的循环进口（未全仓依赖图穷举）。overview 合理组合；共享 client/scope/audit/worker。源导出重复 key 校验/tenant parse/context，应该复用既有 ServiceIdentity 机制，不重复造评测/ERP 报表引擎。F/api/platform.ts 和领域页面随体量扩大自然拆分。独立 BrowserRouter/Vite8020、后端8014、Dockerfile/compose、无 Wujie Shell 与 ERP 当前租户状态；独立生产反代、SPA fallback/域名 HTTPS 验收未完成。建议不为目录名重构。扩展时渐进改 app/modules/{data,evaluation,security}/{router,schemas,service,repository,models}，公共 core/clients/tasks/db 保留；前端 features/{data,eval,security,admin}。小项目技术层统一，大项目领域聚合便于查找。

UI 真实 API 接入，Overview 有 error 状态，但多页仅 loading/空列表；API 分页但 UI 多数固定第1页，只有 eval detail 4秒轮询。同步成功提示仅排队，不能当完成；目前不是完整图表/导出。Guard 仅 authenticated，VIEWER 可直接导航 admin route（后端拒绝）；403 时应拒绝页而不是空布局，登出/切身份清缓存。

## 8. 问题评级与修改范围

P0 是严重边界/潜在泄漏需立即解决，未表示已经发生事故；以下“静态确认”指代码可追踪，实际复现需隔离环境。P1 关键可靠性及架构，P2 维护性/异常，P3 后续优化。相关执行流程见第2、5、6节。

| ID | 实际位置/方法 | 根本原因、影响及验证状态 | 推荐修复、范围和时机 |
|---|---|---|---|
| A1 P0 条件性 | I/api/v1/internal.py:168-242 _require_internal_key/platform_set_grant；P/clients/http.py:14-20 SourceClient；E/K/C/api/v1/platform_export.py:19-63/28-78/30-76 | key-only→任意租户导出、启动评测、IAM 改平台角色；actor=None，伪 owner context。拿到通用 key 的其他服务可代平台，静态确认；公网/密钥泄漏未测 | **立即** IAM 现有 ServiceIdentity scope/aud/tenant/resource、读与 eval 分权，grant 验 actor/权限；内网限制和轮换；改 IAM、三源 export、P client、部署 |
| A2 P0 条件性 | F/App.tsx:24-55 Guard/restore；F/api/client.ts:25-63 expireSession；F/layouts/PlatformLayout.tsx:53-54/97-100 | 旧用户 QueryClient 数据未清，key 无身份；新/恢复普通 IAM 会话能渲染布局，敏感缓存可能短暂出现。静态确认，浏览器复现 BLOCKED | **立即** 清 query cache/filter、取消旧请求，session-aware key，实际 Platform /me 成功才渲染；前端 app/auth/layout/pages |
| A3 P1，高敏感接口按 P0 门槛 | P/api/deps.py:28-51 get_principal vs I/api/deps.py:54-83 get_current_user | 只查签名和当前 role/status，未查 sid/token_version/must_change_password；注销后 Access 仍可能有效。模拟 sid 未校验得到200 | **立即** IAM platform authorize 核验实际会话/版本/context/password，fail closed；P deps+IAM |
| A4 P1 | I/core/config.py:27-50，jwt_keys.py:34-41，I/services/auth.py:232-287 _issue_tokens；F/api/auth-client.ts:15-22 与 client.ts:25-63 | 多 audience 和共用 Refresh/CSRF；两应用互相影响；模拟多 aud+role 200，ERP-only 401 | **立即** 独立 app_context/aud/session family/cookie 刷新，IAM auth/session/schema 与 ERP/P 客户端 |
| A5 P1 | I/models/user.py:50-60；P/services/scope.py:13-32 resolve_tenant_ids；P/api/v1/admin.py:30-32 | 两角色均全 ACTIVE 租户，不能指定范围；VIEWER可读敏感评测与审计，无最小权限。模拟第二 ACTIVE tenant 200 | 产品开放前增 platform grant/scope 与权限码，专门 sensitive read；所有 scope/meta/detail |
| A6 P1 | I/scripts/bootstrap_platform_admin.py:19-48 main；I/services/platform_grants.py:42-60 set_role；P/api/v1/admin.py:19-27 | 静默提升已存在账户、重新启用禁用账户；最后 admin count→更新无锁，授予无完整审计；真实123来源未查 | **立即**核对真实角色；显式一次性 bootstrap，防最后 owner 并发，actor/old/new 审计；IAM+P admin |
| A7 P1（未来部分范围账号 P0） | P/services/evaluation.py:95-125 create_job | existing 全局 key 查到后直接返回，未校验 tenant/target/actor/config；不同范围会返回原 job 摘要；并发 key 可能500。静态确认 | **立即** 幂等绑定请求归属及 hash/唯一约束、并发冲突后检查范围；P service/model/API/migration |
| A8 P1 | P/services/evaluation.py:127-167/235-279 execute_job/_start；P/tasks/worker.py:73-98 | 每次 RUNNING 恢复重新启动源；source_run_id flush 未持久，Knowledge 无 key；可能重复评测和 Token，实际计数未测 | **立即** source idempotency+correlation、启动与 collect 分离、超时 reconcile、run_id 持久化；P/K/C |
| A9 P1 | P/tasks/locks.py:25-43 acquire/release；worker.py:17-98；data_sync.py:91-103 run_job；evaluation.py:128-139 execute_job | Redis 不可用放行、无 DB CAS、TTL 无续租、GET+DEL 非原子、不同 job 同流竞争。静态确认 | PG 原子 claim+lease/fencing，source/tenant/stream 串行；原子 unlock、限制并发；P tasks/services/models |
| A10 P1 | P/services/data_sync.py:111-140/218-275 run_job/_pull_events | 整事务跨租户且 SQL 异常不 rollback，游标仅 flush；ID-only ignore 导致更新/删除丢失；并发可回退。静态确认 | 每租户/页事务、游标与 upsert 原子，updated_at+id/tombstone 或终态补拉、防不前进；P与源 export |
| A11 P1 | C/api/v1/platform_export.py:134-166 export_metrics；P/services/metrics.py:14-59 overview；data_sync.py:152-157/278-340 | 成本 SUM/MAX currency 可能混币；ratio保留首租户，时间窗不一致/ERP混币422，估算依据未展示，误导运营 | 分币种/时间窗、weighted counts、availability/Decimal、cost_basis DTO；P、ERP/Copilot、UI |
| A12 P1 | P/services/evaluation.py:169-233/235-279/281-378 _sync/_start/_collect | 首100、删除不归档、版本混 id/号、指定版本 fallback、PAUSED等映射 RUNNING、PENDING/SKIPPED/质量与 judge 分类错误 | 显式版本/hash/config、分页归档、状态映射和质量维度；P/K/C contract |
| A13 P1 | P/services/security.py:209-260 ingest/_run_rules；C/api/v1/platform_export.py:261-343 export_security_events | 首200永久重复，双流 cursor 不安全，规则 PERMISSION_DENIED enabled 不生效；异常整批回滚。静态确认 | 分流游标、稳定事件 ID、采集与告警分离、逐源扩展 IAM 审计；P/C |
| A14 P1 | P/services/evaluation.py:306-320/361-365；P/core/redaction.py:8-55 redact；data_sync.py:118-120；security.py:189-195 | expected/actual/retrieved、raw error/comment、PII 不一定被正则覆盖，token 子串也会误删正常指标，VIEWER可读；真实私密数据未检测 | **立即**源头 allowlist/最少保存、字段脱敏、错误码、原文留源并细权限；P/source DTO/UI |
| A15 P1 | P/services/scope.py:13-32；data_sync.py:111-114；evaluation.py:127-147 | 后台只用创建时历史 actor/tenant_ids，不复查撤销或禁用 | 执行时按平台授权策略校验、停止未执行部分、审计；P worker+IAM |
| A16 P2 | P/services/security.py:102-132/171-207/262-379 patch_rule/handle_event/detectors | 阈值非 typed、状态任意回退、同异常滚动分钟多告警、并发最后写胜 | 枚举/正阈值、固定 incident key、状态转换 CAS、动作历史；P security |
| A17 P2 | P/core/config.py:61-63；data_sync.py:186-214；P/models/data.py:94-100 | retention 未实现、now 微秒造成每次新 snapshot，查询历史膨胀 | 保留/清理归档、明确快照粒度，按需要索引；P/tasks/db |
| A18 P2 | P/api/v1/security.py:170-190 audit_logs；data_sync.py:36-50 list_jobs；admin.py:30-32 | 全局 metadata 列表无 scope，当前 ALL 可用，未来 EXPLICIT 将泄漏 | 随 A5 引入授权化全局元数据/tenant query、完整授予审计 |
| A19 P2 | F/pages/data/DataHubPage.tsx:63/110/169；eval/EvalHubPage.tsx:36/47/113；security/SecurityHubPage.tsx:69/199 | 固定第一页、错误呈现空、Date.now key 不能抵御双击，任务刷新不足 | 分页状态/error/权限提示、稳定一次操作 key、任务轮询；F |
| A20 P2 | services/platform/alembic/versions/20261217_0001_init_platform.py:19-26；P/services/bootstrap.py:18-37 | 迁移动态 metadata、启动 seed select→insert 有竞争 | 冻结 DDL；upsert 种子；隔离库 migration 验证，不破坏已上线历史 |
| A21 P2 | P/api/v1/health.py:11-26；docker-compose.yml:434-476；nginx/nginx.conf | 健康依赖异常仍 HTTP200、开发端口映射与默认密码占位，部署未验证 | readiness/liveness 分开、生产 secret/HTTPS/独立入口/网络限制 |
| A22 P3 | P/services/metrics.py:17-25 latest_by_service；evaluation.py:34-40 list_targets；F/api/platform.ts | 全量加载再 Python 去重、数据集列表无分页，文件增长；无实测负载 | DISTINCT ON/window、分页索引、领域内渐进拆分 |

## 9. 测试与验收（实际结果）

本机 127.0.0.1 的 3306/5432/6379/8010/8011/8012/8013/8014/8020 均 UNAVAILABLE；不连接外部业务库。IAM 已有 tests/test_platform_grants.py 普通用户拒绝授权用例，但 conftest 会 DROP/CREATE 专用 test DB，依赖不通未执行。

- services/platform .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider：**7 passed in 2.60s**。辅助函数覆盖 missing metric、currency、cost basis、judge type、锁名、脱敏、reserved，非真实服务验证。
- Platform app.main import OK（未启动 lifespan）。
- .venv/Scripts/python.exe -m alembic upgrade head --sql：PostgreSQL DDL 生成通过，12 张业务表及版本表，真实数据库迁移 BLOCKED。
- pnpm exec tsc --noEmit -p tsconfig.app.json --incremental false 和 pnpm lint：Corepack 需要 pnpm12.3.4 下载，registry.npmjs.org DNS ENOTFOUND。随后在 apps/platform 使用已安装的 node_modules/.bin/tsc.cmd --noEmit -p tsconfig.app.json --incremental false 与 eslint.cmd .，**TypeScript 类型检查、ESLint 均通过（exit 0）**；不是完整 Vite build 或浏览器验收。
- 隔离 API 测试：内存临时 RSA、真实 LocalJwtSigner/JwtVerifier、FastAPI TestClient 不启动 lifespan，仅 mock ScopeService.identity/list_tenants（IAM 返回）；真实 get_principal 与路由检查。11个断言通过，不写业务数据库。

| 身份/行为 | 结果与范围 |
|---|---|
| 未登录 /me | 401，模拟路由 |
| 普通成员/租户管理员相同平台 NONE | 403，模拟 IAM role；真实注册/租户成员关系 BLOCKED |
| VIEWER 多 audience /me | 200，模拟 |
| VIEWER GET /admin/users | 403，模拟；修改 API 矩阵待联调 |
| ADMIN 多 audience /me | 200，模拟 |
| ADMIN 第二 ACTIVE tenant | 200，全范围；部分范围授权未实现 |
| ADMIN 未知 tenant | 403 |
| 真正 ERP-only audience | 401，但 IAM 默认签的是多 audience |
| SERVICE Token 含 Platform aud | 403，真实验签及类型检查 |
| role 变 NONE 的旧 token 再访问 | 403，模拟 IAM 实时返回 |
| sid 声称已撤销但 ADMIN | 200，证明路由未检查 session；真实撤销 DB BLOCKED |
| Platform Token 访问源业务 API | BLOCKED；静态通用 aud 可验签但业务仍校验租户身份 |
| ERP 与 Platform 同时登录 | BLOCKED；相同 Cookie 名/path 静态确认 |
| 重复同步/评测/安全事件、重启、Redis/源断开 | BLOCKED，源码缺陷见 A8-A16 |

正式验收：隔离库创建 A/B 租户、普通 MEMBER/OWNER、VIEWER、ADMIN、限定 A operator；检查各 app aud/Cookie、全部 GET/POST/PATCH 权限、不同 tenant ID/record id、授权撤销和 session logout、身份切换缓存。模拟两个 worker、Redis 断开、lease到期、源 HTTP 超时但已创建 run、key 并发、cursor 重放，核对真实 DB job/event/run 数及状态。只用测试数据和 fake/只读工具，真实模型限预算。集成、真实模型、浏览器端到端及生产验收本次全部 BLOCKED，不把 Mock 冒充真实通过。

## 10. 学习和实施顺序

先完成 Platform V2 身份安全垂直切片：调查123角色，IAM 独立凭证/会话、撤销、UI 门禁和清缓存、服务身份最小权限、平台 grant/scope、敏感权限与授予审计，解决 key 跨范围返回。暂不向普通租户开放。再修同步/评测可靠性：PG claim/lease、源幂等、run_id持久化、cursor 事务/更新、冻结版本与准确状态。最后完成指标口径与风险增量/规则生效，再补 UI 分页、清理、部署、负载。不要重建源执行引擎或拆三个微服务。

第一轮五个核心文件依次：P/api/deps.py（get_principal、require_admin、get_tenant_scope）、P/services/scope.py（resolve_tenant_ids、identity）、P/services/data_sync.py（enqueue_sync→run_job→_sync_tenant→_pull_events）、P/services/evaluation.py（create_job→execute_job→collect_job）、P/services/security.py（ingest_and_detect→_run_rules→handle_event）。基础设施 P/clients/http.py、tasks/worker.py/locks.py、I/services/auth.py/platform_grants.py 为第二轮；数据库与迁移第3节，API/前端第5节，测试第9节。第三轮深入事务与竞态，不需第一天读遍所有文件。

## 11. 面试模板

### 身份与多租户
1. 平台后台和租户后台区别？——租户只管理本企业，供应商运营者明示授权跨租户，不能把租户 OWNER 当全站 OWNER。
2. 为什么不再建用户表？——统一 IAM 验证人与密码，tenant membership 和平台 grant 分开；生产用单独工作账户与独立会话，避免重复认证。
3. 有 audience 为什么 ERP Token 还能进？——V1 默认同一多 audience 列表，实际门禁靠 platform_role。后续按 app_context 专属签发。
4. 撤销角色和会话区别？——角色实时回源生效；V1 未检查 sid/token version，注销后 Access 可能继续有效，须统一 IAM authority。
5. 跨租户怎么设计？——根据 grant 计算允许集合，请求只可缩小；列表、详情、后台、源服务统一核验；tenant_id 不是身份证明。
6. 内部服务为什么还要授权？——共享 key 不区分用途、身份、租户；应短效 service token aud/scope/resource/tenant，USER 与 SERVICE 区分。

### 数据中台
1. 实际是什么？——指标中心+轻量 AI 观测/数据集成，不是完整版仓库。
2. 为什么独立库？——源负责业务与隔离，平台只保存摘要/引用，避免跨库 join，独立演进。
3. 增量怎样做？——source+tenant+stream 游标，ID分页和事件同事务；V1 不处理更新删除，后续用更新版本/tombstone 或终态补拉。
4. 如何避免重复？——唯一键和 upsert 解决事件重复，任务还需稳定 key、分区锁与原子 claim，Redis 锁不等于 exactly-once。
5. 指标难点？——同时间窗、单位、币种分开、比率用分子分母汇总，P95不直接平均、估算非账单、缺失非零。
6. 如何恢复？——持久化任务、页事务、lease/CAS及源幂等；V1 恢复轮询有但未保证并发可靠。

### 评测中台
1. 是否自己运行 Agent？——平台创建任务并调用源 EvaluationRunService/AgentEvaluationService，源执行，平台收集。
2. 为什么冻结版本？——题目、模型、prompt、工具及参数变动影响可复现性；需 version/hash/config；V1 源冻结但平台映射需修。
3. 避免重复启动？——stable key 传源、持久化 run_id，已启动只 collect、超时先 reconcile，不对 RUNNING 重新启动。
4. RAG 与 Agent 指标？——RAG 看召回/排序/回答，Agent 看工具、断言、任务和安全；分别保留指标。
5. Judge 与人工？——确定性断言可重复，LLM judge 有模型/提示版本及误差，人工复核；运行成功与质量通过分开。
6. 避免副作用/Token 失控？——默认 REPLAY、禁写工具、测试租户、预算/并发限制、源幂等；真实模型验收要核对。

### 安全风控
1. 是实时风控吗？——不是，离线扫描已发生审计与运行数据；在线阻断仍源 IAM/ToolPolicy/Approval。
2. 如何发现权限拒绝？——从 Copilot audit/ToolRun error code 拉取，源 ID 去重；V1 首批分页、IAM 覆盖未完善。
3. 避免重复告警？——固定事件键/窗口、incident状态、唯一约束；滚动分钟会重复。
4. 阈值怎么管理？——typed schema、scope、severity、版本、启停、审计；原始采集与告警规则分离。
5. 怎样保护敏感信息？——源头 allowlist、最少保存、脱敏/细权限、清理；出现 REDACTED 标记不等于 DLP/Prompt Injection 防御。
6. 宕机为何不影响源业务？——运营分析与实时权限分离，平台恢复后增量追踪，不能把运营数据库作为正常请求必经依赖。

## 12. 结束结论

保留统一后端、独立前端、复用 IAM 账户和三个源业务能力，重点解决真正的身份会话隔离、服务授权及任务可靠性。没有证据说明普通租户仅凭 OWNER 自动成为平台管理员；同一账号本身不是问题，实际123授权来源待数据库核实。本次不改业务代码；推荐由用户自行提交：git add docs/platform/v1-architecture-review.md && git commit -m "docs(platform): 补充V1架构与身份安全专项审查"。
