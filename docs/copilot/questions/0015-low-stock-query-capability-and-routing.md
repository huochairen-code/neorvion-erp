# 0015 — 库存不足集合查询误补参、工具能力缺失及证据错误

- 状态：问题复现、静态源码定位完成；待修复及真实环境验收。
- 日期：2026-12-24
- 范围：Copilot 意图 / Business Task / Skill 适用性 / ERP 只读工具 / Evidence。
- Trace：5d89cf1e22804680af39e654a96db32a（用户提供，尚未读取实际 Trace 或 ToolRun 参数）。

## 1. 真实案例与预期

用户：查询库存不足的商品。
实际：Task 12 NEW_TASK inventory.query，要求精确 SKU 和分析日期。
用户纠正：我让你查询不足的商品，意思就是全部 sku 里面有哪些商品不足。
实际：Task 13 NEW_TASK generic；历史 0 条、未 Rewrite；调用 list_knowledge_bases、get_inventory，库存参数错误 40071，证据 0。回答声称检索知识库制度无结果、ERP 库存列表失败，承诺给出阈值后重新拉取全部数据。

用户想要的是当前授权范围内的 SKU 集合过滤，而不是某一个 SKU 的历史销量覆盖分析，也不是要求创建采购单。缺少具体 SKU 和历史日期不是缺参；未指定仓库可以使用清楚标注的默认范围。未指定阈值时应复用 ERP 已实现的默认低库存筛选值 10，注明这是 ERP 通用报表阈值，不是该租户每个 SKU 经批准的安全库存设置。用户可以覆盖阈值。

建议默认与 ERP 现有低库存报表保持一致：所有授权仓库的有效 SKU 库存记录逐仓筛选，按 SKU 展示涉及仓库，明确不是所有仓库合计后筛选；如果用户明确要求全仓合计，则需要数据库按 SKU SUM(quantity - reserved_quantity) 后再筛选（不得先筛低库存再求和）。不把未建立库存记录的 SKU 擅自认作零库存；如果产品定义要求包括此类 SKU，明确仓库适用关系并单独实现/验收。

## 2. 结论与源码证据

