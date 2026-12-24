# Platform V4 学习指南

配套实现：[v4-development-summary.md](v4-development-summary.md)

贯穿场景：**用户在 Copilot 问「本月最大销售订单」→ Copilot 调 ERP 工具 → 同一条 OTel Trace 里看到 Copilot LLM/Tool 和 ERP HTTP Span → Platform 打开瀑布图。**

先读第一层，再按推荐顺序打开源码。第三层不阻塞开发。

---

# 第一层：必学内容

## 1. 开发背景

V1 解决「去哪看数据」。V2 解决「这一次请求卡在哪」。V3 解决「以后能不能自动回归」。V4 解决「调用链是不是真的从网关一路跟到 ERP」，而不是事后用日志拼一份看起来像 Trace 的东西。

## 2. OpenTelemetry 是什么

OpenTelemetry（OTel）是一套**观测标准**：怎么生成 Trace/Metrics/Logs、怎么在进程之间传递上下文、怎么导出到 Collector。它不是 Jaeger，也不是业务 `request_id`。

可以把它想成快递单规范：单号格式统一，至于仓库用哪家柜子（Jaeger / Tempo）可以换。

## 3. Trace、Span、Metrics、Logs 的区别

| 概念 | 一句话 | 本项目对应 |
|---|---|---|
| Trace | 一次分布式请求的整条链 | OTel `trace_id`（32 hex） |
| Span | 链上的一个环节 | `copilot.llm`、`knowledge.rag.rerank` |
| Metrics | 可聚合的计数/直方图 | 耗时 histogram，禁止高基数标签 |
| Logs | 给人读的事件 | 现有业务日志，继续保留 |

业务侧还有：

- `request_id` ≈ 业务 `trace_id`，给 SSE / 审计用。
- `run_id` = 助手消息 ID。
- `conversation_id` = 会话。
- **它们都不是 OTel trace_id。**

## 4. OpenTelemetry、Collector、Jaeger、Prometheus 的关系

```mermaid
flowchart TD
  A[Copilot / Knowledge / ERP / IAM / Platform] --> B[OTLP HTTP 4318]
  B --> C{低资源?}
  C -->|是| D[Jaeger all-in-one]
  C -->|本地完整| E[OTel Collector]
  E --> D
  E --> F[Prometheus 可选]
  D --> G[Platform Trace 详情查询]
```

- **SDK**：进程内生成 Span。
- **Collector**：可选中间人，负责限流、批处理、再导出。
- **Jaeger**：存和查 Trace。
- **Prometheus**：存 Metrics。V4 低资源方案可以不启。

## 5. 为什么原有业务日志不能完全替代分布式追踪

业务日志能告诉你「Copilot 记了一次 ToolRun」。它不能可靠回答：

1. ERP 那次 HTTP 是不是同一请求？
2. Embedding 和 Rerank 谁先谁后、各耗时多少？
3. 父子关系在异步任务里有没有断？

重建 Trace 仍然有价值：Collector 挂了、请求没被采样时，Platform 还能看业务视图。V4 是 **HYBRID**：重建 + 采集并存。

## 6. 总流程

```mermaid
flowchart TD
  A[浏览器请求 Copilot] --> B[FastAPI 根 Span]
  B --> C[copilot.prepare]
  C --> D[intent / context / skill]
  D --> E[copilot.agent.run]
  E --> F[copilot.llm]
  E --> G[copilot.tool.list_sales_orders]
  G --> H[HTTPX 注入 traceparent]
  H --> I[ERP FastAPI Span]
  E --> J[usage.otel_trace_id 写入 AgentRun]
  J --> K[Platform 同步 RuntimeEvent]
  K --> L[重建业务 Trace]
  L --> M[用 otel_trace_id 查 Jaeger]
```

## 7. 一个完整 Copilot 跨服务案例

1. 用户发送「本月金额最大的销售订单」。
2. Copilot `chat_run._execute` 打开 `copilot.prepare` 和 `copilot.agent.run`。
3. LLM Span 记录模型名和 token，不含 Prompt。
4. 工具 Span `copilot.tool.list_sales_orders` 内发起 HTTP。
5. HTTPX 自动带上 `traceparent`。
6. ERP 收到后成为子 Span。
7. 首 Token 写入 `neorvion.sse.first_token_ms`，和 LLM 总耗时分开。
8. Platform 同步后，详情页上面是重建链，下面是 Jaeger 采集链。

## 8. 页面操作及验证指南

1. 低资源启动 Jaeger：  
   `docker compose -f docker-compose.yml -f deploy/compose/docker-compose.observability.yml up -d jaeger`
