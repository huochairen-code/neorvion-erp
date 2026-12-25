# 0001：SKU 销售分析误入订单审查、订单售后跟进断档

- 原问题：[0001-sku-query-stuck-on-sales-order-review.md](../questions/0001-sku-query-stuck-on-sales-order-review.md)
- 核查日期：2026-12-25；基线：当前 Copilot V24 工作树。
- 结论：V24 前序版本已修复部分根因，本次补齐剩余路径。**源码修复及专项回归通过，等待真实服务/浏览器/真实模型验收**。
- 本次只处理 0001，不调整其他编号；无 Git 提交或推送。

## 第一层：必学内容

### 1. 原来的问题为什么发生

| 原始场景 | V24 核查结论 | 本次处理 |
| --- | --- | --- |
| 某个 SKU 的销售情况被选作 sales-order-review | 已有 Skill 适用性门禁，能拒绝非订单审查；但是规则路由仍可能把 SKU 销售识别成销售汇总，旧 fallback 优先销售域 | 单 SKU 销量目标统一选择 inventory_agent / inventory-analysis，兼容 HYBRID、LEGACY 以及 V15 ENABLED |
| 只回复 SKU 编码 | V17 TaskResolver 的订单补参条件接受任意 extract_entities()，SKU 会误判为订单补参；Skill Pending 没有对应纯 SKU 补参分支 | 按实体类型匹配缺失槽位；SKU 补 sku_code，订单编号补 order_id；原始补参不使用拼接后的上下文文本 |
| 重新开始、纠正不是销售订单 | V17 已支持不同任务的 Pending 隔离，但原始纠正句不一定识别为完整新目标 | 显式重开 SKU 销售任务判定 NEW_TASK，否定的订单词不参与此能力匹配；旧 Task 按原机制挂起，不再抢占当前消息。若直接进入旧 Pending，关系 NEW_TASK 则取消该 Pending |
| 订单分析后查询售后记录 | 0011 已注册 list_after_sales，且参数已有 sales_order_id；V17/V18 可继承明确指代，但原短句没有“刚才/它”等关键字，仍可能新建无订单实体的任务 | 聚焦于唯一已确认销售订单时，将订单引用带入新的售后查询任务；多订单澄清，不自动选一个；全局售后分析不继承旧订单 |
| 售后工具与话术不一致 | list_after_sales 已可调用，但模型可能未过滤销售订单，或者仍要求售后主键 | 服务端复用精确订单定位、将真实主键写入执行约束，后台只允许按该订单查询售后列表；输出必须有订单作用域 Evidence；提示词仅建议已授权可执行事项 |

SKU 销量和单笔销售订单是不同的业务对象。inventory-analysis 已有 ERP 的期间有效销量、订单数、日均销量、可用库存和覆盖天数证据，所以不新建工具或 Skill。**该能力不是 SKU 销售金额、利润或多 SKU 销量排名**，不能拿它冒充收入查询。

### 2. 修正后的业务流程

```mermaid
flowchart TD
    A["用户问某 SKU 销售情况"] --> B["识别为单 SKU 销量分析"]
    B --> C["选择库存分析 Skill"]
    C --> D["缺精确 SKU / 日期范围：只追问缺失字段"]
    D --> E["用户输入 SKU：绑定原任务"]
    E --> F["再补最近 30 天"]
    F --> G["校验完整参数"]
    G --> H["查询 ERP 销量与库存，计算覆盖天数"]
    H --> I["返回事实和 Evidence"]
```

