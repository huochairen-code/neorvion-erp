# Copilot AI 创作 V1 学习指南：企业素材库

配套总结：[v1-implementation-summary.md](./v1-implementation-summary.md)

贯穿场景：**运营把一张商品 PNG 上传到素材库，网格里看到缩略图，点开能预览和下载；删掉后进回收站，永久删除后磁盘文件也消失。另一家企业即使猜到素材 ID 也拿不到文件。**

V1 没有生图。通义万相配置只是「钥匙已经放进抽屉」，还没有开门。

代码以当前仓库为准。单元测试已覆盖类型校验、路径穿越和权限码。PostgreSQL 集成测试在配置了 `*_test` 库时可跑。浏览器深浅色主题与实际上传取决于本地四服务是否启动。

---

# 第一层：必学内容

## 1. 业务背景

企业以后会从很多入口产生图片：

1. 用户直接上传
2. AI 创作页生图
3. AI 图片编辑出新图
4. 广告任务出品
5. Copilot 对话里 Agent 生图
6. 对话引用已有素材
7. 对话生成结果自动入库

如果每个页面自己存文件，会出现：租户隔离不一致、路径穿越、原图把网格打爆、对话表被二进制撑爆、换对象存储时全盘重写。

V1 先把**唯一素材服务**做对。后面所有入口只调用它。

## 2. 通俗流程

```mermaid
flowchart TD
    A["用户打开素材管理"] --> B["IAM 校验 copilot:material:read"]
    B --> C{"动作"}
    C -->|上传| D["校验真实图片类型和大小"]
    D --> E["LocalStorageProvider 写入原图和缩略图"]
    E --> F["写入 copilot_materials"]
    F -->|库失败| G["删除已写入的文件"]
    C -->|网格| H["按租户查询并加载缩略图"]
    C -->|预览下载| I["再校验租户后读 object_key"]
    C -->|删除| J["status=DELETED 进回收站"]
    J --> K["永久删除：先提交库，再删文件"]
```

## 3. 上传、预览、下载的源码调用链

### 上传

| 步骤 | 位置 | 做什么 |
|---|---|---|
| 前端选文件 | `apps/copilot/src/pages/MaterialsPage.tsx` | `FormData` POST，超时 60s |
| 鉴权 | `app/api/deps.py` `MaterialUploadContext` | 需要 `copilot:material:read` + `upload` |
| 限流读入 | `app/api/v1/materials.py` `_read_upload` | 超过 `MATERIAL_MAX_UPLOAD_MB` 立即停 |
| 统一入库 | `MaterialService.ingest` | 后续生图也应走这里 |
| 验图 | `app/storage/images.py` `inspect_image` | 魔数 + Pillow，不信后缀 |
| 写盘 | `LocalStorageProvider.upload` | key = `tenants/{tenant_id}/materials/{uuid}.ext` |
| 写库 | `copilot_materials` | 存 object_key、宽高、checksum、source_type |

### 预览 / 下载

前端不用 `<img src="/static/...">`。本地目录不公开。`<img>` 走带 JWT 的 blob：

`fetchMaterialBlob` → `GET /api/v1/materials/{id}/preview` → `MaterialService.preview_path` → 优先缩略图，缺失则原图 → 再校验 object_key 中的 tenant_id。

下载走 `/download`，`Content-Disposition: attachment`。

## 4. 表结构

```mermaid
erDiagram
    copilot_material_folders ||--o{ copilot_materials : folder_id
    copilot_materials ||--o{ copilot_material_tag_relations : material_id
    copilot_material_tags ||--o{ copilot_material_tag_relations : tag_id
    copilot_materials ||--o{ copilot_material_favorites : material_id
    copilot_materials ||--o{ copilot_material_audits : material_id

    copilot_materials {
        bigint id
        bigint tenant_id
        bigint created_by
        string object_key
        string source_type
        string status
        datetime deleted_at
    }
    copilot_material_favorites {
        bigint user_id
        bigint material_id
    }
```

所有业务表都有 `tenant_id`。分类、标签外键是 `(tenant_id, id)` 复合键，不能跨租户点到别人的分类。收藏唯一约束是 `(tenant_id, user_id, material_id)`。

`source_type` 只说明怎么来的。不要把 prompt、模型名、conversation_id 塞进这一张表。

## 5. 文件存储与一致性

