# Copilot AI 创作 V2 实现总结

配套学习指南：[v2-learning-guide.md](./v2-learning-guide.md)

V2 在 V1 素材库之上交付**真实文生图、异步任务、自动入库和创作历史**。不开发图片编辑、广告创作、对话 Tool 或独立 Image Agent。Chat / LangGraph / Harness 未改执行路径。

## 做了什么

- 前端仍在 `apps/copilot`。`/image-generation` 三栏工作台；`/creative-history` 分页历史。图片编辑、广告创作仍占位。
- 后端仍在 `services/copilot`。`CreativeService` 是唯一生图业务入口；`DashScopeImageProvider` 对接 `wan2.6-t2i` 原生异步接口。
- 数据库仍是 Copilot PostgreSQL。Alembic `20261229_0027`。
- 独立 Redis 队列 `copilot:creative:v2` 只负责唤醒。PostgreSQL 是任务状态权威来源。
- 生图成功后立刻下载，调用 V1 `MaterialService.ingest(..., source_type=AI_GENERATED)`。不重复实现存盘、缩略图和元数据。
- IAM 新增 `copilot:creative:read|generate`。
- 进程内 `run_creative_loop` 随 API 启动（测试环境关闭）；也可 `python -m app.tasks.creative_worker`。

## 明确没有做

- 不接入 `wan2.6-image` 编辑。
- 不修改 Agent Runtime，不增加生图 Tool。
- 不把生图任务送进 LangGraph 或普通对话任务队列。
- 不接第二家图像供应商。
- 不重构 V1 素材管理页视觉。
- 不新增服务、端口、数据库或 Redis 实例。
- 本轮**没有默认跑收费真机调用**。有密钥时请人工触发单张 `n=1`。

## 关键设计

1. **HTTP 只创建本地任务。** `POST /api/v1/creative/generations` 校验后写入 `PENDING` 并返回本地 ID。页面轮询 Copilot，不直连阿里云。
2. **供应商 SUCCEEDED ≠ 本地成功。** 只有下载、`ingest`、结果行提交完成后才是 `SUCCEEDED` / `PARTIAL_SUCCESS`。
3. **提交结果不确定绝不重提。** ReadTimeout / 5xx / 缺 `task_id` → `SUBMISSION_UNKNOWN`。Worker 不再自动推进，用户可取消。不能宣称幂等到「绝不重复计费」。
4. **已有 `provider_task_id` 只查询不重提。** 进程重启从 PostgreSQL 扫描未完成任务。
5. **临时 URL 不对外暴露。** `_images` 只存在任务参数内部，API 输出会剥掉。前端用素材预览接口拿 blob。
6. **删除历史不删素材。** `DELETE` 只写 `archived_at`。结果表对素材是 `ON DELETE RESTRICT`。
7. **未来对话走同一服务。** 页面 / 历史重试 / 以后的 Agent Tool 都应调用 `CreativeService`，拿到 `creative_task_id`、状态和 `material_id`。

## 状态机

```text
PENDING → SUBMITTING → RUNNING → IMPORTING → SUCCEEDED
                                      ↘ PARTIAL_SUCCESS
                 ↘ FAILED
PENDING / SUBMISSION_UNKNOWN → CANCELLED
SUBMITTING 结果不明 → SUBMISSION_UNKNOWN（不自动重提）
```

## 验证结果（不得把 Mock 写成真实验收）

### 单元测试

`uv run pytest tests/test_v2_creative.py -q`：**通过**。覆盖尺寸与数量校验、SSRF 拒绝、DashScope 响应标准化、内容安全拒绝、API 剥掉临时 URL、无权限 403、只读不能生图。

### 集成测试

`COPILOT_TEST_DATABASE_URL=.../neorvion_copilot_test` 后 `pytest tests/test_v2_creative_postgres.py -q`：**6 passed**。覆盖幂等 `client_request_id`、跨租户 404、FakeProvider 成功入库 `AI_GENERATED`、提交不确定不重提、缺密钥、下载失败不重生图、第二 Worker 跳过租约。

### 真实模型

未默认执行。本地配置了 `IMAGE_API_KEY` 或 `DASHSCOPE_API_KEY` 后，请只手动生成 **1 张** `1280*1280` 做验收。

### 浏览器端到端

本轮以页面实现和 React Query 轮询为准。Wujie iframe 操作稳定性与 V1 相同，完整点击验收需在已登录 Shell 中人工走一遍。

## 未完成 / 留给后续版本

- V3 图片编辑（`wan2.6-image`）。
- V4 广告创作。
- V5 Copilot 对话 ImageGenerationTool。
- 生产对象存储 Provider。
- 供应商可靠幂等键（当前没有则保持 `SUBMISSION_UNKNOWN`）。
- 费用：仅记录供应商 `usage`；没有可靠单价时不虚构金额。
