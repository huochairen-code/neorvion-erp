# 0002 Pending 取消口令过严：V24 核查与修复

- 原问题：[0002-pending-cancel-too-strict.md](../questions/0002-pending-cancel-too-strict.md)
- 关联：[0001 SKU 销售查询](0001-sku-query-stuck-on-sales-order-review.md)
- 状态：源码修复、专项与相关回归通过；待真实服务验收。
- 核查日期：2026-12-25。

## 1. 背景与根因

0001 已经修正 SKU 销售误选订单审查 Skill 的业务能力匹配。V24 的业务 Task 已支持切换任务、补参及取消，但 0002 仍未完全解决：

1. Task、Skill、Intent 使用各自的取消判断；单独“重新开始”或纠正缺失字段时，仍可能落入旧任务的补参路径。
2. 普通 NEW_TASK 切换焦点会挂起旧任务，这是正常的任务切换能力；明确要求重开时却需要结束错误 Pending，而不是简单挂起。
3. Skill Pending 和 Intent Context 不是同一张表，取消 Task 后如果只关闭 Skill，意图补参仍可能残留。通用 Intent 投影此前没有按本轮 Task 限制读取。
4. 用户表达不满不等于授权取消任务，同时也不应该再次机械重复旧参数。不能通过扩大“取消”关键词匹配来误取消 ERP 业务。

## 2. 解决方案和完整业务流程

统一确定性的对话控制语义，先识别对话控制，再做任务归属匹配。与当前等待字段明确冲突的纠正结束旧补参；明确重开且带新目标时结束旧等待任务并重新选路；不明反馈主动澄清。

```mermaid
flowchart TD
    A[用户发送消息] --> B{是否为明确取消、重开或纠正}
    B -->|否| C[按原任务归属判断补参或新查询]
    B -->|明确操作| D{能否唯一确定目标任务}
    D -->|不能| E[请用户选择，不取消任何任务]
    D -->|能| F[同步结束旧 Task、Skill 和 Intent 补参]
    F --> G{是否提供新目标}
    G -->|否| H[告知已结束，等待新问题]
    G -->|是| I[创建新 Task，不继承旧补参]
    I --> J[重新意图识别及 Skill 能力匹配]
    J --> K[只询问新业务需要的字段]
    B -->|单纯反馈| L[道歉并请用户说明新需求，保留等待状态]
```

| 用户输入（旧 Task 等待 order_id） | 当前行为 |
| --- | --- |
| 取消！ / cancel? | 结束选定任务及其补参 |
| 重新开始 / 换一个任务 | 结束旧补参，询问新目标 |
| 重新开始：帮我看下某个sku的销售情况，不是销售订单，而是sku！！！ | 取消旧等待任务，创建 SKU 销售分析任务，只询问 SKU/时间范围 |
| 你应该让我补充sku，而不是订单 | 明确否定旧字段，关闭不匹配的补参，要求重新说明查询目标；没有凭空补全业务需求 |
| 傻不愣登的 | 不视为取消授权；澄清需求，不重复 order_id |
| 123（订单主键） | 正常补参，不取消 |
| 取消本次销售订单 | 仍是 ERP 业务诉求，不触发对话控制；是否可执行仍由原权限和工具能力决定 |
| 无焦点且多个等待任务时发“取消” | 请用户选择任务，不批量取消 |

普通新问题仍保留原任务挂起/恢复能力，不将每次 NEW_TASK 都当取消。已发生的 ERP 操作不撤销；本次不是运行中 Agent Run 的停止机制（0004 另行处理）。

## 3. 实际源码调用链

```mermaid
flowchart TD
    A[api/v1/chat.py: _prepare_with_intent] --> B[business_tasks/service.py: resolve_and_apply]
    B --> C[business_tasks/resolver.py: resolve / _control]
    C --> D[business_tasks/control.py: task_control]
    D --> E[返回 TaskResolution]
    E --> F[business_tasks/service.py: apply]
    F --> G[版本检查及 _cancel_owned_task]
    G --> H[_cancel_pending]
    H --> I[PendingSkillService.cancel_active]
    H --> J[IntentContextStore.cancel_for_task]
    I --> K[外层统一提交]
    J --> K
    F -->|有新目标| L[repo.create / set_focus / stamp_messages]
    L --> K
    K --> M[取消/澄清直接返回，或继续新目标的意图与 Skill 预检]
```

