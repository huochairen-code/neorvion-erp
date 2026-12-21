# V23：Harness 执行控制与故障恢复

日期：2026-12-21。仓库：`D:\learn\myProject\neorvion-erp`。

学习向导见 [v23-learning-guide.md](v23-learning-guide.md)。

V16 持久化执行、V22 统一执行契约仍然有效。V23 **不**替换 LangGraph，**不**新建 `harness_runs` / `execution_budget` 表，**不**新增 Redis Key。

---

## 验收结论

| 问题 | 结论 |
|---|---|
| 是否新写 Agent Framework？ | **没有。** 控制加在现有 Graph / Executor 边界。 |
| 是否替换 LangGraph / V16 / V22？ | **没有。** |
| 普通 Chat 模型次数硬限制？ | **是。** `budget_max_model_calls_per_request=12` 现在会落到 `_agent_node`。 |
| Token / 费用硬中断？ | **否。** 仅 Provider 真实 usage 事后结算；金额仍在入口配额。 |
| Graph Checkpoint 续跑？ | **仍未实现。** `can_resume_graph() is False`。 |
| 熔断跨 Worker？ | **P1。** 仅当前进程 + 模型供应商标识。 |
| 数据库 / Redis？ | **无新表、无新 Key。** 预算写入现有 `AgentRun.usage`。 |
| 真实模型 / 浏览器 E2E / 生产？ | **BLOCKED。** |

---

## 1. 开发前能力矩阵

| 能力 | 审查结论 | V23 处理 |
|---|---|---|
| 工具次数 / 轮数 | 已实现且有效 | 保留；Proposal 补上 override |
| LangGraph `recursion_limit=16` | 已实现；错误码曾落成 50268 | 映射 42974 |
| 普通 Chat `max_model_calls` | 已实现但有缺陷：12 只乘进金额预留 | 默认落到 Graph |
| Multi-Agent 模型共享预算 | 尚未实现；Supervisor 不记账 | 父级 `ExecutionBudget` 共享 |
| 循环检测 | 尚未实现 | 工具指纹 + 周期 + 无进展 |
| 模型/HTTP 自动重试 | 尚未实现；无多层重试 | 只在 Harness 层重试只读调用 |
| 写操作超时重试 | 尚未实现（正确方向是不重试） | 明确禁止；结果未知 |
| 分层超时 | 已实现但错误码不一致 | Run 剩余时间约束单次调用 |
| 取消 | 已实现但协同；重启可能丢成 INTERRUPTED | 节点内检查 delta；补偿尊重 cancel |
| 预算跨重启 | 已实现但有缺陷：预检快照几乎为 0 | heartbeat / 失败终态写入 usage |
| 熔断 | 尚未实现 | 进程内 LLM 最小切片 |
| Token 硬限制 | 无法验证真实账单 | 事后统计，未知不写成 0 |

多层重试：HTTP Client / OpenAI 适配器 **仍然不重试**。只有 `ExecutionControl.retry` 重试，避免次数放大。

---

## 2. 数据库与 Redis

**未增加迁移。** 预算权威数据在 PostgreSQL `copilot_agent_runs.usage` JSON。

新增/使用的 usage 键：

```json
{
  "model_calls": 3,
  "tool_calls": 2,
  "graph_steps": 5,
  "retry_attempts": 1,
  "agent_delegations": 2,
  "prompt_tokens": 120,
  "completion_tokens": 40,
  "tokens_source": "PROVIDER",
  "stop_reason": "LOOP_DETECTED",
  "loop": {"fingerprints": ["list_sales_orders:{...}"], "no_progress": 0, "last_kind": "identical_tool"},
  "deadline_at": "2026-12-21T10:30:00+00:00",
  "max_model_calls": 12,
  "max_tool_calls": 8,
  "execution_source": "CHAT"
}
```

取消权威状态：PostgreSQL `Message.status` / `AgentRun.interrupt_reason`。Redis `copilot:chat-cancel:{tenant}:{message}` 只是在线加速。

循环历史：`usage.loop`。进程内存只是当前 Worker 工作副本。

Redis 不可用：不得放开次数/取消限制；租约回退 PostgreSQL 心跳。本版不新增 Key。

---

## 3. 新增配置

| 键 | 默认 | 作用 |
|---|---|---|
| `budget_max_model_calls_per_request` | 12 | **现在真正拦截模型调用** |
| `harness_max_retry_attempts` | 2 | 额外重试次数（不含第一次） |
| `harness_circuit_failure_threshold` | 5 | LLM 连续下游失败后熔断 |
| `harness_circuit_cooldown_seconds` | 30 | 熔断冷却 |

测试环境 `APP_ENV=test` 仍不强制治理墙钟。重试延迟在单测里设为 0。

---

## 4. 发布与回滚

- 无 Alembic。回滚即回退代码。
- 旧 `usage` JSON 缺新键时按 0 / null 读取，可兼容。
- SSE 事件名未改；`error` / `done` 可多 `stop_reason`，旧前端忽略即可。
- Worker 切换后 **不能** 从 Graph 节点续跑。已取消请求在补偿时写成 CANCELLED，不再误标 INTERRUPTED。
- 进行中的 Run：新 Worker 代码会把心跳里的 usage 写得更完整；旧代码读到未知键会忽略。
- **禁止自动对生产库执行迁移**（本版没有迁移）。
