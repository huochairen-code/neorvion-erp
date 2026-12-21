# Neorvion Copilot Harness 系列架构总结（V22～V24）

用一个业务案例把三版串起来：

**用户说「查询 ERP 中金额最大的销售订单，再看相关商品库存并给建议」。**

系统要做的不是新引擎，而是：同一入口进去、同一套权限、同一份预算、同一条 Trace 出来，并能把曾经选错 Skill 的事故变成回归题。

---

## 一条业务故事

```text
统一请求
  → 身份及权限（IAM JWT，禁止信客户端 tenant_id）
  → 任务和上下文（V17 Task / V18 Context Builder）
  → 记忆及 Skill（V20/V21 Memory，V14 Skill，V15 Intent）
  → Agent 执行（LangGraph Single / Multi）
  → 执行预算（V23 次数/时间硬限制）
  → 工具调用（ToolPolicy + ERP/Knowledge API）
  → 异常处理（超时、只读重试、循环、取消）
  → Checkpoint（普通 Chat 没有图续跑；审批图才有 PostgresSaver）
  → Trace（V24 关联字段 + 业务表重建 Span）
  → 评测（V9 引擎 + V24 回归目录与门禁）
  → Platform（拉取指标/事件，重建视图，调度评测）
  → 回归验证（Baseline/Candidate，PASS/FAIL/BLOCKED/NEEDS_REVIEW）
```

---

## 版本从哪里来，现在是否真的接入

| 能力 | 来源 | 是否接入生产 Chat | 说明 |
|---|---|---|---|
| 持久化 Chat / SSE / 租约 | V16 | 是 | 后台执行与订阅分离 |
| 业务 Task | V17 | 是 | `copilot_business_tasks` |
| Context Builder | V18 | 是 | `PreparedExecutionContext` schema v18 |
| 长期记忆 | V20/V21 | 是（提取异步） | 无 V19 |
| Intent | V15 | Flag，默认 DISABLED | 文档与题量以代码为准 |
| Skill Catalog / Selector | V14 | Flag | SELECTOR_LIVE 默认关 |
| ExecutionRequest/Policy/Event/Result | V22 | 是 | 薄协调，不换 LangGraph |
| 预算/循环/超时/重试/熔断 | V23 | 是 | Token 费用不硬中断 |
| Graph Checkpoint 续跑 | LangGraph 能力 | **否** | `can_resume_graph() is False` |
| Trace 重建与评测闭环 | V24 | 代码接入 | 真实环境未验收 |
| Platform 三大中台 | Platform V1–V3 | 拉取接入 | Copilot 不推送 |
| LIVE / END_TO_END 评测 | V9 规划 | **仍关闭** | 不得为 V24 解开 |

---

## 谁提供什么

**LangGraph 提供**

- 图调度、节点循环、`recursion_limit`
- 审批/业务工作流的 `AsyncPostgresSaver`（不是普通 Chat）

**项目自己实现**

- 身份、租户、ToolPolicy、配额入口
- Harness 契约、预算对象、循环指纹、只读重试、取消旗标
- AgentRun / ToolRun / ModelCall / Evidence
- Evaluation Dataset/Case/Run 与确定性断言
- SSE 协议与前端运行详情

**Platform 提供**

- 跨租户指标、重建 Trace、评测任务、对比、门禁页、安全扫描
- 不提供实时 ToolPolicy，不跑 Agent

**Harness 工程边界**

Harness 是安全带和仪表盘，不是引擎、不是中台、不是 CI。它保证各入口共用身份和限制，并把结果关联到已有表。它不负责改 Prompt、不自动改治理策略、不在 Platform 挂掉时停止 Copilot。

---

## 用「最大订单」把全链路讲完

1. 用户在 Copilot 对话页发问。JWT 在 Copilot 校验，IAM 是身份权威。
2. V17 判断这是新任务还是补充；V15 若开启，会把问题标成 RANK，而不是详情。
3. Skill Selector 不应选「单笔订单详情」。这是历史坑，V24 回归题锁住。
4. V18 在任务确定后才拼完整上下文。V20 记忆失败时问答继续。
5. V22 Harness 把这次请求标成 `CHAT` / `PERSISTENT_STREAM`，套上策略。
6. LangGraph 调模型、再调 `list_sales_orders`。V23 在每次模型/工具前检查次数、循环、取消。
7. 工具走 ERP API。写操作不在这条只读问题上。若以后写超时，V23 不重试。
8. 运行写入 `copilot_agent_runs`。SSE 带 `trace_id=request_id`，`run_id=message_id`。
9. 用户刷新页面只重放事件，不重跑图。
10. Platform 稍后拉取次数、耗时、token 估算和 `stop_reason`。权限拒绝进安全中台，但不是事故。
11. 若曾经选错 Skill，用 from-run 或 V24 目录做成评测题，REPLAY 验证，门禁盯住它。

---

## 尚未验证

- 真实 DeepSeek/百炼 LIVE 数字
- 浏览器四服务 E2E
- Platform 定时同步在真实多租户下的滞后
- Alembic 是否已在各环境 upgrade（V24 **没有新迁移**）
- Graph 续跑、跨 Worker 熔断、Token 硬中断
- `EVALUATION_SERVICE_ID/SECRET` 实际签发

## 学习入口

- V22：[v22-learning-guide.md](v22-learning-guide.md)
- V23：[v23-learning-guide.md](v23-learning-guide.md)
- V24：[v24-learning-guide.md](v24-learning-guide.md)
- Platform：[../platform/platform-architecture-guide.md](../platform/platform-architecture-guide.md)
