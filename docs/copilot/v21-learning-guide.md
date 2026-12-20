# V21 学习指南：跨服务记忆共享与权限治理

配套实现说明：[v21-cross-service-memory.md](v21-cross-service-memory.md)

贯穿场景：**用户在 Copilot 里说「以后回答用中文，解释尽量通俗」；确认并授权 Knowledge 后，Knowledge 新会话按该偏好表达，但引用仍只来自知识库。撤销授权后，新请求立刻读不到。反过来，Knowledge 保存的偏好经确认后可被 Copilot 使用。**

V20 见 [v20-learning-guide.md](v20-learning-guide.md)。V21 不替代 V16/V17/V18/V20。

---

# 第一层：必学内容

## 1. 为什么 V20 还需要 V21

V20 解决的是「Copilot 自己能不能记住偏好」。  
记忆存在 Copilot 库里，按 `tenant_id + user_id` 隔离，Knowledge 看不到。

如果让 Knowledge 直连 Copilot 表，或复制一份记忆库，会同时打穿：

- 租户隔离
- 用户隔离
- 「用过 Knowledge ≠ 授权读取全部 Copilot 记忆」

V21 收成一句话：**记忆仍然只有一份，放在 Copilot 里；别的服务只能通过带双身份的 Memory API，按作用域和授权取走自己被允许的那几条。**

## 2. 什么是 Memory API

统一的内部 HTTP 接口，目前由 `services/copilot` 承载：

- `POST /api/v1/internal/memory/query` 给运行时用
- `POST /api/v1/internal/memory/candidates` 提交待确认候选

用户管理仍走原来的 `/api/v1/memories`。  
Copilot 自己可以本地调 `MemoryGateway`，但必须用同一套 Policy。

## 3. 什么是跨服务记忆共享

不是「两个服务共用一个 Redis 缓存」。  
是：同一租户、同一用户，把**明确允许共享的偏好**授权给另一个服务。

例如：

- `copilot.response.language` / `copilot.response.style`：用户授权后 Knowledge 可读
- `sales.analysis.currency`：默认仍只给 Copilot 销售业务

## 4. 什么是记忆作用域

| 作用域 | 含义 | 本版 |
|---|---|---|
| SERVICE_PRIVATE | 某租户、某用户、某服务私有 | 默认。V20 旧数据迁到这里 |
| USER_SHARED | 用户授权后，目录允许的服务可读 | 必须有授权 |
| TENANT_SHARED | 租户公共配置，独立表 | 需要 `memory:tenant:manage` |
| GLOBAL | 跨租户 | **拒绝** |

作用域由服务端目录决定，不允许 LLM 指定。

三个容易混的字段：

- `source_service`：记忆从哪来
- `owner_service`：SERVICE_PRIVATE 归谁
- `allowed_services` / grants：USER_SHARED 允许谁用

## 5. 为什么 Service Token 不能代替用户授权

Service Token 只证明「调用者是 Knowledge 这个服务」。  
它不能证明「现在代表的是张三而不是李四」。

所以内部 API 同时要：

1. `Authorization: Bearer <Service Token>`
2. `X-User-Authorization: Bearer <用户 Access Token>`
3. `X-Tenant-ID`

伪造请求体里的 `user_id` / `tenant_id` / `service_id` 无效。仅持有 Service Token 会 401。

## 6. 完整通俗流程

```mermaid
flowchart TD
    A["用户在 Copilot 说：以后用中文，解释通俗"] --> B["V20 异步提取"]
    B --> C["记忆管理页看到候选或 ACTIVE"]
    C --> D["用户确认，并授权 Knowledge"]
    D --> E["打开 Knowledge 新会话提问"]
    E --> F["Knowledge Memory Client 查询"]
    F --> G["Copilot Memory API 校验双身份"]
    G --> H["Policy 过滤后返回少量 ACTIVE"]
    H --> I["独立个性化 system 段"]
    I --> J["RAG 摘录和引用不变"]
    J --> K["用户撤销授权"]
    K --> L["下一轮 Knowledge 查询为空"]
```

