# Neorvion Platform 架构指南（V1～V10）

本文说明当前仓库里真实跑起来的 Platform，不是未来规划。

## 1. 一句话定位

Platform 是供应商运营治理后台：跨租户看数据、调度源服务评测、登记风险、做发布质量判定。

Copilot Harness 负责一次 Agent 怎么跑。Platform 不取代 Runtime、Skill、MCP、RAG 或评测引擎。

## 2. 整体结构

```mermaid
flowchart TD
  A[平台管理员] --> B[apps/platform]
  B --> C[services/platform]
  C --> D[IAM 平台角色与租户授权]
  C --> E[ERP 指标导出]
  C --> F[Knowledge RAG 评测]
  C --> G[Copilot Agent 评测与运行记录]
  E --> H[(platform PostgreSQL)]
  F --> H
  G --> H
  C --> I[(Redis 锁)]
  C --> J[Jaeger 可选]
  G --> J
  F --> J
  H --> B
```

一个前端 `apps/platform`，一个后端 `services/platform`。独立逻辑库。源服务继续用各自租户库。

## 3. V1 / V2 / V3 / V4 关系

| 版本 | 解决什么 | 不解决什么 |
|---|---|---|
| V1 | 三个中台进一个后台，能同步、能调度评测、能记风险 | 身份会话、同步租约、Trace、对比 |
| V2 | 可靠采集、重建 Trace、对比、归因、草稿回归、基础门禁、告警冷却 | 定时评测、自动发现、发布评估、报告 |
| V3 | 持续评测计划、候选案例、门禁策略版本、发布评估、治理报告 | 自动部署、自动改 Prompt、完整 CI/CD |
| V4 | OpenTelemetry 采集、W3C 跨服务传播、Jaeger 查询、性能百分位 | 默认全量监控集群、把 Span 全量写入业务库 |
| V5 | 用户反馈、样本清洗标注、审核后写入评测集 | 自动微调模型、复杂会签、语义近重去重 |
| V6 | LIVE/E2E 真实评测、多维评估器、LLM 裁判、失败分类 | 自动发布门禁、生产写路径 E2E、把裁判当客观真理 |
| V7 | 模型 / Prompt / RAG 实验编排、配置冻结与方案对比 | 自动发布更好的方案、Chunk/Embedding 请求级切换、完全确定性复现 |
| V8 | 失败分类、修复生命周期、CI/CD 质量门禁 | 伪造生产门禁已启用、自动检测 Git 变化 |
| V9 | AI 安全评测、红队场景库、多维安全评估器、安全回归门禁 | 无限制自主攻击 Agent、生产写操作测试、把 MOCK 当生产验证 |
| V10 | 统一模型网关 SDK、路由、成本账本、多层级硬预算 | 独立模型网关微服务、把 SSE 转到 Platform、编造真实价格 |

## 4. 职责边界

| 能力 | 负责方 |
|---|---|
| 登录、平台角色、租户 grant | IAM |
| 实时 ToolPolicy / Approval / Guardrail | Copilot / 源服务 |
| RAG 检索与评测执行 | Knowledge |
| Agent Runtime / Skill / MCP | Copilot Harness |
| 跨服务同步、观测、调度、门禁、报告 | Platform |
| 模型注册、路由策略、全局预算账本 | Platform 控制面 |
| 实际 Provider HTTP、流式输出 | Copilot / Knowledge 内的 Model Gateway SDK |

Platform 不可用时，源服务权限检查必须仍有效。本仓库没有把实时鉴权放到 Platform 请求链上。

## 5. 质量治理闭环

```mermaid
flowchart TD
  A[源服务真实运行] --> B[同步 RuntimeEvent]
  B --> C[重建 Trace]
  C --> D[发现 DRAFT 候选]
  D --> E[人工确认预期]
  E --> F[冻结新数据集版本]
  F --> G[持续评测计划]
  G --> H[Worker 调度 REPLAY]
  H --> I[源评测执行器]
  I --> J[对比基线]
  J --> K[质量门禁]
  K --> L[发布评估]
  L --> M[治理报告]
  M --> A
```

## 6. Harness 对照（真实源码）