2. 设置 `NEORVION_OTEL_ENABLED=true`，`OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318`（容器内用 `http://jaeger:4318`）。
3. Platform：`JAEGER_QUERY_URL=http://127.0.0.1:16686`，并执行 `uv run alembic upgrade head`。
4. 前端 `pnpm --filter @neorvion/platform dev`，登录平台管理员。
5. 数据中台同步 Copilot / Knowledge。
6. 「AI 运行与 Trace」按服务、类型、异常、慢请求筛选。
7. 打开详情：确认业务 Trace 与 OTel ID 是两个值。
8. 「性能分析」看系统 P95 注释：不是各服务 P95 的平均。
9. 评测失败任务、安全事件：只有存在 `trace_id` 才出现跳转。
10. 把 Collector/Jaeger 停掉，再发 Copilot 请求：对话应仍可用。

## 9. 面试核心问题（先会讲）

1. 为什么上 OTel？因为跨服务因果不能靠日志时间戳猜。
2. run_id 能不能当 trace_id？不能。一个 Trace 可以有多次恢复，run_id 是消息。
3. Collector 挂了怎么办？Fail-open，丢遥测，不堵请求。
4. Platform 百分位从哪来？业务重建 Trace 的 duration 池，不受 OTel 采样左右。

---

# 第二层：核心实现

## 1. 基于真实源码的调用链

| 步骤 | 文件 / 方法 | 输入 | 处理 | 输出 | 下一步 |
|---|---|---|---|---|---|
| 1 | `setup_observability` | env、service.name | 初始化 Provider，可重复调用直接返回 | NoOp 或真实 Tracer | 请求进入 FastAPI |
| 2 | FastAPI instrumentation | HTTP 头 `traceparent` | 创建 SERVER Span | 当前上下文 | Chat / RAG |
| 3 | `chat_run.start_or_resume` | 会话、消息 | `copy_context` 后 `create_task` | 后台执行延续同一 Trace | `_execute` |
| 4 | `_execute` | runtime | `copilot.prepare` / `copilot.agent.run` | 子 Span | LLM / Tool |
| 5 | `CopilotWorkflow` / `ToolExecutor` | 模型流、工具名 | `copilot.llm`、`copilot.tool.*` | 耗时 Metrics | HTTPX |
| 6 | HTTPX instrumentation | 出站请求 | 注入 W3C | ERP/Knowledge/IAM 子 Span | 下游服务 |
| 7 | `RetrievalService.search` | query、strategy | search/vector/keyword/rrf/rerank | `stages.otel_trace_id` | generate |
| 8 | `ProcessingService.execute` | 文档任务 | `start_worker_span` + Link | 新 Trace | 向量写入 |
| 9 | Copilot `platform_export` | AgentRun.usage | 带出 `otel_trace_id` | RuntimeEvent | Platform 重建 |
| 10 | `ObservabilityService.get_trace` | 业务 trace_id + 授权租户 | 重建 Span + 查 Jaeger | HYBRID 详情 | 页面瀑布图 |

## 2. 最值得学习的文件

1. `packages/python/neorvion_observability/neorvion_observability/setup.py` — 生命周期、采样、Fail-open。
2. `packages/python/neorvion_observability/neorvion_observability/tracing.py` — 业务属性、Worker Link、异步上下文。
3. `services/copilot/app/services/chat_run.py` — Harness 执行入口与 SSE 首 Token。
4. `services/knowledge/app/services/retrieval.py` — RAG 各阶段 Span。
5. `services/platform/app/services/observability.py` — 列表/详情/百分位口径。

推荐阅读顺序：`config.py` → `setup.py` → `redaction.py` → `tracing.py` → `chat_run.py` → `retrieval.py` → `jaeger.py` → `observability.py` → `RuntimePage.tsx`。

## 3. Trace Context 传播原理

W3C `traceparent` 形如 `00-{trace-id}-{span-id}-{flags}`。下游必须用请求头里的 ID 当父 Span，不能在内存里找「当前用户」。

本仓库：

- 同步：HTTPX 自动注入。
- 异步：`copy_context()`，因为 `asyncio.create_task` 默认不复制 OTel Context。
- 并行 Multi-Agent：子任务若在同一进程用 copied context，共享同一 Trace，各自子 Span。
- Worker：新 Trace + `origin_otel_trace_id`，因为队列消息跨进程、跨重启。

## 4. Harness 与 OTel 的结合

Harness 已经有统一执行入口：`chat_run._execute` 调 `AgentHarness`，再进 LangGraph。V4 **不在每个 Agent 里重复埋点**，而是：

- 入口打 `copilot.agent.run`
- 工作流打 `copilot.llm`
- 执行器打 `copilot.tool.{name}`
- 关联字段继续走 `correlation_fields()`，额外带 `otel_trace_id`

重建 Span（`reconstruct_spans`）仍然给没有采集数据时用。

## 5. 数据库 ER 与 Redis

见开发说明第 4 节。V4 **没有**为追踪新建 Redis Key。

## 6. P50 / P95 / P99

把窗口内授权租户的 `platform_traces.duration_ms` **排序成一个数组**，取第 50/95/99 百分位下标。  
服务排行表里的 P95 只描述该服务。  
**禁止** `(copilot_p95 + knowledge_p95) / 2` 当系统 P95。