撤销不能收回已经发给模型的历史内容。只能保证**新请求**不再读到。

## 7. Copilot → Knowledge 实操

假设 Copilot `8013`、Knowledge `8012`、IAM 已给 Knowledge 配置服务身份（Audience `neorvion-copilot`，Scope `memory:service:read`，资源 `service=knowledge`），并已执行迁移 `20261220_0024`。

1. 同一租户、同一用户登录 Copilot。
2. 对话：`以后回答问题时，默认使用中文，解释尽量通俗。`
3. 等待 V20 提取任务完成（真实 Worker 本轮未验收）。
4. 打开 `/memories`，确认记忆。
5. 打开「跨服务共享记忆」，点「授权 Knowledge」，并对该条点「授权 Knowledge」。
6. 打开 Knowledge 新会话，问一个知识库能回答的问题。
7. 看 SSE `memory` 事件中的 `used_memory_ids` / `used_memory_versions`。
8. 确认引用列表仍只来自知识库摘录。
9. 撤销共享，再开新会话，`memory` 事件应为空或 denied/degraded。

## 8. Knowledge → Copilot 实操

1. 在 Knowledge 问答页输入偏好，点「保存为回答偏好」。
2. 调用 `POST /api/v1/memory-preferences`，统一 API 创建 CANDIDATE。
3. 到 Copilot 记忆管理确认。
4. 授权 Copilot（分享时会同时保留 Copilot 可读）。
5. 新建 Copilot 对话，检查 Envelope `used_memory_ids`。
6. 换另一个用户，不应读到该记忆。

## 9. 面试题与通俗回答

**Q1：为什么不让 Knowledge 直接读 Copilot 的记忆表？**  
A：那样会绕过租户守卫、用户隔离和授权。共享必须经过 Policy。

**Q2：Service Token 有租户白名单，为什么还要用户 Token？**  
A：白名单只说明服务能进哪家企业，不能说明此刻代表哪个员工。

**Q3：关闭跨服务共享会不会删掉 Copilot 记忆？**  
A：不会。那是另一个开关。关闭后其他服务新请求读不到 USER_SHARED；Copilot 本地私有记忆仍可用。

**Q4：为什么不用 Redis 缓存查询结果？**  
A：撤销、删除、撤权必须尽快生效。缓存会把已经无权的记忆继续泄漏出去。

**Q5：CANDIDATE 为什么不能进 Prompt？**  
A：那是待确认猜测。只有 ACTIVE 才能影响表达，且不能当 ERP 事实或权限证明。

**Q6：租户管理员能不能看员工私人记忆？**  
A：不能。`memory:tenant:manage` 只管 `copilot_tenant_memories`，Repository 仍按当前用户过滤私人表。

**Q7：Memory API 挂了怎么办？**  
A：问答继续。返回空记忆并记录降级原因。禁止用更高权限身份重试 401/403。

**Q8：记忆能不能当 IAM 角色或知识库引用？**  
A：不能。`user.profile.role` 只是用户自述；Knowledge 引用仍只来自检索 Chunk。

---

# 第二层：核心源码

## 2.1 修改前 / 修改后架构

修改前：

```text
Copilot Chat → load_memory_context → MemoryRepository(tenant,user) → PostgreSQL
Knowledge Chat → Retrieval → RAG Prompt
```

修改后：

```text
Knowledge / 其他服务
    → MemoryClient
    → Memory API（双 Token）
    → MemoryAccessPolicy
    → MemoryGateway
    → MemoryRepository / MemoryApplyService
    → PostgreSQL

Copilot 本地：ContextBuilder → MemoryGateway（同一 Policy，不走 HTTP）
```

## 2.2 数据库 ER

见实现说明第 4 节。关键约束：ACTIVE/CANDIDATE 唯一索引包含 `scope + owner_service`。USER_SHARED 的 `owner_service` 必须是空字符串，避免 PostgreSQL NULL 破坏唯一性。

## 2.3 数据生命周期

