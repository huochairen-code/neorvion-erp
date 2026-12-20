# V21：跨服务记忆共享与权限治理

日期：2026-12-20。仓库：`D:\learn\myProject\neorvion-erp`。

学习向导见 [v21-learning-guide.md](v21-learning-guide.md)。

V16 执行可靠性、V17 业务 Task、V18 Context Envelope、V20 自动提取仍然有效。V21 不把个人记忆自动提升为租户级或全局记忆，也不新建独立 Memory 微服务。

**本轮改 Copilot、IAM、Knowledge、Copilot/Knowledge 前端，以及共享包 `packages/python/neorvion_memory`。** 未引入独立 `services/memory`、新消息中间件或向量库。未新增 Redis 记忆结果缓存。

---

## 验收结论

| 问题 | 结论 |
|---|---|
| V20 是否已通过生产验收？ | **没有。** 真实 PostgreSQL、Redis Worker、真实 LLM、浏览器 E2E 仍为 BLOCKED。V21 在此基础上继续开发。 |
| V21 实际完成了什么？ | 统一 Memory API、Memory Access Policy、作用域、用户授权、Knowledge 读写闭环、共享 Client、IAM 记忆权限与候选专用 Scope。 |
| 现有 V20 记忆会不会自动给 Knowledge？ | **不会。** 迁移后默认 `SERVICE_PRIVATE` + `owner_service=copilot`。用户必须确认并授权。 |
| Service Token 能否代替用户？ | **不能。** 内部 API 必须同时校验 Service Token 与 `X-User-Authorization`。 |
| Redis？ | **未新增记忆结果缓存。** 继续复用 V20 提取队列。共享撤销必须立刻生效。 |
| 真实环境是否验收？ | **没有。** 确定性单测已通过；真实跨服务 HTTP、IAM 签发、PostgreSQL 升级、浏览器 E2E 均为 BLOCKED。 |

---

## 1. 开发前审查（以源码为准）

| 检查项 | 结果 |
|---|---|
| V20 表 | `copilot_user_memories` 等五张表存在；隔离 `tenant_id + user_id` |
| 用户 API | `/api/v1/memories*` 使用 `CopilotContext`，拒绝 SERVICE |
| IAM Service Token | 默认只允许 `:read` Scope；V21 仅额外放行 `memory:service:candidate` |
| Knowledge Chat | `ChatService.stream_answer` → `_build_messages` → `build_rag_messages` |
| Platform 导出 | Copilot/Knowledge 的 `/internal/platform` 不导出私人记忆表 |

V20 最小修复：无阻塞性缺陷需要借机重构。V21 将 `load_memory_context` 改为走同一套 Policy。

---

## 2. 通俗流程

```mermaid
flowchart TD
    U["同一租户同一用户"] --> C["Copilot 提取或 Knowledge 提交候选"]
    C --> P["PostgreSQL 写入 CANDIDATE 或 ACTIVE"]
    P --> M["记忆管理页确认"]
    M --> S["授权 Knowledge / Copilot"]
    S --> Q["消费者调用 Memory API 或本地 Gateway"]
    Q --> A["Service Token + 用户 Token + Policy"]
    A --> R["只返回有权 ACTIVE 记忆"]
    R --> L["独立个性化区域注入 LLM"]
```

---

## 3. 修改前与修改后

修改前：记忆只存在于 Copilot 数据库。Knowledge 问答看不到「默认中文」。SERVICE 身份不能调用用户记忆 API。

修改后：Copilot 承载统一 Memory API。Knowledge 用共享 Client 查询/提交。作用域、授权、目录白名单同时成立才可读。Memory API 失败时 RAG 和 Copilot 问答继续。

---

## 4. 数据库

迁移：`services/copilot/alembic/versions/20261220_0024_v21_cross_service_memory.py`。

| 变更 | 职责 |
|---|---|
| `copilot_user_memory_settings.cross_service_share_enabled` | 跨服务共享总开关，默认 false。关闭 ≠ 删除 |
| `copilot_user_memories.scope/source_service/owner_service/allowed_services` | 作用域、来源服务、私有归属、逐条允许名单 |
| 部分唯一索引改为命名空间 | `(tenant_id, user_id, memory_key, scope, owner_service)` 在 ACTIVE / CANDIDATE 上各一条 |
| `copilot_memory_share_grants` | 用户授权目标服务；撤销后新查询立即失效 |
| `copilot_tenant_memories` | 租户公共记忆独立表，禁止 `user_id=0` |
| `copilot_memory_candidate_idempotency` | `tenant+user+source_service+request_id` 幂等 |
| `copilot_memory_access_audits` | 只记 ID/动作/拒绝原因，不记正文和 Token |

现有数据：全部回填为 Copilot `SERVICE_PRIVATE`。不自动开放 Knowledge。

同一 `memory_key` 可以在 `SERVICE_PRIVATE(copilot)` 与 `USER_SHARED` 共存。GLOBAL 不落库。

```mermaid
erDiagram
    copilot_user_memory_settings ||--o{ copilot_user_memories : "同一 tenant+user"
    copilot_user_memories ||--o{ copilot_memory_share_grants : "授权读取 USER_SHARED"
    copilot_tenant_memories {
        bigint tenant_id
        string memory_key
        string status
    }
    copilot_user_memories {
        string scope
        string source_service
        string owner_service
    }
```