OTel 采样只影响 Jaeger 里有没有这条链，不影响本页分母。缺失值是 `null`，不是 0。

## 7. 采样与存储

- `NEORVION_OTEL_SAMPLE_RATIO`：0 全关，1 全开，(0,1) 用 `ParentBased(TraceIdRatioBased)`，保证已采样父请求的子请求也采。
- Jaeger 内存最多约 8000 条 Trace，重启丢失。
- Platform PG 只留关联键，保留天数仍是 `trace_retention_days`。

## 8. 实际验证

单元测试：

- `packages/python/neorvion_observability/tests/`
- `services/platform/tests/test_v4_observability.py`
- `services/copilot/tests/test_v24_observability.py`

需要数据库：`services/platform` 下 `uv run alembic upgrade head`。  
浏览器与真实模型：本环境未宣称 E2E 已通过。

## 9. 异常

- Jaeger 超时：详情只显示重建视图，并写说明。
- 采集 Span 的 `tenant.id` 不在授权范围：隐藏采集视图。
- 导出失败：日志 warning，请求 200。
- 未启用 OTel：`start_span` 为 NoOp，业务字段照常写入。

---

# 第三层：深入研究

这些不阻塞 V4 功能。

1. **跨进程传播**：只能走协议头或任务 payload。线程局部 Context 出不了进程。
2. **Worker 与故障恢复**：文档任务 stamp origin；记忆提取队列只有 tenant/user/job id，因此新 Trace 不以伪造父子冒充原请求。
3. **高并发采样**：生产应把 ratio 降到 0.05～0.2，并保持 ParentBased，避免链被截断。
4. **Metrics 高基数**：禁止 `tenant_id` / `run_id` / `trace_id` 当标签。工具名、模型名已在允许集合内，仍需控制枚举数量。
5. **遥测丢失**：采样、队列满、Collector 宕机都会丢。业务正确性以数据库为准。
6. **性能开销**：Batch 导出、默认不采集 SQL 文本和 Prompt。4G 机器不要同时开 Tempo+Grafana+Prometheus。
7. **生产扩展**：先 Jaeger 内存或本地磁盘 → 再独立 Collector → 量上来再考虑 Tempo 对象存储。不要第一步上全套 Grafana 栈。

---

# 面试题与回答模板

## 1. 业务日志和分布式追踪差在哪？

日志是「我发生了什么」。Trace 是「这次请求在哪些服务、哪个父子关系、各花了多久」。本项目 V2/V3 的 Trace 多是重建的；V4 才有跨进程 OTel。文件：`neorvion_observability/setup.py`。

## 2. 为什么不能把 run_id 转成 OTel trace_id？

OTel trace_id 必须是 128 bit 随机 ID，还要能从 `traceparent` 解析。`run_id` 是助手消息主键，SSE 重连、恢复执行会复用它，但 HTTP Trace 已经换了。混用会导致 Jaeger 查不到、父子关系错乱。文件：`harness/observability.py` 的 `correlation_fields`。

## 3. 一次 Copilot 查 ERP，Span 树长什么样？

根：FastAPI `POST /chat`。子：`copilot.prepare`、`copilot.agent.run`。再子：`copilot.llm`、`copilot.tool.list_sales_orders`。工具内 HTTP 客户端自动产生 CLIENT Span，ERP 产生 SERVER Span。文件：`chat_run.py`、`workflow.py`、`tools/executor.py`。

## 4. SSE 断线重连还是原来那条 Trace 吗？

不是。浏览器重新 `GET subscribe` 是新的 HTTP 请求，FastAPI 会开新 Trace。用 `run_id` 和 `origin_otel_trace_id` 回到原来的执行。文件：`conversations.py`。

## 5. Collector 挂了用户还能聊天吗？

能。`FailOpenSpanExporter` 捕获导出异常并返回 SUCCESS，Batch 队列有上限，不会无限重试堵工作线程。文件：`setup.py`。

## 6. 系统 P95 怎么算？为什么不能平均各服务 P95？

把所有请求耗时放进一个排序数组再取下标。两个服务各 100 个慢请求和一个服务 1 个极慢请求，平均 P95 会把长尾抹平。文件：`observability.py` 的 `_percentile` 与 performance 注释。

## 7. 普通租户能不能用 Trace ID 扫别人的调用链？

不能。列表和详情都走 `ScopeService`。Jaeger 查回来后还要核对 Span 上的 `tenant.id`。`traceparent` 没有鉴权含义。文件：`observability.py` `get_trace`。

## 8. 评测失败跳到 Trace，能说明线上也失败吗？

不能。评测请求 `request_type=EVAL` / `execution_source=EVAL`，和线上 CHAT/RAG 分开。没有关联记录时页面不编造链接。OTel 只是调查证据，不替代评测结论和安全审计。文件：`evaluation.py` 任务详情。

---

以上回答必须能指到本仓库文件。不要编造 QPS、集群规模或未跑过的 E2E 结果。
