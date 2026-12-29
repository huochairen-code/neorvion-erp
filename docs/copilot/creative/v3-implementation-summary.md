# Copilot AI 创作 V3 实现总结

配套学习指南：[v3-learning-guide.md](./v3-learning-guide.md)

V3 在 V2 统一创作任务上增加 **wan2.6-image 图片编辑、多参考图、素材派生关系**。不开发图层编辑器、广告流程或对话 Tool。Chat / LangGraph / Harness 未改执行路径。

## 做了什么

- 前端 `/image-editing` 三栏工作台；素材详情增加「AI 编辑 / 查看派生版本」；生图结果增加「继续编辑」；历史增加任务类型筛选与参考图。
- 仍走 `CreativeService` + 同一 Worker / Redis 队列 / 租约恢复。新增 `POST /api/v1/creative/edits` 与 `GET /api/v1/creative/lineage/{material_id}`。
- `DashScopeImageProvider.submit_edit`：异步同一路径，`enable_interleave=false`，参考图以服务端 Base64 data URL 发送。
- Alembic `20261229_0028`：`IMAGE_EDIT` 任务类型 + `copilot_creative_task_inputs`。
- 结果 `MaterialService.ingest(..., AI_EDITED)`，不覆盖原 `object_key`。
- IAM `copilot:creative:edit`。进行中的编辑任务禁止软删源素材；被任务引用的素材禁止永久删除。

## 明确没有做

- 图文混排（`enable_interleave=true`）。
- 画笔、蒙版、自由裁剪。
- 广告创作、对话编辑 Tool、独立 Image Agent。
- 不把完整 Base64 写入 PostgreSQL、Redis、日志或错误响应。
- 本轮不默认执行收费真机调用。

## 关键设计

1. **前端只传 material_id。** 后端读 Storage、校验、必要时压 JPEG / 去透明，再编码。供应商访问不到本机文件和鉴权预览接口。
2. **派生关系只维护一套。** `CreativeTaskInput` 记录全部参考图顺序与 PRIMARY/REFERENCE；版本树由「结果素材 ← 任务 PRIMARY 输入」查询，不另加 `parent_material_id`。
3. **原图不可变。** 每次编辑新文件、新 Material。失败不改源素材。
4. **快捷指令只是 Prompt 模板。** 不宣称精确局部编辑一定成功。
5. **4 核 4G：** 参考图编码全局 Semaphore(1) + `asyncio.to_thread`。

## 验证结果

### 单元测试

`pytest tests/test_v3_creative.py tests/test_v2_creative.py tests/test_v1_materials.py`：**24 passed**。V3 覆盖编辑参数、PNG 去透明、DashScope 编辑请求结构、无权限 403、有权限可进入校验。

### 集成测试

`COPILOT_TEST_DATABASE_URL=.../neorvion_copilot_test` 后 `pytest tests/test_v3_creative_postgres.py tests/test_v2_creative_postgres.py tests/test_v1_materials_postgres.py`：**15 passed**。V3 覆盖单图编辑入库且原图保留、两图顺序与跨租户拒绝、过小图拒绝、进行中任务禁止删除源素材、缺文件与编辑失败保留原图、连续编辑分支派生。

### 真实模型

未默认执行。请先按 V2 手册做 1 张文生图，再对同一张素材做 1 次 `n=1` 编辑。

### 浏览器

页面与路由已接上。完整点击依赖已登录 Shell 会话。

## 未完成

- V4 广告创作。
- V5 对话 Image Tool。
- 被历史引用素材的受控解绑/清理。
- 真实 wan2.6-image 计费验收。
