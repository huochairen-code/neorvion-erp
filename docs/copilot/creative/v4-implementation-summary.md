# Copilot AI 创作 V4 实现总结

配套学习指南：[v4-learning-guide.md](./v4-learning-guide.md)

V4 把 ERP 商品资料、Chat LLM 文案、V2 文生图、V3 图片编辑和 V1 素材库组合成广告创作业务。不投放外部广告平台，不改 LangGraph / Agent Runtime，不注册对话 Tool。

## 做了什么

- 路由 `/ads` 三栏工作台，替换 ComingSoon。
- `AdvertisingService`：创建作品 → LLM 方案 → 用户确认 → `CreativeService` 生图/编辑。
- Alembic `20261229_0029`：`copilot_advertising_projects` + `copilot_advertising_revisions`。
- ERP 只通过现有 `ErpApiClient.get` 读 `/api/v1/products`，保存商品快照，不建跨库外键，不存 Access Token。
- 无参考图走 `wan2.6-t2i`；有素材 ID 走 `wan2.6-image`。
- IAM：`copilot:advertising:read|create|update`。商品读取、生图、编辑权限单独校验。
- 导出 ZIP：文案 JSON/TXT + 已入库图片。

## 明确没有做

- Amazon / Meta / Google 真实投放、账户和预算。
- 海报画布、视频广告、Advertising Agent、对话 Tool。
- 自动改 ERP 商品资料。
- 本轮不默认执行收费真机调用。

## 关键设计

1. **两阶段。** 文案失败不消耗图片额度。确认后才创建 CreativeTask。
2. **方案版本。** 确认后的修改生成新 revision，不把新文案挂到旧任务。
3. **状态独立。** 广告状态 ≠ 图片任务状态。图片失败保留文案。
4. **平台预设只是风格。** 不代表已接入投放 API 或保证合规。
5. **组合预览是前端排版。** 原始图片没有烧录文案。

## 验证结果

### 单元测试

`pytest tests/test_v4_advertising.py tests/test_v3_creative.py tests/test_v2_creative.py tests/test_v1_materials.py`：**33 passed**。V4 覆盖 JSON/Markdown 解析、夸大宣传与预设长度、快照去密钥、无权限 403、options。

### 集成测试

`COPILOT_TEST_DATABASE_URL=.../neorvion_copilot_test` 后 `pytest tests/test_v4_advertising_postgres.py tests/test_v3_creative_postgres.py tests/test_v2_creative_postgres.py tests/test_v1_materials_postgres.py`：**18 passed**。V4 覆盖确认前不调用供应商、重复确认不重复提交、ERP 快照与跨租户拒绝、无 `product:read` 拒绝、参考图走 `IMAGE_EDIT`、图片失败保留文案并可单独重试。

IAM `test_material_permissions.py` 与 Copilot Sidebar vitest 已覆盖广告权限与导航。Alembic `20261229_0029` 已升级；`seed_permissions` 新建 3 条 `copilot:advertising:*`。

### 真实模型

未默认执行。须用户授权后：先手动商品生成文案，再确认单张 `n=1` 生图；有参考图时再编辑一次。重新登录后权限才生效。

## 未完成

- V5 对话广告 Tool。
- 真实 LLM / 万相计费联调。
- 被历史引用素材的清理策略（沿用 V3）。