```mermaid
flowchart TD
    A["用户分析订单 SO2026000004"] --> B["按订单号定位订单并返回分析"]
    B --> C["用户跟进：查询售后记录"]
    C --> D{"当前聚焦任务是否有唯一可信订单？"}
    D -->|"唯一"| E["创建售后查询任务，继承订单号"]
    D -->|"多个"| F["请用户确认订单号"]
    D -->|"无订单焦点"| G["普通售后查询，不假设旧订单"]
    E --> H["ERP 精确查询订单号，获取真实整数主键"]
    H --> I{"唯一匹配且有权限？"}
    I -->|"是"| J["限制工具为 list_after_sales 并绑定 sales_order_id"]
    I -->|"否"| K["说明未找到或权限不足，不查询其他订单"]
    J --> L["后台执行售后列表查询"]
    L --> M["验证订单作用域、分页、Evidence"]
    M --> N["回答此订单的售后记录"]
```

### 3. 手工验收（必须重启使用本次源码的 Copilot 后端）

从 Copilot 的 Chat 页面创建一个会话，选择 AUTO Skill。确保租户已导入、审核并启用 inventory-analysis，用户具有 inventory:read、analytics:sales:read、copilot:skill:run 等实际运行所需权限。项目 .env 自身配置 SKILL_CHAT_ENABLED=true、SKILL_SELECTOR_MODE=HYBRID；未在 .env 中找到 INTENT_V15_MODE 显式设置，代码默认 DISABLED（进程环境可能覆盖）。本次兼容关闭及启用 V15 的路径，不修改配置。

案例 A（同一会话逐条发送）：

1. 帮我看下某个sku的销售情况
2. SKU0000000002
3. 最近30天

预计：
- 第 1 条：询问精确 SKU 和时间，绝不能询问销售订单主键。
- 第 2 条：只询问时间；仍为同一 business_task_id，缺失字段只剩 start_date、end_date。
- 第 3 条：缺参完成，选中的 Skill 为 inventory-analysis；执行 analyze_inventory_coverage，并显示实际 Evidence。
- 再发“重新开始：帮我看下某个sku的销售情况，不是销售订单，而是sku！！！”：创建新的 SKU 任务，不被旧订单 Pending 捕获。
- 若测试账户中 SKU 不存在，返回实际 SKU 不存在错误，而不是编造销量。若没有有效销量，覆盖天数不可计算；本次未改审核 Skill 的输出 Schema，零销量场景的真实 Skill 输出验收仍须验证。

案例 B（另开会话，用户需 order:read 和 after_sale:read）：

1. 分析下订单：SO2026000004
2. 查询售后记录

预计：
- 第二轮产生新的售后查询 Task，继承前一任务确认的 sales_order 实体。
- 先走 list_sales_orders(order_no_exact="SO2026000004", page_size=2)；再走 list_after_sales(sales_order_id=<ERP 实际整数主键>)。
- 没有售后记录也应返回真实空结果；不得要求提供售后单 ID。
- 输入“分析近期售后情况”或“查询所有售后记录”是新口径，不把之前某订单作为默认过滤条件。
- 如果测试订单不存在或权限不足，应看到对应错误/澄清。

持久会话请求入口：POST /api/v1/conversations/{conversation_id}/messages（SSE）或 POST /api/v1/chat。JSON 示例：{"conversation_id":12,"message":"帮我看下某个sku的销售情况","client_request_id":"0001-a-1","skill_mode":"AUTO"}。会话 ID、幂等 ID、真实数据应以当前测试环境为准。

查看 SSE：task_resolved（若当前接口发出）、skill_input_required、skill_selected、tool_start、tool_end、evidence、done；V15 ENABLED 时补看 intent_resolved。Trace/工具详情内核对订单号精确定位、真实销售订单主键和售后列表 Evidence.metadata.sales_order_id。模型的“已完成”文本不能替代证据。

### 4. 面试速记