| Harness 能力 | Copilot 位置 | Platform 治理 |
|---|---|---|
| Intent | `services/copilot/app/intent/` | 失败归因 INTENT_ERROR |
| Context | `app/context/builder.py` | CONTEXT_ERROR |
| Task | `app/business_tasks/` | 运行事件 task_run |
| Memory | 会话上下文，非独立 Memory 服务 | 不复制记忆正文 |
| Runtime | `app/graph/workflow.py` | 调度评测，不第二套 Runtime |
| Tool | `app/tools/executor.py` | 工具失败候选 / 权限拒绝 |
| Skill | `app/skills/` | SKILL_SELECTION_ERROR |
| MCP | `app/mcp/` | 安全事件接入 |
| Checkpoint | Action 图检查点 | 不迁移 |
| Persistent Execution | `persistent_chat.py` | 同步 AgentRun |
| Guardrail | ToolPolicy / quotas | 离线规则，不替代实时门禁 |
| Approval | `action_executions.py` | 审计，不自动批准 |
| Observability | AgentRun/ToolRun/ModelCall + OTel Span | 重建 Trace 与 Jaeger 采集并存 |
| Evaluation | `app/services/evaluations.py` + `app/evaluation/live.py` | 调度 LIVE/REPLAY，引擎只评估不执行 |

选择理由：源服务已有执行器和冻结数据集。引入 Langfuse / Ragas / Airflow 会重复运行记录或把业务数据送出进程。

## 7. 当前阶段毕业标准

达到：三个中台有真实数据闭环；平台账户与租户账户隔离；评测可真实调度；手动任务可 LIVE/E2E，计划任务仍默认 REPLAY；门禁不会把证据不足判通过；评估器 SKIPPED/ERROR 不计通过率；报告基于入库统计。

未达到也不阻塞毕业：服务身份 JWT 全面替换、生产自动部署、千万级存储分层、Grafana+Tempo 全套。

剩余问题分类：

- 当前必须：REPLAY 安全边界、跨租户后端过滤、任务唯一键、OTel Fail-open。已做。
- 可接受局限：默认关闭 OTel、Jaeger 内存存储、内部密钥、无外部告警。
- 规模变大后再做：分区、CDC、独立分析库、独立 Collector 集群。
- 不属于当前目标：Kafka 流水线、自动修代码 Agent。

V4 学习文档：[v4-learning-guide.md](v4-learning-guide.md)、[v4-development-summary.md](v4-development-summary.md)。  
V5 学习文档：[v5-learning-guide.md](v5-learning-guide.md)、[v5-development-summary.md](v5-development-summary.md)。  
V6 学习文档：[v6-learning-guide.md](v6-learning-guide.md)、[v6-development-summary.md](v6-development-summary.md)。  
V7 学习文档：[v7-learning-guide.md](v7-learning-guide.md)、[v7-development-summary.md](v7-development-summary.md)。  
V8 学习文档：[v8-learning-guide.md](v8-learning-guide.md)、[v8-development-summary.md](v8-development-summary.md)。  
V9 学习文档：[v9-learning-guide.md](v9-learning-guide.md)、[v9-development-summary.md](v9-development-summary.md)。

## 8. V10 模型治理

控制面在 Platform：模型注册、路由策略、价格版本、多层级预算账本、成本分析页面。  
数据面是共享 SDK `packages/python/neorvion_model_gateway`：在 Copilot / Knowledge 进程内做路由、预占、调用现有 Adapter、上报 Attempt、结算。

不新增独立模型网关微服务，不把模型 SSE 转到 Platform。硬预算权威来源是 PostgreSQL 周期行上的原子预占，不是异步同步过来的历史成本。Harness 仍管单次 Agent Run 的步数和时间。

种子模型注册后健康状态是 `REGISTERED`。配置检查、健康检查、真实 Attempt 成功分别对应 `CONFIGURED` / `HEALTHY` / `VERIFIED`。页面就绪检查不能把模型标成 `VERIFIED`。

V10 学习文档：[v10-learning-guide.md](v10-learning-guide.md)、[v10-development-summary.md](v10-development-summary.md)。
