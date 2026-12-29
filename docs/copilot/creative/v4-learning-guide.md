# Copilot AI 创作 V4 学习指南：广告工作流

配套总结：[v4-implementation-summary.md](./v4-implementation-summary.md)

贯穿场景：**运营从 ERP 选一款耳机（或手动填资料），选 Amazon 风格和英语。系统用现有 Chat 模型写出标题、卖点和图片 Prompt。运营改两个字后点确认，这时才创建 V2/V3 图片任务。完成后可以复制文案、下载图片、导出 ZIP。**

平台预设不是投放账号。组合预览不是把字印进原图。

---

# 第一层：必学内容

## 1. 业务背景

V1 管文件，V2 凭空生图，V3 改已有图。广告需要把「卖什么」和「图长什么样」写成一条可追溯的业务记录。如果把广告做成 Chat 里的一次闲聊，刷新就丢、也无法对账。所以 V4 用独立 `AdvertisingService`，图片仍然调用 `CreativeService`。

## 2. 竖向流程

```text
选 ERP 商品或手动输入
    ↓
保存商品快照（当时资料）
    ↓
一次 LLM 调用生成结构化方案
    ↓
用户改标题 / Prompt
    ↓
确认 → CreativeService.create 或 create_edit
    ↓
Worker 轮询、下载、ingest
    ↓
广告作品 COMPLETED，图片在素材库
```

## 3. 真实调用链

| 步骤 | 位置 |
|---|---|
| ERP 列表/详情 | `AdvertisingService.search_products` → `ErpApiClient.get("/api/v1/products")` |
| 文案 | `AdvertisingPlanner` → 现有 `ChatAdapter.stream`，Pydantic 校验 JSON |
| 无参考图 | `CreativeService.create` → `wan2.6-t2i` |
| 有参考图 | `CreativeService.create_edit` → `wan2.6-image` |
| 入库 | `MaterialService.ingest` |
| 导出 | 复用素材下载，打 ZIP |

不直连 ERP 数据库。不把预览 URL 传给万相。

## 4. ER 与快照

```mermaid
erDiagram
    copilot_advertising_projects ||--o{ copilot_advertising_revisions : versions
    copilot_advertising_revisions o|--o| copilot_creative_tasks : image
    copilot_creative_tasks ||--o{ copilot_creative_task_results : results
    copilot_creative_task_results }o--|| copilot_materials : file
```

`erp_product_id` 只是逻辑引用。快照里有当时的名称、描述、SKU `spec_values`。ERP 后来改名，历史广告仍显示快照。商品没有图片字段，参考图来自素材库。

## 5. 状态机

```text
DRAFT → PLANNING → PLAN_READY → IMAGE_GENERATING → COMPLETED
                                         ↘ PARTIAL_SUCCESS
                                         ↘ FAILED（文案仍在）
```

图片任务的 `SUBMISSION_UNKNOWN` 仍按 V2：不自动重提。

## 6. Redis

完全复用 `copilot:creative:v2`。广告作品本身没有新队列。LLM 在 HTTP 请求内完成。

## 7. 最值得读的文件

1. `app/services/advertising.py`
2. `app/services/advertising_plan.py`
3. `app/models/advertising.py`
4. `apps/copilot/src/pages/AdsPage.tsx`
5. `app/services/creative.py`（确认生图时如何复用）

## 8. 操作案例

1. `uv run --directory services/copilot alembic upgrade head`
2. `uv run --directory services/iam python -m app.scripts.seed_permissions`
3. 重新登录，确认有 `copilot:advertising:*`、`product:read`、生图或编辑权限。
4. 打开 `/ads`，手动商品或 ERP 搜索。
5. 创建作品。此时不应出现图片任务。
6. 生成方案，改标题，保存。
7. 确认 1 张图。素材库出现新图，广告状态随后变为已完成。
8. 复制文案、导出 ZIP。

真机（须授权，各 1 次）：

1. 确认 Chat 密钥可用，生成一次文案。
2. 确认图像密钥可用，无参考图 `n=1` 生图。
3. 如有商品图，再做一次带参考图的编辑。

## 9. 异常

- 无 `product:read`：不能选 ERP，可手动输入。
- 跨租户商品：ERP 或快照 tenant 不匹配则拒绝。
- LLM 非法 JSON：最多再试 1 次，失败不生图。
- 重复确认：已有 `creative_task_id` 直接返回。
- 图片失败：方案和快照保留，可单独重试图片。

## 10. 面试题

**Q1：为什么文案和生图要拆成两阶段？**  
A：文案失败不该扣图片费。确认数量后再提交异步任务。

**Q2：为什么要商品快照？**  
A：广告是异步的，ERP 资料会变。历史要对应当时看见的规格，而不是现在的商品表。

**Q3：有参考图为什么不能走文生图模型？**  
A：`wan2.6-t2i` 不读图。V3 才把 material_id 编成 Base64 给 `wan2.6-image`。

**Q4：广告权限是否包含商品和生图？**  
A：不包含。广告、商品、生图、编辑分别校验，避免一个权限打通改库存或乱计费。

**Q5：平台选 Amazon 是不是已经能投放？**  
A：不是。只是标题长度和语气预设。

**Q6：页面上的图文预览是不是模型把字画进图了？**  
A：不是。那是前端把文案叠在旁边。原图仍是纯图。

**Q7：刷新或重启会丢草稿吗？**  
A：作品和方案在 PostgreSQL。图片任务沿用 V2 租约恢复。LLM 当次请求失败则保持 FAILED/DRAFT，可重试文案。

**Q8：对话里以后怎么复用？**  
A：Agent 调同一个 `AdvertisingService`，拿 `project_id` / `revision_id` / `creative_task_id` / `material_id`。V4 不注册 Tool。