| 层次 | 已确认问题 / 证据 |
| --- | --- |
| 查询形态 | services/copilot/app/intent/query.py:32 describe_query() 的 entity 仅识别售后、订单、客户，缺少库存/SKU 集合、可用量与筛选口径；两个案例不具备明确库存集合结构。 |
| 任务归属 | services/copilot/app/business_tasks/entities.py:50 infer_task_type() 与 resolver.py:92 TaskResolver.resolve()；调试所示首轮 inventory.query 不是证明 V15 路由正确，第二轮 generic 且无历史是实测。需核查任务纠正语义和参与路由的 effective_task；不能为修复而恢复所有历史 Pending。 |
| 意图目录 | services/copilot/app/intent/catalog.py:31-70：inventory.query 仅提示 get_inventory；inventory.coverage_analysis、inventory.risk_analysis 指向 inventory-analysis，后者要求 SKU。当前缺少低库存集合筛选能力表达。 |
| Skill 门禁 | services/copilot/app/skills/chat.py:234 prepare_chat_skill() 在 313-350 先 select 再 assess_skill()。app/skills/applicability.py:12-53 未显式拒绝库存集合任务进入仅支持单 SKU + 日期的 Skill。skills/inventory-analysis/SKILL.md 描述覆盖分析，但触发描述包括普通库存/缺货，容易误召回；实际选中版本/Intent mode/Pending 仍须查 Trace 或数据库。 |
| 工具契约 | services/copilot/app/tools/schemas.py:48-60 GetInventoryArgs.require_lookup() 要求 inventory_id、sku_code、q 至少一个，不能空条件查询；warehouse_id 单独也不能通过。registry.py:248-255 get_inventory 仅注册用于指定对象的库存查询，未提供低库存集合筛选工具。agents/registry.py:94-114 inventory_agent 白名单也没有它。 |
| 错误来源 | services/copilot/app/tools/executor.py:110 ToolExecutor.execute() 在 149-163 本地 Pydantic 参数校验失败时抛出 40071，发生于 164-182 实际工具调用之前。用户看到的错误符合此路径，但未看到原始参数前不能断言实际传入了 {}；40071 不足以证明 ERP HTTP 已被调用。 |
| ERP 能力 | services/erp/app/api/v1/analytics.py:319-333 GET /api/v1/analytics/inventory/low-stock，默认 threshold=10，limit 默认100、最大200；services/erp/app/services/analytics.py:434 low_stock() -> repositories/analytics_inventory.py:301 low_stock()，按 Inventory 记录、租户及启用 SKU/仓库过滤 AVAILABLE <= threshold，按可用量和 ID 排序。并非全仓汇总，也不是可分页完整结果。 |
| 分页能力 | services/erp/app/api/v1/inventory.py:57 list_inventory() -> services/inventory.py:61 list_inventory() -> repositories/inventory.py:73 list_page()，提供 total/page/page_size；但 LOW 是 0 < available <= threshold，ZERO 是 quantity == 0，而不是 available <= 0；不可拼接 LOW 与 ZERO 后宣称覆盖完全预占的库存。 |
| 规则和证据 | graph/workflow.py:28-37 系统提示要求无可信阈值不判断补货，这对采购建议合理，却不该阻止 ERP 已有的低库存报表筛选。tools/executor.py:496 _list_knowledge_bases() 只返回可访问知识库目录/总数；与 search_knowledge 内容检索不同。根据用户展示调用列表，没有证据支持“检索库存制度返回 0 条”，更不能断言系统没有规则。 |
| 可追踪性 | ToolExecutor.execute() 的实际调用 span 位于参数校验之后；应为预调用失败保留结构化安全错误以及 Trace 关联。页面“Agent 已完成”只表示执行终止，不代表业务查询成功；工具总数与成功/失败数量应分别显示。 |

## 3. 修复方案（单个端到端切片）

### 3.1 先解决集合能力，再优化路由

推荐新增独立只读工具 list_low_stock_inventory（拟议名称，不是现有函数）。保留 get_inventory 的定位约束，不通过伪造 sku_code/q、放宽全量枚举或让 LLM 挨个遍历 SKU 来修复。

优先复用 ERP 库存查询分页链路或扩展现有低库存报表的查询实现：建议给 paginated inventory 增加明确语义的 AVAILABLE_LE / 专用低库存分页路由，SQL 层针对可用量 <= threshold 过滤，保留现有 LOW/ZERO 的 UI 兼容行为。新模式需明确有效 SKU/启用仓库范围、排序与 total 语义，与现有报表口径一致。若选专用分页接口，复用低库存报表的过滤逻辑与鉴权，不改变既有数组返回契约。第一阶段支持所有授权仓库逐仓或指定仓库；全仓 SUM 若作为本次验收目标，则增加明确 scope 参数和数据库聚合能力，否则明确提示暂不支持合计，不能把两者混为一谈。

已有 analytics low-stock 接口可用于快速验证和最多 200 条预览，但没有 total/分页，不能声称获取全部；使用 AnalyticsInventoryReadContext 对应的权限，若走库存列表则使用 InventoryReadContext。必须验证 ERP 用户代理 Token、服务身份资源 claim、实际授权仓库与 SKU，绝不能省略资源校验或因新增工具扩大权限。不得让模型提供 tenant_id、user_id、Token 或越权资源；未指定仓库仅代表当前主体授权范围，不一定代表租户全仓。

