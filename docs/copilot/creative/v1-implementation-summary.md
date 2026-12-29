# Copilot AI 创作 V1 实现总结

配套学习指南：[v1-learning-guide.md](./v1-learning-guide.md)

V1 只交付**素材管理与基础设施**。不接入通义万相生图、不新增 Image Agent、不开发广告创作流程。现有 Chat / Agent / Harness / Skill / Memory / Workflow 未改核心路径。

## 做了什么

- 前端仍在 `apps/copilot`。侧栏「AI 创作」调整为：素材管理、图片生成、图片编辑、广告创作、创作历史。
- 后端仍在 `services/copilot`。新增独立素材模块，统一由 `MaterialService.ingest` 入库。
- 数据库仍是 Copilot PostgreSQL。Alembic `20261229_0026`。
- 文件落在可配置本地目录 `services/copilot/var/materials`，Git 已忽略。
- IAM 新增 `copilot:material:read|upload|update|delete`。菜单隐藏不能代替服务端鉴权。
- 通义万相相关环境变量已读取，`IMAGE_API_KEY` 可覆盖，默认回退 `DASHSCOPE_API_KEY`。Chat 模型配置未改。V1 **不会发收费生图请求**。

## 明确没有做

- 不调用 `wan2.6-t2i` / `wan2.6-image`。
- 不修改 Agent Runtime，不增加生图 Tool。
- 不把图片二进制写入聊天消息表。
- 不部署 MinIO / COS / OSS。接口已留，实现只有 Local。
- 图片编辑、广告创作仍是占位页。图片生成与创作历史见 V2。

## 关键设计

1. **素材按租户共享，收藏按用户隔离。** 不要把 DAM 做成私人网盘。
2. **来源类型只描述生产方式。** `UPLOAD` / `AI_GENERATED` / `AI_EDITED` / `AGENT_GENERATED`。模型参数、对话 ID、广告任务放到后续关联表，不堆进 `copilot_materials`。
3. **数据库存 object_key，不存绝对路径。** 后续换 COS 时记录不用搬家。
4. **先写文件再写库；失败删文件。永久删除先提交库再删文件。** 文件与数据库不在同一事务，必须接受短暂孤儿文件，并在预览时识别文件丢失。
5. **缩略图在上传时生成。** 网格禁止直接加载原图。
6. **未来对话引用 `material_id`。** 聊天消息只存引用，按权限取图。

## 后续接入方向（未实现）

```text
Copilot Chat
    ↓
Intent / Agent / Harness
    ↓
Image Generation Tool
    ↓
Creative Service
    ↓
MaterialService.ingest(source_type=AGENT_GENERATED)
    ↓
Storage Provider
```

V2 应直接调用 `MaterialService.ingest`，不要再写一套存文件逻辑。

## 验证结果（不得把 Mock 写成真实验收）

### 单元测试

`uv run pytest tests/test_v1_materials.py -q`：**通过**。覆盖图片嗅探（PNG/JPEG/WebP）、超限拒绝、路径穿越、缺文件元数据、无权限 403、配置不泄露 API Key。

### 集成测试

`COPILOT_TEST_DATABASE_URL=.../neorvion_copilot_test` 后 `pytest tests/test_v1_materials_postgres.py -q`：**4 passed**。覆盖上传三格式、收藏、分类、软删/恢复/永久删除并清文件、跨租户 404、记录在文件丢、库提交失败回滚磁盘。空分类导航回归：创建后 `material_count=0` 仍出现在 nav。

### 浏览器端到端（本机 8015 Shell + 8013 Copilot，账号 123@qq.com，租户「测试1」OWNER）

| 场景 | 结果 |
| --- | --- |
| 菜单结构与占位文案（图片生成/编辑明确未生图） | 通过 |
| 空态、上传 PNG/JPEG/WebP、网格缩略图、尺寸与大小 | 通过（上传走已登录会话打真实 API，页面刷新后可见） |
| 新建分类 API 200；空分类导航 | 先失败后修复：OUTER JOIN + 租户 WHERE 把空分类滤掉，已改为两次查询 |
| 浅色 DAM 工作台 | 通过 |
| 列表切换、右侧详情点击、收藏/回收站 UI 操作 | BLOCKED：Wujie iframe 重载后事件无法稳定点到卡片 |
| Copilot 微应用深色跟随 | BLOCKED：Shell 已切深色，微应用未同步（iframe 降级后） |
| 对话回归完整走查 | BLOCKED：未在本轮完整发一条 Chat |

### 未验证

隐藏文件选择器的浏览器原生上传对话框；服务进程重启后再预览（存储目录已 gitignore，逻辑上可重启，本轮未杀进程）。
