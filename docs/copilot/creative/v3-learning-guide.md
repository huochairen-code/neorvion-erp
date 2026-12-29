# Copilot AI 创作 V3 学习指南：图片编辑与素材派生

配套总结：[v3-implementation-summary.md](./v3-implementation-summary.md)

贯穿场景：**运营在素材库点一张商品图「AI 编辑」，也可以再选一张场景图作参考。写「保留商品，换成森林背景」。接口马上返回本地任务 ID。后台把本地文件读出来、去透明、编成 Base64 发给 wan2.6-image。出图后是一张新素材，原图还在。点新图可以继续编辑，形成分支版本。**

快捷指令只是填 Prompt，不是 Photoshop。精确抠图、画笔、蒙版本版没有。

---

# 第一层：必学内容

## 1. 业务背景

V2 解决「空手套白图」。V3 解决「已有图怎么改，还不弄丢原件」。

如果把编辑做成另一套队列，恢复、幂等、不确定提交又要写一遍。如果前端直接传 Base64，网关和浏览器会撑爆。如果用预览 URL 给阿里云，对方打不开带 JWT 的 localhost。

所以 V3 仍然创建 `CreativeTask`，只是 `task_type=IMAGE_EDIT`，输入改成 material_id 列表。

## 2. 文生图 vs 图片编辑

```mermaid
flowchart LR
    subgraph v2 [V2 文生图]
    A1["Prompt"] --> B1["wan2.6-t2i"]
    B1 --> C1["ingest AI_GENERATED"]
    end
    subgraph v3 [V3 图片编辑]
    A2["material_ids + Prompt"] --> P["读盘 / 去透明 / Base64"]
    P --> B2["wan2.6-image"]
    B2 --> C2["ingest AI_EDITED"]
    C2 --> D2["TaskInput 记录参考图顺序"]
    end
```

相同：本地任务、Redis 唤醒、租约、轮询、下载入库、`SUBMISSION_UNKNOWN` 不重提。

不同：编辑必须 1～4 张参考图；输出档位是 `1K`/`2K` 而不是 `1280*1280` 预设；模型是 `IMAGE_EDIT_MODEL`。

## 3. 源码调用链

| 步骤 | 位置 | 做什么 |
|---|---|---|
| 选素材 | `ImageEditingPage` / 素材详情 / 生图「继续编辑」 | 只带 `materialIds` 查询参数 |
| 创建 | `CreativeService.create_edit` | 校验租户、尺寸、文件存在，写 PENDING + TaskInput |
| 提交 | `CreativeRunner._prepare_edit_images` | Semaphore 内转 JPEG data URL |
| 供应商 | `DashScopeImageProvider.submit_edit` | `enable_interleave=false`，content 里按顺序放 image |
| 入库 | `_import` | `source_type=AI_EDITED`，新 object_key |
| 版本树 | `GET /creative/lineage/{id}` | PRIMARY 输入向上走祖先，向下列派生 |

## 4. material_id → Base64

1. 校验素材属于当前租户且 ACTIVE。
2. 宽高必须在 240～8000。过小直接拒绝（素材能上传不等于能编辑）。
3. PNG 透明通道铺白底转 JPEG，**不写回原文件**。
4. 超 10MB 降质量 / 缩小，仍超限则失败。
5. `data:image/jpeg;base64,...` 只存在提交请求内存中。事件日志只记字节数和是否转换。

## 5. ER 与派生

```mermaid
erDiagram
    copilot_creative_tasks ||--o{ copilot_creative_task_inputs : inputs
    copilot_creative_tasks ||--o{ copilot_creative_task_results : results
    copilot_materials ||--o{ copilot_creative_task_inputs : referenced
    copilot_materials ||--o{ copilot_creative_task_results : produced

    copilot_creative_task_inputs {
        int input_index
        string input_role
        string material_checksum
    }
```

```text
素材 A（UPLOAD 或 AI_GENERATED）
    ├── 任务1 PRIMARY=A → 素材 B（AI_EDITED，森林背景）
    │       └── 任务3 PRIMARY=B → 素材 D（暖光）
    └── 任务2 PRIMARY=A REFERENCE=场景图 → 素材 C（白底）
```

删除：进行中任务的输入不能软删。任何被 Input/Result 引用的素材不能永久删除，以免历史无法解释。软删只是移出素材库，文件仍在。

## 6. Redis

完全复用 V2：`copilot:creative:v2` 唤醒，RPM key 不变。PostgreSQL 仍是权威来源。

## 7. 内存控制

同时只允许一条编辑任务做编码（Semaphore=1）。编码在线程池，避免堵住事件循环。不要一次把 4 张 20MB 原图再叠一层 Base64 写进任务表。

## 8. 最值得读的文件

1. `app/services/creative.py` — `create_edit` / `_prepare_edit_images` / lineage
2. `app/images/prepare.py` — 去透明与 10MB 限制
3. `app/images/dashscope.py` — `submit_edit`
4. `app/models/creative.py` — `CreativeTaskInput`
5. `apps/copilot/src/pages/ImageEditingPage.tsx`

## 9. 操作步骤

```bash
uv run --directory services/copilot alembic upgrade head
uv run --directory services/iam python -m app.scripts.seed_permissions
uv run --directory services/copilot pytest tests/test_v3_creative.py tests/test_v2_creative.py tests/test_v1_materials.py -q
# 需要专用测试库：COPILOT_TEST_DATABASE_URL=.../neorvion_copilot_test
uv run --directory services/copilot pytest tests/test_v3_creative_postgres.py tests/test_v2_creative_postgres.py tests/test_v1_materials_postgres.py -q
```

IAM 种子写入 `copilot:creative:edit` 后，已登录用户需要重新登录才能拿到新权限。

真机（须用户授权，各 1 张）：

1. `/image-generation` 生成一张 `1280*1280`。
2. 点「继续编辑」，或素材库「AI 编辑」。
3. 选 1K、数量 1，指令「换成纯白背景」。
4. 完成后素材库出现 `AI 编辑` 来源，原图仍在。
5. 历史筛选「图片编辑」，能看到参考图和 Prompt。

## 10. 面试题

**Q1：为什么不把预览 URL 传给万相？**  
A：预览要 JWT，文件在内网磁盘。供应商打不开。只能服务端读字节再 Base64。

**Q2：为什么派生不用 parent_material_id？**  
A：多参考图不能只记一个父节点。任务输入表已经有顺序和角色，版本树从任务关系推出，避免两套互相打架。

**Q3：PNG 透明怎么办？**  
A：官方不支持透明通道。铺白底转 JPEG 只用于请求，原 PNG 不动。

**Q4：编辑失败原图会坏吗？**  
A：不会。失败只改任务状态。新文件是另一次 ingest。

**Q5：进行中为什么不能删源图？**  
A：提交发生在 Worker。若此时文件没了，只能失败，还可能已经向供应商计费。所以 ACTIVE 任务引用时禁止软删。

**Q6：快捷「换背景」是不是单独模型能力？**  
A：不是。只是预填 Prompt。模型可能改多，也可能改少。

**Q7：对话以后要「把刚才那张改白底」怎么办？**  
A：Agent 解析出 material_id 列表，调同一个 `create_edit`。V3 不解析指代，但接口已按 material_id 收。

**Q8：Base64 会不会进审计？**  
A：禁止。事件只记 material_id、checksum、是否转换、字节数。