- Provider 接口：`upload / download / delete / exists / get_metadata`
- V1 实现：`LocalStorageProvider`
- 根目录：`MATERIAL_STORAGE_DIR`，默认 `services/copilot/var/materials`，已在 `.gitignore`
- 上传成功、提交失败：删除刚写的原图和缩略图
- 永久删除：先 `commit` 掉数据库行，再删文件。删文件失败会留下孤儿，预览返回 40491
- 记录在、文件丢了：详情 `file_available=false`，下载 404，页面不崩

## 6. 权限和多租户

| 权限 | 作用 |
|---|---|
| `copilot:material:read` | 列表、详情、预览、下载、收藏 |
| `copilot:material:upload` | 上传 |
| `copilot:material:update` | 改名、分类、标签、恢复 |
| `copilot:material:delete` | 回收站、永久删除、删分类 |

OWNER/ADMIN 通过目录全量拥有。OPERATOR 默认可读写删。VIEWER 只读。仓库角色默认可读。

现有租户要跑：

```bash
uv run --directory services/iam python -m app.scripts.seed_permissions
```

然后重新登录，刷新 IAM snapshot。前端 Query key 带 `tenantId`，切租户会 bump `epoch` 并重挂工作区。

猜 ID 无效：查询永远带 `tenant_id`，object_key 也校验租户前缀。

## 7. 最值得读的文件

1. `services/copilot/app/services/materials.py` — 唯一入库入口和一致性
2. `services/copilot/app/storage/local.py` + `keys.py` — 路径穿越防护
3. `services/copilot/app/storage/images.py` — 真类型、像素炸弹、缩略图
4. `services/copilot/app/models/material.py` — 租户复合外键
5. `apps/copilot/src/pages/MaterialsPage.tsx` — DAM 工作台，blob 预览

## 8. 页面操作与验证

1. IAM seed 后重新登录
2. 打开 Copilot → AI 创作 → 素材管理
3. 上传 PNG / JPEG / WebP
4. 网格与列表切换，点卡片看右侧详情
5. 收藏、改名、建分类、打标签
6. 删除进回收站，恢复，再永久删除
7. 图片生成 / 图片编辑页应写着「尚未接入」，不能出现假图

## 9. 异常与边界

- 改后缀的 `.png` 文本：40090
- 超过 20MB：40091
- 超大像素：40092
- `../`、绝对路径、跨租户 key：40093
- 无上传权限：40320
- 跨租户 ID：40490
- 库记录在、文件丢了：40491
- 空分类从导航消失：隔离守卫给 OUTER JOIN 的 Material 加上 `tenant_id` WHERE 后会变成内连接。`list_folders` 必须先查分类再单独 count。

20MB 与 Knowledge 文档上限一致，避免前端各业务各设一套。

## 10. 面试题

**Q1：为什么不把图片 base64 存进聊天消息？**  
A：消息表会膨胀，备份和检索变慢，权限模型也会和会话绑死。V1 规定未来只存 `material_id`，取图再鉴权。

**Q2：Storage Provider 和直接写磁盘有什么差别？**  
A：业务表只认 object_key。Local 今天能跑，COS/OSS 以后只换 Provider，不用迁业务字段。

**Q3：文件和数据库怎么保持一致？**  
A：它们不在一个事务里。上传采用「先盘后库、失败删盘」。永久删除采用「先库后盘、失败留孤儿」。预览必须能表达文件丢失。

**Q4：为什么缩略图要在上传时做？**  
A：网格一次几十张。如果每张都拉 8K 原图，浏览器和磁盘都会被拖死。

**Q5：菜单隐藏算权限控制吗？**  
A：不算。侧栏只改善体验。上传、删除、下载都在 Copilot API 里 `require_all`。

**Q6：UPLOAD 和 AI_GENERATED 为什么现在就要分？**  
A：V1 只产生 UPLOAD，但字段已经按生产方式分开。生成任务细节走后续表，避免把 Material 做成宽表。

**Q7：多租户最容易漏在哪？**  
A：预览 URL。如果把本地目录 nginx 公开，或允许客户端传路径，租户隔离会在文件层被打穿。本版预览走鉴权 API，key 还二次校验 tenant_id。

## 11. 后续接入方向

V1 **没有**实现下面这条链，也没有改 Agent Runtime：

```text
Copilot Chat → Intent / Agent / Harness → Image Generation Tool
    → Creative Service → MaterialService.ingest → Storage Provider
```

V2 生图时应：

1. 用已有 `IMAGE_*` 配置发请求
2. 拿到字节后调用 `MaterialService.ingest(..., source_type=AI_GENERATED)`
3. 对话消息只引用 `material_id`
4. 图片编辑产出新素材，不覆盖原 `object_key`