1. 为什么不能只用关键词选择 Skill？——召回是候选，真正要看业务对象、查询形态、必填参数、工具能力与权限。
2. 如何防止补参抢占新任务？——V17 先判 Task 归属，再按 task_id 查 Pending；用缺失字段判断补参类型；完整新任务跳过旧 Pending。
3. 为什么纯 SKU 不能当订单 ID？——同样是一个字符串/编码，但它属于不同业务实体；订单主键和订单号也不是一回事。
4. 如何处理跨轮的短句“查询售后记录”？——仅继承聚焦任务中唯一可信订单引用；新任务重新查询数据，不复用旧金额、库存或审批。
5. 如何保证售后不查错订单？——先通过 ERP 精确订单号定位主键，后端将主键保存到执行上下文，ToolExecutor 在实际请求前绑定/检查该主键，模型无法放宽为全量查询。
6. 为什么不让 LLM 自己判断即可？——它可以误选 Skill、编造 ID、漏填筛选；服务端负责业务能力校验、权限和作用域，模型负责理解与组织回答。
7. 还没有验证什么？——真实 PostgreSQL、在线模型、浏览器完整对话，尤其零销量及原会话历史存量状态；不把 Mock 回放当生产验收。

## 第二层：核心实现

### 5. 实际调用链及推荐阅读顺序

优先读下面 5 处：

| 文件 | 关键方法、作用 |
| --- | --- |
| services/copilot/app/business_tasks/resolver.py | TaskResolver._from_text、_is_supplement、_supplement：区分新 SKU 目标、纯 SKU 补参、聚焦订单售后跟进 |
| services/copilot/app/skills/applicability.py | assess_skill、pending_relation：收窄 Skill 能力并阻止错误字段补参 |
| services/copilot/app/api/v1/chat.py | _prepare_with_intent：TaskResolver → ContextBuilder → V15 意图 → Skill 或订单售后预检；只对 SKU 补参把原始用户文本交给 Pending |
| services/copilot/app/intent/after_sale.py | prepare_order_after_sale_scope：检查售后能力、复用 _lookup_order_number、生成本轮可信 order_after_sale_id 与白名单 |
| services/copilot/app/tools/executor.py | ToolExecutor.execute：工具权限、Schema、订单作用域参数、Evidence；_analyze_inventory_coverage：读销量和库存并算指标 |

补充调用链：
- Chat 入口 _prepare_with_intent → BusinessTaskService.resolve_and_apply → TaskResolver.resolve → _from_text → BusinessTaskService.apply，生成业务 Task、实体和关系。
- ContextBuilder.build_execution → _apply_envelope，将定位实体、历史和来源构建为执行上下文。
- resolve_chat_intent → IntentUnderstandingService.resolve → RulesIntentClassifier._classify_part / RoutingPlanner.plan；开启时识别 inventory.sku_sales_analysis 或 sales.after_sale_query；关闭时 AgentRouter.route / SkillSelector.select（及 _legacy）用相同单 SKU 目标判断。
- prepare_chat_skill → PendingSkillService.resume（按 task_id、原始短句）→ pending_relation → assess_skill → SkillInputCollector.collect；首次则 SkillCatalog.snapshot → SkillSelector.select → SkillRuntimeLoader.load → assess_skill → collect → PendingSkillService.create。参数齐全时创建 SkillRun，由实际加载版本限定 Agent/Tool。
- ToolExecutor._analyze_inventory_coverage → ERP /api/v1/analytics/sales/sku + /api/v1/inventory → Evidence，返回销量、订单数、可用库存、日均销量、覆盖指标。
- 订单售后路径 _prepare_with_intent → prepare_order_after_sale_scope → _capability → skills/chat.py::_lookup_order_number → ToolExecutor.execute(list_sales_orders)；核对返回的唯一真实订单号与主键。
- capture_prepared_context / apply_constraint_intersection（execution/context.py）保持 confirmed_inputs.order_after_sale_id 约束；后台 Runtime 重建只收窄白名单、使用 single Sales Agent。
- ToolExecutor.execute(list_after_sales) 注入缺失的经验证 sales_order_id，拒绝不同主键；ToolSpec.execute → ERP /api/v1/after-sales；Evidence 记录实际 sales_order_id。
- CopilotWorkflow._agent_node → _guard_after_sale_analysis，以对应订单的证据核对分页与引用，缺证据或不完整时不得称全量成功。