回滚：删除新增列/表，恢复 V20 的 `uq_copilot_user_memories_active_key`。

---

## 5. Redis

V21 **未新增**跨服务记忆结果缓存。

继续使用 V20：

| 项 | 值 |
|---|---|
| Key | `copilot:memory-extractions:v1` |
| 类型 | LIST |
| Value | `{tenant_id}:{user_id}:{job_id}` |
| 权限撤销 | 每次查询走 PostgreSQL + 授权表，不走结果缓存 |

IAM Token / 权限快照缓存仍由 `neorvion_security.SnapshotStore` 负责，不因此绕过撤权。

---

## 6. 真实源码调用链

### 6.1 Copilot 本地读取

1. `ContextBuilder.build_execution`
2. `app/memory/context.py` `load_memory_context`
3. `MemoryGateway.query` + `local_copilot_caller`
4. `MemoryAccessPolicy.can_query` / `can_read_item`
5. Envelope 记录 `used_memory_ids` / `used_memory_versions` / `memory_scopes` / `memory_source_services`

本地不走 HTTP，但过滤规则与跨服务 API 相同。

### 6.2 Knowledge 读取

1. `apps/knowledge` `streamConversationMessage`
2. `ChatService.stream_answer`
3. `ChatService._load_memories` → `neorvion_memory.MemoryClient.query_memories`
4. `POST /api/v1/internal/memory/query`（Service Token + `X-User-Authorization`）
5. `get_memory_dual_context` 验签双方身份
6. `MemoryGateway.query`
7. `build_rag_messages(..., memory_text=...)` 独立 system 段
8. SSE `memory` 事件只返回 ID/版本/耗时，不含正文

API Key 与 SERVICE 身份默认不读个人记忆。

### 6.3 Knowledge 写入 → Copilot 使用

1. Knowledge「保存为回答偏好」
2. `POST /api/v1/memory-preferences`
3. `MemoryClient.submit_candidate`
4. `POST /api/v1/internal/memory/candidates` 写入 CANDIDATE
5. Copilot `/memories` 确认并「授权 Knowledge/Copilot」
6. Copilot 新会话 `load_memory_context` 可读 USER_SHARED

消费者不能指定 ACTIVE，不能自行提升 TENANT_SHARED / GLOBAL。

---

## 7. 权限判断顺序

`app/memory/policy.py`：

1. 拒绝 GLOBAL
2. 服务身份、租户范围、Audience（HTTP 入口）
3. 服务 Scope：`memory:service:read` 或 `memory:service:candidate`
4. 真实用户仍属于该租户
5. 用户 `memory:read` / `memory:manage`（本地 Copilot 兼容 `copilot:use`）
6. 共享总开关 + `copilot_memory_share_grants`
7. 目录 `readable_services` / `candidate_services`
8. 作用域、状态、owner_service 命名空间

服务授权和用户授权必须同时成立。

IAM 仅允许 SERVICE 申请 `:read` 或 `memory:service:candidate`。不得用该 Scope 覆盖正式记忆、ERP 写操作或权限管理。

---

## 8. 页面与 API

用户（`copilot:use`）：

- 原 V20 记忆 CRUD / 确认 / 删除 / 自动提取开关
- `PATCH /api/v1/memories/settings` 增加 `cross_service_share_enabled`
- `POST /api/v1/memories/grants`
- `POST /api/v1/memories/{id}/share`

租户公共记忆：

- `GET /api/v1/memories/tenant`
- `POST/DELETE /api/v1/memories/tenant` 需要 `memory:tenant:manage`
- 不能借此列出其他成员私人记忆

内部（双 Token）：

- `POST /api/v1/internal/memory/query`
- `POST /api/v1/internal/memory/candidates`

Knowledge：

- `POST /api/v1/memory-preferences`

---

## 9. 测试与真实环境

| 类型 | 结果 |
|---|---|
| 确定性 Policy / 评测集 `V21-MEMORY-SHARING-EVAL` | 已跑通（Mock/单元） |
| V20 回归 `test_v20_memory_extraction.py` | 已跑通 |
| Memory API 未登录/缺用户 Token | 已跑通 |
| IAM 权限目录与候选 Scope 例外 | 已跑通 |
| Knowledge 降级不改变 RAG 摘录 | 已跑通 |
| Copilot 记忆页 vitest | 已跑通 |
| 真实 PostgreSQL 迁移与并发 | BLOCKED（未配置 `COPILOT_TEST_DATABASE_URL`） |
| IAM 多服务真实签发 / 吊销 | BLOCKED |
| 真实模型 | BLOCKED |
| 浏览器 E2E | BLOCKED |
| 生产验收 | BLOCKED |

不得把上述单元测试写成「真实跨服务验收」。

---

## 10. 推荐阅读

1. `services/copilot/app/memory/policy.py`
2. `services/copilot/app/memory/gateway.py`
3. `services/copilot/app/api/deps.py` `get_memory_dual_context`
4. `packages/python/neorvion_memory/neorvion_memory/client.py`
5. `services/knowledge/app/services/chat.py` `_load_memories` / `save_preference`
