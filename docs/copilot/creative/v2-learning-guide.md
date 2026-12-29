# Copilot AI 创作 V2 学习指南：真实生图与异步任务

配套总结：[v2-implementation-summary.md](./v2-implementation-summary.md)

贯穿场景：**运营在图片生成页写一句商品提示词，点开始生成；接口马上返回本地任务 ID。关掉页面后后台仍去通义万相排队。出图后系统下载图片、写入 V1 素材库。刷新页面或打开创作历史，能看到同一条任务、Prompt、失败原因和素材缩略图。另一家企业即使猜到任务 ID 也看不到。**

V2 没有图片编辑，没有对话里的生图 Tool。Chat 还是原来的 Chat。

代码以当前仓库为准。单元测试覆盖 Provider 标准化和权限。PostgreSQL 集成测试在配置了 `*_test` 库时可跑。真实 `wan2.6-t2i` 按张计费，需要人工授权后再点一次 `n=1`。

---

# 第一层：必学内容

## 1. 业务背景

V1 已经能上传、预览、回收站。V2 要解决的是另一件事：把一次可能要等几十秒、可能失败、可能部分成功的收费生图，变成可恢复的企业内部任务。

如果页面一直卡住等阿里云，用户关标签页任务就丢。如果把生图塞进对话 Agent 队列，一次出图会堵住普通问答。如果供应商说成功就算成功，临时 URL 过期后素材库是空的。

所以 V2 把「向用户收单」和「向模型要图」拆开：用户得到本地任务；Worker 去跑第三方；入库成功才算本地成功。

## 2. 通俗流程

```mermaid
flowchart TD
    A["用户点开始生成"] --> B["IAM copilot:creative:generate"]
    B --> C["校验 Prompt / 尺寸 / 数量 / 密钥 / 额度"]
    C --> D["PostgreSQL 插入 PENDING"]
    D --> E["HTTP 立即返回本地 task_id"]
    E --> F["Redis LPUSH 唤醒 Worker"]
    F --> G["Worker 租约领取"]
    G --> H{"已有 provider_task_id?"}
    H -->|否| I["POST 万相异步创建"]
    I -->|受理| J["保存 provider_task_id = RUNNING"]
    I -->|4xx / 内容安全| K["FAILED"]
    I -->|超时且不确定| L["SUBMISSION_UNKNOWN 不重提"]
    H -->|是| M["GET /tasks/id"]
    J --> M
    M -->|还在跑| N["过几秒再查"]
    M -->|供应商成功| O["IMPORTING 下载图片"]
    O --> P["MaterialService.ingest AI_GENERATED"]
    P --> Q["写 copilot_creative_task_results"]
    Q --> R["SUCCEEDED 或 PARTIAL_SUCCESS"]
    E --> S["前端每 2 秒查本地任务"]
    S --> T["终态后停止轮询"]
```

## 3. 真实源码调用链

### 创建任务

| 步骤 | 位置 | 做什么 |
|---|---|---|
| 前端提交 | `apps/copilot/src/pages/ImageGenerationPage.tsx` | `client_request_id = ui-{uuid}`，不编造进度百分比 |
| 鉴权 | `app/api/deps.py` `CreativeGenerateContext` | `creative:read` + `creative:generate` |
| 业务 | `CreativeService.create` | 参数校验 → 幂等查找 → 密钥/RPM/并发 → 插入 PENDING |
| 唤醒 | `enqueue_creative_task` | Redis `LPUSH copilot:creative:v2`；失败只打日志 |
| 响应 | `POST /api/v1/creative/generations` | 返回本地任务，不包含第三方临时 URL |

### 后台执行

| 步骤 | 位置 | 做什么 |
|---|---|---|
| 循环 | `app/tasks/creative_worker.py` `run_creative_loop` | BRPOP；空则 SQL 扫描到期未完成任务 |
| 单步 | `CreativeRunner.tick` | `SELECT ... FOR UPDATE` 占租约；网络请求不包在同一事务里 |
| 提交 | `DashScopeImageProvider.submit_generation` | `POST .../generation` + `X-DashScope-Async: enable` |
| 查询 | `get_task` | `GET /tasks/{id}`，解析 `choices[].message.content[].image` |
| 入库 | `_import` | SSRF 校验后下载，再 `MaterialService.ingest` |
| 关联 | `copilot_creative_task_results` | `(tenant_id, task_id, output_index)` 唯一，防重复入库 |