拟议工具参数：
- threshold（默认跟 ERP 10，显式 0 有效，不得用 or 10 覆盖）
- warehouse_id（可选；名称必须从可信 ERP 数据解析，不能猜 ID）
- scope（初期 WAREHOUSE_ROWS；若实现 SKU_TOTAL 则采用先聚合再筛选）
- page/page_size（受现有 Tool/Harness 限制）
- 返回 items、total、page、page_size、has_more、threshold、scope、比较运算、阈值来源、查询时间。若仅展示首页或预算截断，标明不完整。不要误将记录数视为不同 SKU 数量。
- 更新 ToolSpec.execute() 的安全字段投影及上下文 Evidence 工具白名单（services/copilot/app/services/conversations.py），保证口径及 total 不被丢弃。

### 3.2 意图、Skill 与任务纠正

不要再为每一种问句新增一大堆 if/else。复用 QueryShape / Intent Catalog / Skill applicability，补充 inventory entity、集合范围、metric=available_quantity、条件比较、阈值及 warehouse scope；使用结构化模型/现有规则协同而非仅依赖一个固定关键词。

将当前库存查询与覆盖分析明确分开：
- “库存不足/低库存/哪些商品缺货/全部 SKU 中哪些库存不足” -> inventory 集合筛选，只读 Agent + 集合工具，不需精确 SKU/日期。
- “SKU-001 库存还有多少” -> get_inventory。
- “分析 SKU-001 最近 30 天库存覆盖天数” -> inventory-analysis + analyze_inventory_coverage。
- “根据未来需求判断哪些商品需要补货” -> 另一个分析/采购建议任务，不可用默认 10 当作安全库存或补货政策。

在 prepare_chat_skill 的 assess_skill 门禁依据候选 Skill 固定版本的 query_shapes、允许工具及必需输入检查集合能力；不适用在补参前 AUTO 回退，MANUAL 明确不适用。核查现有发布中的 inventory-analysis 版本，不要只改 SKILL.md 或评测 fixture；需要时发布新版本，保持固定版本行为可回放。同步 Agent Registry、Intent capability hints、ToolPolicy、治理/审计、Harness 默认预算，以及正常对话和 AUTO 两种路径。

用户说“我让你查……意思就是全部 SKU……”应识别为纠正/细化原目标，而不是继续填旧 SKU/日期；可以在 TaskResolver 能确定同一任务时修正目标，或创建显式替换任务并关闭旧错误 Pending。禁止任意恢复其他任务。第二轮语句自身已有集合筛选语义，即使无历史也应该识别；若新建任务不能因此变成 generic。

### 3.3 回答与错误处理

低库存事实优先来自 ERP 查询；只有用户明确询问库存制度、安全库存或补货规则时才需要 Knowledge，或实际策略指定的来源。保留原有禁止无依据补货的约束。目录为空只能说筛选范围内未找到可访问的匹配知识库，不可说制度检索无结果，更不能断言不存在规则。

出错时区分未发请求的本地参数校验失败、ERP 4xx、权限不足、超时/断开；40071 提供安全字段级错误，记录 attempted/failed 状态；不可把失败结论解释为库存无结果。若工具能力缺失，应说暂不支持，不能承诺下一轮必然可拉取全部。可修正模型参数再尝试一次有效调用（不重试同一非法参数），受 Harness 调用预算限制。页面明确“任务结束，但库存查询失败/部分完成”。

## 4. 流程对比

### 旧流程（用户实测 + 静态路径推定）

```mermaid
flowchart TD
    A[查询库存不足的商品] --> B[识别为库存相关任务]
    B --> C[进入需要 SKU 和历史日期的补参路径]
    C --> D[用户纠正为全部 SKU]
    D --> E[普通 Agent 尝试查知识库目录和库存]
    E --> F[库存工具不接受无定位参数]
    F --> G[无库存证据却继续追问阈值]
```

### 目标流程（待开发）

```mermaid
flowchart TD
    A[用户查询库存不足的商品] --> B[识别实时库存集合筛选]
    B --> C[确认权限与授权仓库范围]
    C --> D[采用 ERP 默认阈值 10 或显式阈值]
    D --> E[跳过单 SKU 覆盖分析 Skill]
    E --> F[只读集合工具调用 ERP]
    F --> G[数据库计算可用量并按条件分页]
    G --> H[返回列表、总数、口径和证据]
    H --> I[展示涉及 SKU 和仓库及是否完整]
```

