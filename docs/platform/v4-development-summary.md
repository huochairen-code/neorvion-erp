# Platform V4 开发说明

配套学习：[v4-learning-guide.md](v4-learning-guide.md)  
总览：[platform-architecture-guide.md](platform-architecture-guide.md)

代码以当前仓库为准。V4 在 V1～V3 数据中台、评测中台、安全风控之上，接入 **OpenTelemetry 标准追踪**，让跨服务调用链来自真实 Span，而不是只靠业务日志拼出来。不删除已有 RuntimeEvent 重建视图。

## 1. V4 解决的问题

V3 已经能同步运行记录、重建 Trace、评测回归和风控跳转。但仍缺真实分布式追踪：

1. Platform Trace 主要是 `RECONSTRUCTED`，由 AgentRun / ToolRun / RetrievalLog 事后拼起来。
2. Copilot 调 ERP、Knowledge、IAM 时，没有 W3C `traceparent` 把一次用户请求串成同一条 OTel Trace。
3. LLM 总耗时、首 Token、工具耗时、RAG 各阶段混在业务字段里，口径容易串。
4. Collector 或 Jaeger 挂掉时，不能让业务请求一起挂。
5. 腾讯云 4 核 4G 不能默认拉起重量级监控集群。

V4 补的是 **采集、传播、查询、性能口径**，不是再做一套业务统计。

## 2. 能力复用矩阵（审查结论）

| 已有能力 | 实际位置 | V4 复用方式 | 是否用 OTel 替换 |
|---|---|---|---|
| 业务 `request_id` / `trace_id` | Copilot `correlation_fields`，通常等于 request_id | 只写 Span 属性 `neorvion.request_id` | 否，禁止把 run_id 转成 OTel trace_id |
| `run_id` | Chat 助手 `message_id` | Span 属性 `neorvion.run_id` | 否 |
| AgentRun / ToolRun / ModelCall | Copilot 业务表 | 继续同步到 Platform 重建视图 | 否 |
| Harness 生命周期 | `AgentHarness` + `chat_run._execute` | 在 prepare / agent.run / llm / tool 上挂子 Span | 补充，不替换 |
| Knowledge RetrievalLog.stages | `retrieval.py` | 各阶段 Span + stages.otel_trace_id | 补充 |
| Platform 重建 Trace | `ObservabilityService.rebuild_tenant` | 增加 `otel_trace_id` 关联字段 | 否，明细仍在 Jaeger |
| 评测 / 风控跳转 | EvalJob / SecurityEvent 的 `trace_id` | 有真实关联才跳 | 否，OTel 只作调查证据 |
| FastAPI / HTTPX | 各服务现有 HTTP 栈 | 自动埋点注入 W3C | 新增 |

## 3. 实际完成功能

### 3.1 共享 OpenTelemetry 包

`packages/python/neorvion_observability/`：

- `setup_observability`：TracerProvider、MeterProvider、Resource、OTLP HTTP Exporter、BatchSpanProcessor、ParentBased 采样。
- `FailOpenSpanExporter`：导出失败丢弃本批，返回 SUCCESS，不抛到请求线程。
- `RedactingSpanProcessor`：导出前去掉 Authorization、Cookie、API Key、Prompt、SQL 参数。
- `start_span` / `start_worker_span` / `stamp_origin` / `copy_context`。
- 默认 `NEORVION_OTEL_ENABLED=false`。

Copilot、Knowledge、ERP、IAM、Platform 通过 `app/core/otel.py` 在进程启动和关闭时接入。HTTPX 自动注入 `traceparent`。

### 3.2 跨服务传播

- 同步 HTTP：HTTPX instrumentation 写 W3C Trace Context，不靠进程内全局变量跨服务。
- 异步 Chat：`chat_run` 用 `copy_context` + `asyncio.create_task` 把请求 Span 延续到后台执行。
- SSE 重连：`conversations.subscribe` 是新的 HTTP Trace，通过 `neorvion.run_id` 和 `neorvion.origin_otel_trace_id` 关联原执行。
- 文档 Worker：任务 payload 写入 `origin_otel_trace_id`，Worker 开新 Trace 并用 Trace Link / 属性回指。
- 记忆提取、Insight：后台新 Trace，不把队列消息当身份凭证。