- `chat._prepare_with_intent` 先构建 Task 候选，再调用 `BusinessTaskService.resolve_and_apply`，携带当前文字、用户消息 ID、请求 ID、目标 Task 与预期版本。明确重开保留原始用户消息，但使用 `TaskResolution.goal` 作为新执行目标。
- `TaskResolver.resolve/_control` 调用 `task_control`，返回 `CANCEL_TASK`、`NEW_TASK`（带 `replaced_task_id`）或 `AMBIGUOUS`。确定性控制澄清不允许 LLM 兜底覆盖。无控制语义保留原判定流程。
- `BusinessTaskService.apply/_cancel_owned_task/_cancel_pending` 按租户、用户、会话和 Task 获取目标，校验版本、更新 Task 状态，再调用 `PendingSkillService.cancel_active(commit=False)` 和 `IntentContextStore.cancel_for_task`。不存在独立的中间提交；显式重开新目标时同事务创建新 Task、更新焦点并归属消息。`conversations.cancel_conversation_task`（关闭任务按钮）也复用同一个 Service。
- `resolve_chat_intent` 依据 `business_task_id` 和 `allow_pending_resume` 是否读取 Intent Pending；`IntentContextStore.save_resolution` 为新补参写入 Task ID，并限制其他任务的投影被错误标记 READY/CANCELLED。`prepare_chat_skill` 在旧版无 Task 的兼容路径调用 `PendingSkillService.resume` → `pending_relation`，处理重开、纠正和反馈；重开时去除控制前缀，再选 Skill。仅真正的参数收集提示才能触发 `mark_waiting`，不因取消、过期或反馈恢复旧等待。
- `CopilotPage.tsx` 在活动 Task 为 WAITING_INPUT 时提示如何取消、重开，可使用原有关闭任务按钮。

推荐阅读顺序（核心文件）：

1. `services/copilot/app/business_tasks/control.py`：共享控制识别函数，区分业务操作与对话操作。
2. `services/copilot/app/business_tasks/resolver.py`：`resolve/_control`，目标归属及新旧任务关系。
3. `services/copilot/app/business_tasks/service.py`：`apply/_cancel_owned_task/_cancel_pending`，状态、事务及并发。
4. `services/copilot/app/skills/pending.py`：`resume/cancel_active`，Skill 兼容与参数收集结束。
5. `services/copilot/app/api/v1/chat.py`：`_prepare_with_intent`，调用次序及新任务运行边界。

辅助文件：Task `entities.py/schemas.py`，Intent `classifiers/rules.py/integration.py/store.py`，Skill `applicability.py/inputs.py/chat.py`，API `conversations.py`，前端 `apps/copilot/src/pages/CopilotPage.tsx`，测试 `services/copilot/tests/test_question_0002.py`。无数据库迁移、基础设施或 Redis 配置变更。

## 4. 持久化及边界

本次复用现有 PostgreSQL 表，无新增表、字段、索引或迁移。`TaskResolution.replaced_task_id` 是本轮内存/响应字段，不是新增数据库字段。

- `copilot_business_tasks`：旧等待任务变为 CANCELLED，version 增加，过期时间清空，记录完成时间；重开时创建独立 Task，旧任务的历史消息仍保留。
- `copilot_pending_skill_invocations`：精确匹配该 Task 的 COLLECTING_INPUT 记录，改为 CANCELLED 并更新请求 ID；兼容无 Task 旧记录仅匹配 NULL。
- `copilot_intent_contexts`：精确匹配该 Task 的 COLLECTING 投影，改为 CANCELLED，清空缺失槽位，更新请求 ID。仍沿用会话单行的意图投影，不是每个 Task 独立一行；Task 自己的确认参数仍在 Task 层保存。
- 会话 `active_task_id`：取消焦点任务时清空；重开时指向新任务；普通切换不取消旧任务。
- 事务边界：外层 Chat 预检或关闭任务 API 负责提交，通过现有带权限条件的 Task 查询、行锁和乐观版本更新防止跨租户或过期覆盖。若版本不匹配返回 409，不继续修改补参；不存在/非当前会话任务返回 404。数据库异常由原有事务错误处理负责，未做真实故障注入验证。
- 不增加 Redis Key、Value、TTL 或心跳逻辑；历史 Task 和 Pending 不靠 Redis 被删除。SSE、Run 取消、恢复、写工具权限保持原机制。
- 表达方式不是无限覆盖的自然语言分类器；无法明确判断的输入仍可能澄清，而不是随意取消。当前不将单纯负面评价认作取消授权。历史无 Task 归属的意图投影不冒充新 Task 的 Pending。

