# Platform V10 开发说明

配套学习：[v10-learning-guide.md](v10-learning-guide.md)  
总览：[platform-architecture-guide.md](platform-architecture-guide.md)

代码以当前仓库为准。V10 建设 **统一模型治理**：模型注册、共享 Model Gateway SDK、配置化路由、受控 Fallback、用量/成本账本、多层级硬预算。不新增独立模型网关微服务，不重写 ChatAdapter / ImageProvider / RAG，不把模型 SSE 转发到 Platform。

## 1. V10 解决的问题

V7 能冻结实验模型，V6 能记 ModelCall，Harness 能限制一次 Agent Run 的步数。但仍缺：

1. Copilot 与 Knowledge 各自创建客户端，没有统一路由和跨服务预算。
2. 成本来自租户级 `copilot_model_pricing` 或 Knowledge 环境变量费率，没有版本化价格快照。
3. 平台成本看的是异步同步后的历史估算，不能在同步延迟期间挡住超额调用。
4. 重试分散在 Harness 与调用方，没有统一的故障切换与熔断。
5. 注册一个模型名称就会被当成可用。

V10 补的是 **控制面（Platform）+ 数据面（SDK）**，不是第二套 Agent Runtime。

## 2. 能力复用矩阵（审查结论）

| 已有能力 | 实际位置 | V10 复用方式 | 是否新建 |
|---|---|---|---|
| ChatAdapter / OpenAICompat / Mock | `services/copilot/app/ai/` | Gateway 包装后仍走原 Adapter | 否 |
| Knowledge Chat/Embedding/Rerank | `services/knowledge/app/ai/` | 工厂包装，Embedding 禁止不兼容切换 | 否 |
| ImageProvider / DashScope | `services/copilot/app/images/` | 不重写流程，成功时采集 image_count | 否 |
| ModelCall | `copilot_model_calls` | 继续作为 Copilot 执行证据 | 否，不重复建表 |
| ModelPricing | `copilot_model_pricing` | 保留历史估算；治理账本改走 Platform 价格版本 | 否 |
| Harness ExecutionBudget | `harness/budget.py` | 仍管单次 Run 步数/时间/次数 | 否 |
| Knowledge eval budget | `evaluation/budget.py` | 仍管评测 Run Token | 否 |
| Platform 数据同步 ModelCall | `data_sync.py` | 成本分析不与账本相加 | 否 |
| V7 实验 overrides | `build_experiment_workflow` | `pin_model=True`，禁止 Fallback | 否 |
| V8 质量门禁 | `quality_gate.py` | 增加成本增长、模型不匹配 | 否，扩规则 |
| V9 SecurityEvaluator | `security_catalog.py` | 增加 MODEL_GOVERNANCE 场景 | 否，扩目录 |
| 共享 Python 包 | `packages/python/` | 新增 `neorvion_model_gateway` | **新建 SDK** |
| 模型注册 / 路由 / 预算账本 | 无合适实体 | Platform 新表 | **新建** |

## 3. 实际模型调用链（修改后）

```text
Copilot Chat
  PersistentChatService.use_request(ModelRequest)
    → MultiAgentWorkflow / CopilotWorkflow._agent_node
      → GatewayChatAdapter.stream   # owns_retry=True，Harness 不再重试模型 HTTP
        → ModelGateway.route / reserve / limiter / circuit
        → OpenAICompatChatAdapter.stream 或 MockChatAdapter
        → Attempt 上报 + 结算
      → model_call_start/end 仍写入 copilot_model_calls

Copilot 实验 LIVE
  build_chat_adapter(model=实验模型)  # pin_model
  严格实验不允许 Fallback

Knowledge RAG
  ChatService.use_request
    → GatewayChatClient / GatewayEmbeddingClient / GatewayRerankClient
    → 原 OpenAICompat / DashScope 客户端

图片生成
  UsageReportingImageProvider.get_task
    → 记录 image_count，不走硬预算预占（异步任务，未宣称受统一硬预算保护）
```

## 4. 接入覆盖率

| 路径 | 网关治理 | 硬预算 |
|---|---|---|
| Copilot Agent Chat / LIVE 实验 | 已接入 | 需配置 Platform 预算且 `MODEL_GATEWAY_HARD_BUDGET=true` |
| Copilot Intent / Judge / Memory / Insights（经 `get_chat_adapter`） | 已接入包装 | 同上；未绑租户上下文时只受平台预算 |
| Copilot 图片生成 | 用量采集 | **未接入硬预算** |
| Knowledge Chat / Embedding / Rerank | 已接入 | 需显式打开硬预算 |
| 未走工厂的自定义 HTTP | 未接入 | 不得宣称已保护 |

## 5. 数据库

迁移：`services/platform/alembic/versions/20270101_0010_platform_v10.py`

- `platform_model_providers`
- `platform_model_registry`
- `platform_model_pricing_versions`
- `platform_model_routing_policies`
- `platform_model_budgets` / `budget_periods` / `budget_reservations`
- `platform_model_call_attempts`（治理账本）
- `platform_model_budget_events`

Copilot **无新表**。Redis Key 只用于 RPM/TPM/并发/熔断，不是账本。

## 6. 测试状态

| 项 | 状态 |
|---|---|
| SDK 路由、成本 Decimal、未知用量、预算拒绝、Fallback Attempt | `packages/python/neorvion_model_gateway/tests/test_gateway_core.py` **13 passed** |
| 门禁成本增长、模型不匹配、安全场景、预算 SQL | `services/platform/tests/test_v10_model_gateway.py`；V7～V10 合计 **44 passed** |
| Platform 迁移 | 本机已执行 `20270101_0010` |
| 真实供应商 LIVE 全链路 | 依赖模型密钥，**未**当作生产验收 |
| 并发双连接打满预算 | 逻辑与 SQL 条件已设计；跨进程实测需 PostgreSQL |
| 生产验收 | 未执行 |

不得把 Mock、估算成本或未跑的真实模型测试写成生产通过。

## 7. 未完成 / 可接受局限

- 图片生成异步任务未做预占，不得宣传已受统一硬预算保护。
- 硬预算上限是价格表估算，不等于供应商最终账单。
- Redis 不可用时，硬限流调用拒绝；预算账本仍以 PostgreSQL 为准。
- 未配置价格时，硬预算受控调用拒绝，不会把未知费用记成 0。

## 8. 推荐提交说明（不要自动执行）

```text
feat(platform): 实现统一模型网关、模型路由、成本统计与多层级预算治理
```