### 3.3 Copilot / Knowledge Span

真实存在的环节才埋点：请求预检与准备、意图、Context Builder、Memory 检索、Skill 选择、Agent 路由、Agent Run、LLM、Tool、SSE 首 Token、RAG search / vector / keyword / rrf / rerank / embed / generate、文档 parse / chunk / embed。

不编造尚未独立成阶段的 Guardrail 节点：ToolPolicy 仍在工具执行路径内，错误状态落在 `copilot.tool.*` Span。

### 3.4 部署

`deploy/compose/docker-compose.observability.yml`：

- **低资源（4G 推荐）**：只起 Jaeger all-in-one（内存存储，`--memory.max-traces=8000`），服务直连 `jaeger:4318`。
- **本地完整**：`--profile otel-full` 再起 Collector（宿主机 14317/14318，避免和 Jaeger 4318 抢端口）和 Prometheus。

主 `docker-compose.yml` 默认不启监控组件。

### 3.5 Platform 页面

- 数据中台「AI 运行与 Trace」：业务 Trace、OTel ID、Run、类型、状态、耗时、异常/慢请求筛选。
- Trace 详情：业务重建瀑布图 + Jaeger 采集瀑布图。Jaeger 不可用或租户不一致时隐藏采集视图。
- 「性能分析」：请求量、吞吐、错误率、平均、系统 P50/P95/P99、LLM/Tool/RAG/首 Token、慢请求排行。百分位来自授权租户窗口内全部 `duration_ms` 池。
- 评测任务详情、安全事件详情：存在真实 `trace_id` 才提供跳转。

## 4. 数据库与 Redis

迁移：`services/platform/alembic/versions/20261224_0004_platform_v4.py`

| 对象 | 说明 |
|---|---|
| `platform_traces.otel_trace_id` | 32 位 hex，可空。关联 Jaeger，不是业务主键 |
| `platform_traces.request_type` | CHAT / RAG / EVAL / DOC_PROCESS 等 |
| `platform_traces.execution_source` | CHAT / EVAL 等，区分线上与评测 |
| 索引 `ix_platform_traces_otel` | 按 OTel ID 查关联 |
| Copilot / Knowledge 表 | **无新迁移**。OTel ID 写在 `AgentRun.usage`、RetrievalLog.stages、任务 payload |

Trace 明细不复制进 PostgreSQL。Redis 没有为 V4 新增 Key；记忆提取仍用已有 `copilot:memory-extractions:v1`。

```mermaid
erDiagram
  platform_traces ||--o{ platform_spans : reconstructs
  platform_traces }o--o| jaeger_trace : otel_trace_id
  RuntimeEvent }o--|| platform_traces : rebuild
```

Jaeger 不是业务库表，上图只表示关联键。

## 5. 测试状态

| 项 | 状态 |
|---|---|
| 脱敏、Fail-open 导出、run_id ≠ OTel trace_id | 包内单元测试 |
| 系统 P95 不得用各服务 P95 平均 | `test_v4_observability.py` |
| Jaeger 解析与租户字段读取 | 单元测试 |
| Copilot 业务关联字段 | `test_v24_observability.py` |
| Collector 宕机不阻塞业务 | FailOpen 单测；未在本环境打满真实 Collector 故障注入 |
| 真实 Copilot→ERP 联调瀑布图 | 未在本环境宣称通过 |
| 真实模型 / 浏览器 E2E | 未执行 |
| 多租户 Platform 页面 | 后端 scope 已实现；浏览器未跑 |

## 6. 未完成 / 可接受局限

- 默认关闭 OTel，避免测试和未部署 Jaeger 时误开导出。
- 未接入 Redis 自动埋点包，避免为 V4 再加依赖；跨服务靠 HTTP W3C。
- Jaeger 内存存储重启即丢，4G 机器不默认上 Tempo + Grafana 全套。
- 采样会漏 Trace；Platform 性能页用业务重建样本，不受 OTel 采样影响。
- SSE 重连一定是新 HTTP Trace。
- 服务身份 JWT 仍未全面替代内部密钥。

## 7. 推荐提交说明（不要自动执行）

```text
feat(platform): 接入 OpenTelemetry 跨服务追踪与性能分析
```
