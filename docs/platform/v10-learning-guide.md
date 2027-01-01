# Platform V10 学习指南

配套实现：[v10-development-summary.md](v10-development-summary.md)

贯穿场景：**Copilot 问一句库存 → SDK 按别名选模型 → 按价格表预估费用上限 → PostgreSQL 原子预占租户预算 → 源服务进程内调用 DeepSeek → 记录 Attempt 与真实 Token → 结算并释放剩余预占 → Platform「成本分析 / 调用记录」能看到。预算不够时供应商收不到新的付费请求。**

先读第一层，再按推荐顺序打开源码。第三层不阻塞开发。

---

# 第一层：必学内容

## 1. 开发背景

模型调用一旦分散在 Copilot、Knowledge、评测和图片任务里，就会出现三件事同时失控：选错模型、同一租户被多个服务打爆账单、页面上的成本其实是几分钟前同步过来的估算。

V10 把「选哪个模型、能不能花这笔钱、花了多少」收口到治理层，但 **真正的 HTTP 仍在源服务进程内**。Platform 是控制面，不是再加一个会转发 SSE 的网关微服务。4 核 4G 上这是有意的：少一个常驻 Python 服务。

## 2. 模型网关通俗解释

可以把它想成公司的「用车调度室」，不是第二辆车。

- 业务（Agent / RAG）还是自己开车（现有 Adapter）。
- 调度室决定：这趟用哪辆车、有没有油费预算、坏了能不能换车。
- 换车规则写在纸上（路由策略），不会再问另一个大模型「该用哪个大模型」。
- 油费按公司价目表估算。供应商月底账单仍可能不同，所以账本上会写 `PRICE_TABLE` / `UNKNOWN`，不会把未知写成 0。

Harness 预算像「这一趟最多开多少分钟」。网关预算像「这个月这个租户油费上限」。两笔账分开算，同一笔 Token 不会加两次。

## 3. 修改前后架构

修改前：`get_chat_adapter()` 读全局 settings，直接打供应商。成本事后写进 `copilot_model_calls.estimated_cost`，Platform 再同步。

修改后：工厂返回 `GatewayChatAdapter`。每次 `stream()` 读取 `ModelRequest` 上下文（租户、别名、是否实验钉死模型）→ 拉 Platform 快照（有缓存）→ 预占 → 调用原 Adapter → 上报 Attempt → 结算。

```mermaid
flowchart TD
  A[Copilot / Knowledge] --> B[Model Gateway SDK]
  B --> C{路由策略}
  C --> D[预算预占 PostgreSQL]
  D -->|拒绝| E[不向供应商发请求]
  D -->|成功| F[现有 ChatAdapter / EmbeddingClient]
  F --> G[供应商]
  G --> B
  B --> H[Attempt 账本]
  B --> I[结算释放预占]
  J[apps/platform 模型治理] --> K[services/platform 控制面]
  K --> D
  K --> H
```

## 4. 完整模型调用流程

1. `PersistentChatService` 绑定 `ModelRequest`（租户、别名 `copilot.agent.default`）。
2. `CopilotWorkflow` 调 `adapter.stream`。若 `owns_retry=True`，Harness 不再重试同一模型 HTTP。
3. SDK `select_route`：实验钉死模型，或按 alias 优先级选主模型。
4. 用输入估算 Token + `max_output_tokens` + 价格版本算费用上限。
5. `POST /internal/model-gateway/reserve`：按 PLATFORM → TENANT → USER → SCENE 顺序锁周期行，原子增加 `reserved_amount`。
6. 进程内调用 Adapter。流式已向用户输出后，禁止换模型拼接成一次正常回答。
7. 每次实际 HTTP 记一条 Attempt（失败和 Fallback 都记）。
8. 结算：`settled_amount` 增加实际费用，释放剩余预占。不确定是否已扣费时状态为 `UNCERTAIN`，不得全部释放。

## 5. 预算预占与结算