1. 提取或候选提交 → CANDIDATE 或（显式且目录允许时）ACTIVE  
2. 用户确认 → ACTIVE，旧 ACTIVE → SUPERSEDED  
3. 授权共享 → scope=USER_SHARED + grant ACTIVE  
4. 运行时 query → 只返回 ACTIVE 且通过 Policy  
5. 撤销 grant / 关共享开关 → 新 query 为空  
6. 删除 → DELETED 墓碑，旧任务不得复活  
7. 租户公共记忆走独立表，不能从个人记忆自动提升

## 2.4 Redis

未新增。V20 提取队列照旧。查询直接打 PostgreSQL。

## 2.5 完整真实调用链

| 步骤 | 输入 | 处理 | 输出 |
|---|---|---|---|
| `get_memory_dual_context` | Service JWT + 用户 JWT + X-Tenant-ID | 验签、Audience、租户、快照 | `MemoryCaller` |
| `MemoryGateway.query` | task_type / keys / budget | Policy 过滤 ACTIVE | `MemoryContextItem[]` |
| `MemoryGateway.submit_candidate` | key/content/request_id | 规范化、注入检查、幂等、强制 CANDIDATE | `{memory_id, idempotent}` |
| `ChatService._load_memories` | 用户 Token、tenant | Client；失败降级 | SSE `memory` |
| `load_memory_context` | Copilot TenantContext | 本地 Gateway | Envelope memories |

## 2.6 权限判断顺序

见 `can_query` → `can_read_item`。HTTP 入口先做双 Token，再进 Policy。

## 2.7 事务与并发

- 候选写入：`lock_key_rows(memory_key, scope, owner_service)` + 部分唯一索引
- 幂等：`copilot_memory_candidate_idempotency`
- 确认：仍锁同一命名空间行，SUPERSEDE 旧 ACTIVE
- 授权撤销：下一查询读 grant 表，无结果缓存

## 2.8 最值得学习的文件（阅读顺序）

1. `services/copilot/app/memory/policy.py` — 授权矩阵
2. `services/copilot/app/memory/gateway.py` — 查询/候选统一入口
3. `services/copilot/app/api/deps.py` `get_memory_dual_context` — 双身份
4. `packages/python/neorvion_memory/neorvion_memory/client.py` — 降级与禁止盲重试
5. `services/knowledge/app/services/chat.py` — 真实读写闭环

---

# 第三层：深入研究

## 3.1 跨租户隔离

Repository 构造时绑定 `tenant_id`。用户 Token 的快照必须属于该租户。Service Token 的 `tenant_scope` 必须包含该租户。切换租户不会复用记忆。

## 3.2 服务身份 + 用户身份

IAM `authorize_claims` 可复核吊销与凭据轮换。Copilot 在配置了 `IAM_AUTHORIZE_URL` 时回源校验 Service Token。用户成员关系走 Redis 快照；用户退出租户后快照会失败。

## 3.3 撤销一致性

无查询缓存。关闭共享开关或 REVOKED grant 后，新的 `query` 立刻过滤掉 USER_SHARED。已经进入上一轮 Prompt 的内容无法撤回。

## 3.4 幂等、冲突、并发

同一 `request_id` 重复提交返回 `idempotent=true`。跨服务候选 `force_candidate=True`，不能覆盖用户已确认的 ACTIVE。不同 scope/owner 的同一 Key 可以共存，读取时服务私有优先于共享，再才是租户默认。

## 3.5 故障降级

Memory API 超时：Knowledge/Copilot 继续回答，记 `degrade_reason`。401/403 不重试、不升级身份。未配置服务密钥时查询返回空记忆。

## 3.6 独立 Memory Service 的演进条件

出现第三个消费者、Copilot 发布周期被记忆需求拖住、或需要独立容量隔离时，再把 `MemoryGateway` + 表迁到 `services/memory`。Client 与 DTO 已经在共享包里，迁移成本可控。

## 3.7 性能

当前每次问答同步查 PostgreSQL，条数限制 8 以内、Token 预算约 400。后续若要缓存，必须按用户+服务+授权版本失效，且撤销时主动删 Key。现在刻意不做。