### 6. 数据库 / Redis

无新增表、字段、索引、迁移，也无新增 Redis Key/TTL。仍使用 V17 BusinessTask、Conversation.active_task_id、PendingSkillInvocation（业务 Task 关联、收集值、缺失字段、固定版本、状态、过期时间），以及现有 Message、SkillRun、Tool/Evidence 和 V16 PreparedExecutionContext 执行快照。

SKU 情况：首轮 Task WAITING_INPUT，Pending COLLECTING_INPUT；第二轮更新 collected_input/missing_fields；第三轮 Pending READY，建立实际 SkillRun，后续执行终态由既有生命周期处理。新任务遵循 V17 分离/挂起机制，不删除旧对话或跨任务恢复旧 Pending。业务 Task 仍通过版本条件更新；Pending 恢复采用原有租户、用户、会话、Task 过滤和行锁。

售后情况：新售后 Task 持有旧订单号定位引用，预检解析出的真实整数 ID 存在现有 PreparedExecutionContext.confirmed_inputs，而非永久保存旧 ERP 事实；后续任务重新定位。原有 Redis Lease/SSE 事件重放保持不变。

## 第三层：异常与验收

| 场景 | 处理 / 边界 |
| --- | --- |
| 错误 SKU、订单号、日期 | 原有工具和 Schema 验证；缺参追问；无唯一订单停止，不扩大查询 |
| 旧订单等待时回复 SKU | 不把 SKU 当 order_id；直接 Pending 路径取消不匹配收集；Task 路径新任务与旧任务隔离 |
| 明确重开、多个订单 | 重开新的 SKU 任务；唯一聚焦订单才继承，多订单必须澄清，不用 LLM 兜底猜主键 |
| 无售后读取/订单读取权限 | 先检查能力，然后复用 ToolExecutor / ERP IAM；不增加工具权限 |
| 模型遗漏/篡改 sales_order_id | 后端补上当前已验证主键；不同 ID 返回参数错误（不访问其他订单） |
| 数据为空、分页不全、工具失败 | 依据 ERP Evidence，不能声称全量完成；无证据降级 |
| 服务重启/异步交接 | 使用现有 PreparedExecutionContext 的确认参数恢复作用域；专项测试验证 JSON 往返，不等价真实故障恢复 |
| 重复请求、并发、任务取消、DB/Redis 不可用 | 沿用既有幂等、Task 版本/行锁、Harness、Lease 和取消机制；未新增容灾行为，本次未独立真实环境演练 |

测试来源：services/copilot/tests/test_question_0001.py。

- **专项 7 passed**：原始问句和纠正句、带完整 SKU 日期的销售查询、SKU/日期逐步补参、真实 PendingService（数据库 I/O 替身）、订单焦点继承/多订单歧义、精确订单号与售后订单过滤（HTTP MockTransport）、PreparedExecutionContext JSON 往返、错误订单 ID 被拒绝。
- **关联回归 114 passed, 1 skipped, 17 deselected**：包含当时 6 项专项、V15 意图/Skill、V14 库存 LangGraph+Mock ERP/LLM、售后上下文、V16、V17、V18。后来追加的第 7 项仅在专项集合单独验证通过。
- 初次宽范围命令在旧 Chat 入口测试执行期间未完成，主动停止；最终范围明确排除名称包含 chat_entry 的 17 个用例，不将其计为通过。1 个测试由现有跳过条件跳过。
- 本次变更 Python 文件经 Ruff 检查；未执行生产部署。
- 真实 PostgreSQL 集成、真实在线模型、浏览器 E2E、生产验收：未验证。
- 当前不能宣称用户 2026-11-25 的历史 Run 已恢复；修复的是当前源码中的重现路径。

建议提交（仅供用户自行执行）：
`git commit -m "fix(copilot): 修复SKU销售分析路由与订单售后跟进断档（0001）"`