### 真实已存在的调用链

1. Copilot Skill 路径：app/skills/chat.py prepare_chat_skill() -> SkillSelector.select() -> SkillRuntimeLoader.load() -> assess_skill() -> 后续参数收集及 Pending（候选实际版本待查）。
2. Copilot 读工具：app/tools/executor.py ToolExecutor.execute() -> ToolRegistry.get() -> 权限与 audience 校验 -> GetInventoryArgs.model_validate() / require_lookup()；合法时 ToolSpec.execute() -> ErpApiClient.get() -> ERP；本地校验失败则直接抛 40071。
3. ERP 报表：app/api/v1/analytics.py inventory_low_stock() -> app/services/analytics.py AnalyticsService.low_stock() -> app/repositories/analytics_inventory.py InventoryAnalyticsRepository.low_stock() -> SQL -> InventorySkuOut 列表。
4. ERP 库存分页：app/api/v1/inventory.py list_inventory() -> app/services/inventory.py InventoryService.list_inventory() -> app/repositories/inventory.py InventoryRepository.list_page() -> SQL/count -> InventoryListOut。
5. Knowledge：ToolExecutor._list_knowledge_bases() -> knowledge_client.list_bases() -> 授权知识库目录，不是内容检索。

## 5. 数据库与 Redis

本切片优先不新增业务表、不引入 Redis Key。使用现有库存台账 Inventory、ProductSku、Product、Warehouse；所有 JOIN 和 WHERE 带 tenant_id，利用现有索引及分页。库存可用量 = quantity - reserved_quantity，按选择的统计维度筛选。只读查询事务，不扣减库存、不开采购草稿。不以长时间缓存作为实时事实。后续真实需求若要维护每 SKU/仓的安全库存策略，再单独设计权限、版本和来源，不为本缺陷强制增加表。

```mermaid
erDiagram
    PRODUCT ||--o{ PRODUCT_SKU : contains
    PRODUCT_SKU ||--o{ INVENTORY : stocked
    WAREHOUSE ||--o{ INVENTORY : holds
```

关系为逻辑图；精确物理约束从现有模型和迁移读取。本次不改持久化状态结构；错误修正沿用现有 BusinessTask/Pending/Harness/Evidence 与 SSE 生命周期，避免新建 Redis 状态竞争。

## 6. 操作与验收（实施后执行）

前置：启动 IAM、ERP、Copilot、数据库/Redis 和真实模型，登录拥有相应只读权限的租户账户；准备已授权仓 A/B 及另一租户数据，库存可用量示例 A=5、B=10、C=11、D=0（在库5、预占5）、E=0（在库0），另备跨仓 SKU。

ERP 基线：GET /api/v1/analytics/inventory/low-stock?low_stock_threshold=10&limit=100（现有路径，使用授权 Bearer Token）；核对 ERP 按仓记录应包含 5/10/0 而排除 11，并检查有效仓/SKU。若新实现分页，验证 total、翻页、重复/遗漏以及超过 200 条的场景。

Copilot 页面新会话直接发送：
1. 查询库存不足的商品（AUTO、普通对话各测一次，均不得问 SKU 或日期）。
2. 我让你查不足的商品，意思就是全部 SKU 里面有哪些商品不足（同时测试旧错误 Pending 仍存在的情况）。
3. 查询可用库存不超过 5 的 SKU；查询缺货商品（threshold=0）。
4. 查询指定仓库的低库存；查询某 SKU 实时库存；分析某 SKU 最近30天覆盖天数（回归）。
5. 查询全部仓库合计后可用库存不足的 SKU（只能在聚合能力实现后返回，验证先 SUM 再筛选）。
6. 越权仓库、另一租户、无权限角色、服务资源 claim 限定、非法阈值、空结果、数据库/网络超时、页面取消、工具预算耗尽。
7. 无库存证据、只列知识库目录、真实 search_knowledge 空结果分别验证最终文案；任何失败不应伪装成功。

