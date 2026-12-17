# 0014：统一上下文、Token Budget、任务摘要与 Query Rewrite（V18）

- 状态：V18 源码落地；真实 PG / 浏览器 / 模型仍 BLOCKED
- 日期：2026-12-17
- 范围：Copilot Context Builder、ContextEnvelope、Token Budget、任务级摘要、知识检索改写、Context Snapshot、前端调试卡
- 关联：[0006](0006-context-memory-management.md)、[0012](0012-execution-context-memory-architecture.md)、[0013](0013-business-task-short-term-memory.md)
- 版本文档：[v18-context-engineering.md](../v18-context-engineering.md)、[v18-learning-guide.md](../v18-learning-guide.md)

本次不实施跨会话长期记忆、自动记忆提取、向量库、跨服务记忆中心、普通 Chat PostgresSaver。

## 1. V17 之后还缺什么

V17 解决了「这轮在办哪件事」。模型真正读到的仍可能是：

1. 预检先装整段会话，任务确定后再裁一次，中间窗口不一致。
2. Token 用 `(len+2)//3`，中文会低估。
3. Intent / Skill / Single / Specialist 各自再截一段。
4. 「那超过5万呢」直接拿去检索 Knowledge，召回对不上上轮制度。
5. 没有可审计的「本轮读了哪些消息、用了哪个摘要、改写没有」。

## 2. 本轮仍然存在的复杂点

| 编号 | 问题 | 当前处理 | 剩余 |
|---|---|---|---|
| Q18-1 | 预检事务里打模型会拖住 Session | 摘要与改写默认规则/抽取，不在请求路径调用 LLM | 长会话 LLM 摘要需离线或独立短事务 |
| Q18-2 | Fake Session 无摘要表 | 摘要/快照写入失败即降级，不阻断 Chat | 真 PG 上才验证并发 GENERATING |
| Q18-3 | Knowledge 无 Task | Copilot 改写后只替换 `search_knowledge.query` | Knowledge Chat 仍独立 |
| Q18-4 | 调试 SSE 走同一条流 | 仅 `copilot:governance:read` 才 emit / 详情返回 | 有权限的人仍能看到本会话预算数字 |
| Q18-5 | 真实窗口因模型而异 | 配置 `context_window_tokens` + 提供商保守值 | 未接 tokenizer 依赖，精确计数仍是估算 |

## 3. 四份上下文各记什么

- **ContextEnvelope**：本轮任务相关材料及来源。
- **PreparedExecutionContext**：HTTP 预检交给后台执行器的约束契约（v18）。
- **LangGraph State**：一次 Graph 调用内存中的 messages / tool_rounds。
- **Checkpoint**：普通 Chat 仍无；独立 Workflow 才有。

不得把 Envelope 再序列化成第二份执行契约，以免重演 V16 上下文丢失。