```mermaid
sequenceDiagram
  participant SDK
  participant API as Platform reserve/settle
  participant PG as PostgreSQL
  participant LLM as Provider
  SDK->>API: 预估上限 + call_id
  API->>PG: SELECT FOR UPDATE 周期行
  alt 剩余不足
    PG-->>SDK: 42990 不发供应商请求
  else 足够
    PG-->>SDK: reservation_id
    SDK->>LLM: stream/execute
    SDK->>API: settle 实际用量
    API->>PG: reserved-=预估 settled+=实际
  end
```

并发：两个请求抢同一租户月预算时，靠行锁 + `reserved + settled + amount <= limit`，不靠「先读再改」。预占事务在返回 SDK 前结束，不会在模型网络期间持有连接。

## 6. 真实源码调用链

1. `services/copilot/app/ai/factory.py` → `GatewayChatAdapter`
2. `packages/python/neorvion_model_gateway/neorvion_model_gateway/gateway.py`
3. `services/platform/app/services/model_budget.py`
4. `services/platform/app/api/v1/model_gateway_internal.py`
5. `apps/platform/src/pages/models/ModelsHubPage.tsx`

## 7. 3～5 个核心学习文件

| 文件 | 为什么先读 |
|---|---|
| `neorvion_model_gateway/gateway.py` | 数据面主循环 |
| `neorvion_model_gateway/routing.py` | 确定性路由与 Embedding 禁切 |
| `services/platform/app/services/model_budget.py` | 硬预算如何真正拦住 |
| `services/copilot/app/ai/factory.py` | 如何接入而不破坏 ChatAdapter |
| `apps/platform/src/pages/models/ModelsHubPage.tsx` | 控制面页面 |

## 8. 数据库 ER（逻辑）

```mermaid
erDiagram
  ModelProvider ||--o{ ModelRegistry : provides
  ModelRegistry ||--o{ ModelPricingVersion : prices
  ModelRegistry ||--o{ ModelRoutingPolicy : routed_by
  ModelBudget ||--o{ ModelBudgetPeriod : has
  ModelBudgetPeriod ||--o{ ModelBudgetReservation : reserves
  ModelBudgetReservation ||--o{ ModelCallAttempt : settles
```

唯一约束：`model_key`；`(alias, version)`；`(scope_type, scope_id, period_kind, currency)`；`(budget_id, period_start, period_end)`；`reservation_id`；`(source_service, call_id)`；`(source_service, call_id, attempt_no)`。

## 9. Redis Key、TTL、故障

| Key | TTL | 用途 |
|---|---|---|
| `mgw:rpm:{provider}:{model}:{yyyyMMddHHmm}` | 120s | 每分钟请求数 |
| `mgw:tpm:{provider}:{model}:{yyyyMMddHHmm}` | 120s | 每分钟 Token |
| `mgw:inflight:{scope}:{id}` | 120s | 并发 |
| `mgw:cb:{provider}:{model}` | 600s | 熔断 |

Redis 不可用：硬限流调用拒绝；预算仍走 PostgreSQL。不允许为了降级而绕过硬预算。

## 10. 成本计算示例

价格版本 `v1`：输入 2 元 / 百万 Token，输出 8 元 / 百万 Token。  
一次调用 1000 输入 + 500 输出：

`(1000*2 + 500*8) / 1_000_000 = 0.006 CNY`

用 Decimal。历史 Attempt 绑定当时 `pricing_version`。改当前价目表不会改写旧行。未知 Token 保持 `NULL`，`cost_source=UNKNOWN`。CNY 与 USD 不得相加。

## 11. 实际操作步骤