预期：集合请求用新只读工具（拟议 list_low_stock_inventory），实际 SQL/ERP API 返回真实数量、口径和分页，Evidence 引用匹配，Trace 记录意图、适用性、实际工具参数摘要和错误阶段，SSE 不创建错误补参。ERP DB 无库存业务写入，Redis 无新增 Key。若超出分页/Harness 预算明确部分结果，并提供继续分页路径而非伪称全部。

回归测试需覆盖意图/QueryShape、Skill AUTO/MANUAL、TaskResolver 纠正、旧详情与覆盖分析、工具 schema、安全字段、ERP 租户/资源权限、分页/聚合边界、真实模型及浏览器 E2E；测试预期与实际结果分开记录。

当前验收：静态源码核实 + 用户真实现象；单元、集成、LLM、浏览器、实际 Trace 查询未执行，均未验收。

## 7. 推荐学习顺序（5 个核心文件）

1. Copilot app/intent/query.py：describe_query()，如何描述任务是集合还是详情。
2. Copilot app/skills/applicability.py：assess_skill()，为什么召回不代表适用。
3. Copilot app/tools/schemas.py：GetInventoryArgs.require_lookup() 与集合工具的契约差异。
4. Copilot app/tools/registry.py：ToolSpec.execute()、安全投影及工具注册。
5. ERP app/repositories/analytics_inventory.py：InventoryAnalyticsRepository.low_stock()，数据库如何执行实时低库存筛选。

辅助：intent/catalog.py、classifiers/rules.py、skills/chat.py、business_tasks/entities.py/resolver.py、agents/registry.py、tools/executor.py、graph/workflow.py、ERP inventory/analytics API、Service、Repository、测试及问题中心 README。

## 8. 面试复盘

1. 为什么意图识别对了还会错？领域识别只决定大类，集合/详情/覆盖分析所需工具不同，Skill 必须校验实际版本能力。
2. 40071 怎样定位？先看 ToolExecutor 参数校验以及是否真正发起下游请求，再区分本地错误和 ERP HTTP 错误。
3. 为什么不把全部 SKU 拉出来让 LLM 筛？数据库按租户和条件过滤/分页更准确、节省 Token，且避免全量暴露。
4. 为什么既需要阈值，又不应该问用户阈值？有业务系统默认统计口径时直接查询并说明来源，未知安全库存政策则不能猜；用户要求覆盖时允许明确指定。
5. 全仓查询和全仓汇总有何不同？前者识别仓维度短缺，后者须先按 SKU 聚合再比较；不能混用。
6. 如何防止错误 Pending 抢占？Skill 适用性在参数收集前校验；语义纠正能替换错误目标，但不继承其他任务状态。
7. 如何证明工具执行成功？检查 Trace、实际工具结果及 Evidence；模型完成、目录为空并不能证明业务查到数据。

建议提交（修复完毕后，不自动执行）：
```bash
git commit -m "fix(copilot): 修复低库存集合查询的意图路由和工具能力"
```

## 9. 给 Cursor 的执行指令

以本报告为需求，先查实际 Trace、ToolRun（记录参数错误的阶段/原因而不暴露敏感信息）、Intent 配置和当前发布 SkillVersion，确认两轮精确调用链。然后以单个垂直切片落实 3.1—3.3，优先复用 ERP 现有查询与权限，保持详情/覆盖分析原合同，不新增不必要基础设施，不用硬编码问句补丁掩盖集合能力缺失。按第 6 节端到端验证，补充真实变更文件、调用链、测试结果、未验证事项；更新 questions/README.md，遵循项目学习交付规范。禁止自动 git 提交或推送。