## 5. 操作验收（待真实服务）

1. 启动 Copilot 前后端，登录有 ERP 销售/库存读取权限的租户，在聊天页新会话输入“查询销售订单详情”，等到补充订单 ID 的提示；页面应有等待补充参数提示。若意图直接命中不同流程，用原订单审查 Skill 确认确实进入 WAITING_INPUT。
2. 分别用独立会话复现下列分支：发送“重新开始”，预期不再索要订单；发送“你应该让我补充sku，而不是订单”，预期结束错误等待；发送“傻不愣登的”，预期澄清而不重问原字段；发送“重新开始：帮我看下某个sku的销售情况，不是销售订单，而是sku！！！”，预期创建新任务、询问 SKU 和时间范围。
3. 补充合法 SKU（如本租户实际存在的 SKU 编码）与“最近30天”，预期只进入对应 SKU 能力，不读取旧订单补参。另验证原订单 Task 输入有效订单主键仍可正常补参。
4. 检查 Chat 请求（`message` 文本及现有 task/version 关联字段）、响应/Trace 中的 `task_resolved`（relation、task_id、reason）；兼容 Skill Pending 路径可能出现 `pending_relation` 日志。取消/澄清直接返回，不应调用旧 Skill 的业务工具。重开走正常新任务预检与执行，而非强行运行工具。
5. 查看数据库上述三表及会话焦点；旧任务及属于它的补参 CANCELLED，新任务有独立 ID。另一个租户/用户的记录不应变化。关闭任务按钮与文本取消的结果一致。

## 6. 测试情况

- 专项：`test_question_0002.py` 20 项全部通过，包含纯规则、Mock Session/Repository 的状态转换与 SQL 条件、版本冲突，不是真实 PostgreSQL 集成测试。
- 相关回归：0001、0002、V17、意图/Skill 匹配、售后、V15 共 108 通过，17 项 `chat_entry` 用例未执行（既有 Chat 入口长耗时/依赖问题），不得视为已通过。
- 执行命令（Copilot 服务目录）：

```powershell
.venv/Scripts/python.exe -m pytest -q tests/test_question_0001.py tests/test_question_0002.py tests/test_v17_business_tasks.py tests/test_intent_skill_query_matching.py tests/test_after_sale_context.py tests/test_v15_intent.py -k 'not chat_entry' --disable-warnings
```

- 前端：使用已有本地依赖直接运行 `tsc -b`（退出码 0）与 `vitest run`（24 个文件、96 项测试通过）；Corepack 下载 pnpm 受网络限制，已绕过下载完成本地校验。Python Ruff 检查通过。
- 真实 PostgreSQL、真实大模型、实际浏览器聊天、生产部署与故障恢复尚未验收。不要据此将问题标记为生产已验收。

## 7. 面试复盘

1. 为什么要放在意图识别前？因为用户可能在控制对话，而不是发起业务查询，先处理控制可以避免旧 Pending 抢占。
2. 为什么取消不只是清空前端？因为 Task、Skill、Intent 状态都在后端持久化，下轮仍可能重新加载。
3. 为什么不把所有新任务都取消旧任务？普通切换可恢复，只有明确重开、冲突纠正才应停止错误流程。
4. 如何防止误取消订单？完整对话控制口令和字段冲突判定，与 ERP 业务取消表达分开，工具仍受权限约束。
5. 如何防止并发、跨租户误取消？租户/用户/会话/Task 过滤、行锁和版本约束，旧任务状态与补参取消统一提交。
6. 如何测试？覆盖真实对话的多种改写、合法补参、多个等待任务、错误版本、SQL 作用域，再做真实服务端到端验收；Mock 不当作线上结果。

推荐提交信息：`fix(copilot): 修复旧Pending取消与任务重开流程（0002）`