### 前端状态

浏览器只打 Copilot。`refetchInterval` 在终态（含 `SUBMISSION_UNKNOWN`）后停止。切租户 Query key 带 `tenantId`。关闭浏览器不影响 Worker。

## 4. 表结构

```mermaid
erDiagram
    copilot_creative_tasks ||--o{ copilot_creative_task_results : task_id
    copilot_creative_tasks ||--o{ copilot_creative_task_events : task_id
    copilot_materials ||--o{ copilot_creative_task_results : material_id

    copilot_creative_tasks {
        bigint id
        bigint tenant_id
        bigint created_by
        string status
        string provider_task_id
        string client_request_id
        string trace_id
        jsonb parameters
        timestamptz lease_until
        timestamptz poll_after
        timestamptz archived_at
    }
    copilot_creative_task_results {
        bigint task_id
        bigint material_id
        int output_index
    }
```

约束要点：

- 任务 `(tenant_id, client_request_id)` 唯一：同一客户端重试不会插两条。
- 结果外键是 `(tenant_id, task_id)` 和 `(tenant_id, material_id)`，不能跨租户挂素材。
- 结果对素材 `ON DELETE RESTRICT`：删历史默认只归档任务。
- 事件表记录 CREATED / SUBMITTED / FAILED 等，给对账用。

## 5. Redis 与恢复

| Key | Value | TTL | 作用 |
|---|---|---|---|
| `copilot:creative:v2` | `{tenant_id}:{task_id}` 列表 | 无（队列） | 唤醒 Worker |
| `copilot:creative:rpm:{tenant}:{user}` | 计数 | 60s | 用户 RPM；Redis 挂了就返回未超限，改用 PostgreSQL 计数 |

恢复：

1. 页面关掉：任务在库里，Worker 继续。
2. 进程重启：`scan_recoverable_creative_tasks` 捞 `PENDING/SUBMITTING/RUNNING/IMPORTING` 且租约、`poll_after` 到期的行。
3. 已有 `provider_task_id`：只 `get_task`，不重新 POST。
4. Redis 入队失败：扫描 SQL 仍能捡起来。
5. `SUBMISSION_UNKNOWN`：**不进入扫描**，避免当成普通失败重提。

多 Worker：`lease_owner` + `lease_until`。别人未到期的租约直接跳过。

## 6. Provider 与第三方幂等

`ImageProvider` 只暴露 `submit_generation` / `get_task`。业务禁止解析 DashScope 原始 JSON。

本版只有 `DashScopeImageProvider`。

提交分类：

| 情况 | 本地处理 |
|---|---|
| 200 且有 `task_id` | `ACCEPTED`，保存 ID |
| 4xx / 内容安全码 | `REJECTED` → `FAILED` |
| ConnectTimeout | 可重试，回到 `PENDING` |
| ReadTimeout / 网络错误 / 5xx / 无 task_id | `UNKNOWN` → `SUBMISSION_UNKNOWN` |

官方异步创建没有我们可控的、可证明「同一次点击只计一次费」的幂等键。因此**不得宣称完全避免重复计费**。不确定时留给人工，不要赌第二次 POST。

## 7. 下载与自动入库

第三方结果 URL 很快失效，所以供应商成功后立刻下载。

- 只允许 HTTPS，域名后缀 `aliyuncs.com` / `aliyun.com` / `dashscope.com`
- 拒绝 IP、内网解析、凭据、非 443 端口
- 跟随重定向前再次校验
- 体积上限复用 `MATERIAL_MAX_UPLOAD_MB`
- 下载失败优先重试下载，不重新生图
- 多图：部分入库成功记 `PARTIAL_SUCCESS`