1. 执行 Platform 迁移 `20270101_0010`。
2. 启动 Platform，打开「模型治理」。确认种子模型 `deepseek-chat` 健康状态是 REGISTERED，不是可用。
3. 填写价格版本（按你们真实计费，不要编造）。
4. 配置租户月预算，打开 Copilot `MODEL_GATEWAY_HARD_BUDGET=true`。
5. 用测试租户聊天：调用记录应出现 Attempt；预算页能看到预占/结算。
6. 把预算改为极小值，再发请求：应 429，供应商日志无新请求。
7. V7 模型对比实验钉死两个模型，确认 `routing_reason=EXPERIMENT_PINNED` 且无 Fallback。

## 12. 异常和边界

- 流式已输出：不换模型。
- 请求已发出但网络中断：`UNCERTAIN`，预占不释放。
- Worker 重启：PENDING 超过 15 分钟标 UNCERTAIN，人工对账。
- 重复结算：`(source_service, call_id)` 幂等。
- 严格实验主模型失败：配置不匹配，不偷换模型。
- Embedding 维度/索引版本不同：禁止 Fallback。

## 13. 真实测试结果

- SDK：`uv run pytest tests/test_gateway_core.py` → **13 passed**。
- Platform：`uv run pytest tests/test_v10_model_gateway.py tests/test_v9_security_eval.py tests/test_v8_optimization.py tests/test_v7_experiments.py` → **44 passed**。
- 本机已执行迁移 `20270101_0010`。种子模型健康状态是 `REGISTERED`，不是可用。
- 本环境 **没有** 把真实双模型 LIVE + 并发打满预算写成生产验收通过。缺密钥时应标记 BLOCKED。

## 14. 当前模型接入覆盖率

| 路径 | 网关治理 | 硬预算 |
|---|---|---|
| Copilot Agent Chat / LIVE 实验 | 已接入 | 需配置 Platform 预算且 `MODEL_GATEWAY_HARD_BUDGET=true` |
| Copilot Intent / Judge / Memory / Insights（经 `get_chat_adapter`） | 已接入包装 | 同上；未绑租户上下文时只受平台预算 |
| Copilot 图片生成 | 用量采集 | **未接入硬预算** |
| Knowledge Chat / Embedding / Rerank | 已接入 | 需显式打开硬预算 |
| 未走工厂的自定义 HTTP | 未接入 | 不得宣称已保护 |

## 15. 面试题与通俗回答

**为什么不把 LLM 请求转到 Platform？**  
Platform 挂了，Copilot 还要能做权限内的只读问答。SSE 过两跳会增加延迟和故障面。配置和预算走短 HTTP，token 流留在源服务。

**Harness 预算和网关预算会不会加两次？**  
不会。Harness 数的是这一次 Run 的步数和 Token 累计；网关数的是跨任务钱。同一笔调用两边都检查，但财务报表只读网关账本。

**为什么未知用量不能填 0？**  
0 看起来像「没花钱」。同步和门禁会当成节省。未知必须显式 `UNKNOWN`，硬预算要么拒绝，要么保留预占去对账。

**为什么账本用 PostgreSQL，Redis 只做限流？**  
钱必须能在崩溃后对账。Redis 重启会丢计数。限流丢几秒可以接受，预算丢了会超支或错放额度。Redis 不可用时硬限流调用拒绝，不允许偷偷绕过硬预算。

**Embedding 为什么不能随便 Fallback？**  
查询向量和索引向量必须同一模型、同一维度、同一索引版本。切到另一个 Embedding 模型后，检索分数没有意义，看起来像「系统还在工作」。

---

# 第二层：建议阅读

- `neorvion_model_gateway/retry.py` 与 Copilot `harness/retry.py` 的责任边界
- `services/platform/app/services/model_gateway.py` 快照与成本分析
- `services/copilot/app/graph/workflow.py` `owns_retry`
- `services/knowledge/app/ai/factory.py`
- V7 实验 `build_experiment_workflow`

# 第三层：选读

- 熔断半开只允许一次探测：`circuit.py`
- V8 门禁 `max_cost_growth_ratio` / `require_model_match`
- V9 `MODEL_GOVERNANCE` 场景为什么是评测题不是运行时 Guardrail
- 图片异步任务为何暂不预占