前端展示走 `GET /api/v1/materials/{id}/preview` 的 blob，不长期依赖 OSS 临时链。

## 8. 权限、额度、可观测性

| 权限 | 作用 |
|---|---|
| `copilot:creative:read` | 模型能力、任务详情、历史 |
| `copilot:creative:generate` | 创建、重试、取消、归档 |

另有用户 RPM（默认 6/分钟）、租户并发（默认 3）、单次 `n` 上限 4。

任务记录：模型名、n、`duration_ms`、`trace_id`、供应商 `request_id`、内容安全文案。`usage` 只收录供应商返回字段，并标 `estimated: false`。没有可靠单价就不写费用。

现有租户要跑：

```bash
uv run --directory services/iam python -m app.scripts.seed_permissions
```

然后重新登录。

## 9. 最值得读的文件

1. `services/copilot/app/services/creative.py` — 状态机、不确定提交、入库
2. `services/copilot/app/images/dashscope.py` — 万相异步协议，不是 Chat Completions
3. `services/copilot/app/tasks/creative_worker.py` — Redis 唤醒 + PG 扫描
4. `services/copilot/app/images/download.py` — SSRF 与下载上限
5. `apps/copilot/src/pages/ImageGenerationPage.tsx` — 三栏工作台与阶段状态

## 10. 实际操作

```bash
# 迁移
uv run --directory services/copilot alembic upgrade head

# 权限
uv run --directory services/iam python -m app.scripts.seed_permissions

# 单测
uv run --directory services/copilot pytest tests/test_v2_creative.py tests/test_v1_materials.py -q

# 集成（库名必须以 _test 结尾）
uv run --directory services/copilot pytest tests/test_v2_creative_postgres.py -q

# 前端菜单
pnpm --filter copilot exec vitest run src/components/Sidebar.test.tsx
```

真机最小验收（会计费，只做 1 张）：

1. `.env` 配好 `IMAGE_API_KEY` 或可回退的 `DASHSCOPE_API_KEY`
2. 打开 `/image-generation`
3. Prompt 写商品图，尺寸 `1280*1280`，数量 1
4. 点开始生成，记下返回的任务 ID
5. 刷新页面，任务仍在；完成后素材管理出现 `AI生成` 来源
6. `/creative-history` 能看到 Prompt、耗时、素材链接

## 11. 面试题

**Q1：为什么 HTTP 不能一直等到出图？**  
A：万相是异步任务，可能几十秒。连接断开后用户无法恢复。本地先落库，才能刷新、关页、重启后端。

**Q2：供应商成功了为什么本地还是 IMPORTING？**  
A：成功只代表对方生成了临时文件。我们要下载、验图、写盘、写素材行、写关联。任一步失败，用户在素材库里什么都没有。

**Q3：为什么 SUBMISSION_UNKNOWN 不重试提交？**  
A：请求可能已经在对方入账，只是响应丢了。再 POST 一次就是第二次计费。没有可靠幂等键时，宁可停住给人看。

**Q4：Redis 挂了生图会丢吗？**  
A：不会作为权威状态。入队失败任务仍是 PENDING。Worker 定期按 `poll_after` / 租约从 PostgreSQL 捞回。

**Q5：多 Worker 怎样避免重复提交？**  
A：`FOR UPDATE` 加上 `lease_owner`。未到期且不是自己的租约直接返回。已有 `provider_task_id` 的任务只查询。

**Q6：下载失败为什么不重新调用生图接口？**  
A：图很可能已经生成并计费。正确动作是对已返回的 URL 重试下载。URL 失效再标失败，留给人工决定是否重新生成（那是一次新的 `client_request_id`）。

**Q7：对话以后要生图，页面逻辑能直接搬过去吗？**  
A：不能把页面当业务层。Agent Tool 应调用同一个 `CreativeService`，拿 `creative_task_id` 和 `material_id`。V2 没有做 Tool，但接口已经按这个切。

**Q8：删除创作历史会删掉已经用在别处的图吗？**  
A：默认不会。归档只标 `archived_at`。结果表引用素材时是限制删除。素材仍走 V1 回收站。
