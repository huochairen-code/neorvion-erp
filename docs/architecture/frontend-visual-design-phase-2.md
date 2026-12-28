# Neorvion UI 视觉规范 · 第二阶段

日期：2026-12-29。状态：源码已实施；代表性页面与全部 Platform 列表页已在真实浏览器抽检。本文件是第一阶段 `frontend-visual-design-phase-1.md` 的延续，**不替代**主题运行机制文档 `frontend-theme-system.md`。

**本版本不涉及数据库、Redis、后端 API、Agent 执行与 SSE。** 未改菜单结构、权限判断、路由参数、表格列、筛选字段、分页与数据处理。

## 1. 范围与设计基准

第二阶段把第一阶段已确认的视觉语言推广到 Copilot 剩余业务页和 Platform 全部页面。不以新稿重做界面。

唯一设计基准：

| 来源 | 作用 |
|---|---|
| `docs/architecture/frontend-visual-design-phase-1.md` | 颜色、尺寸、Rail、间距、FilterBar 根因、公共布局写法 |
| `packages/theme/src/styles/tokens.css` | `--nv-*` 与 `.nv-page*` 类 |
| `packages/theme/src/adapters/antd.ts` | 全局 AntD ThemeConfig |
| `apps/platform/src/pages/data/RuntimePage.tsx` 的 `RuntimePage` | 第一阶段金标准页面 |
| `apps/shell/src/layouts/ShellLayout.tsx`、`apps/platform/src/layouts/PlatformLayout.tsx` | 双层导航，本阶段未改结构 |

### 1.1 文档与代码对照

对照结果：**没有发现需要另起第三套规范的冲突。**

- Token 数值与第一阶段表一致：Rail 80px、业务栏 208px、控件圆角 4px、Card 圆角 6px、行内 8px、组件 16px、Card 间距 20px、页面边距 24px、主色 `#237867`。
- `RuntimePage` 仍是「标题 + 筛选 Card + 列表 Card」，`.nv-page` 的 `gap` 计算值为 **20px**。
- 本阶段只在 `tokens.css` **追加**布局工具类（`.nv-page-body`、`.nv-stat-grid`、`.nv-actions`、`.nv-stack`、`.nv-toolbar`、`.nv-form-stack`、`.nv-dialog-stack` 等），没有改已有变量，没有重建 ThemeConfig，没有使用 `!important`。

第一阶段代表性页面（对话、Shell Rail、Runtime）本轮回归未破坏。

## 2. 间距问题的统一解法

第一阶段已定位：不是 Tailwind 未加载，也不是 Space 全局失效。根因是 **AntD inline Form 默认 item margin 与 Tailwind `gap`/`mb-*` 叠用**。解法是共享无层 CSS，而不是逐页打补丁。

本阶段直接复用并补齐同一套类：

| 类 | 用途 | 间距 |
|---|---|---|
| `.nv-page` | 页面根：标题、筛选、表格、统计区垂直排列 | `gap: var(--nv-space-card)` = 20px |
| `.nv-page-header` | 标题行；右侧操作放 `.nv-actions` | 标题与说明 4px，与首个业务区由 `.nv-page` 负责 |
| `.nv-page-section` | 包在 AntD Card 上，避免再套一层 padding | 不额外加 margin |
| `.nv-filter-bar` | 筛选控件换行 | `gap: 8px 16px`，Form.Item `margin: 0` |
| `.nv-page-body` | Copilot 工作台内容区（Platform 内容区已有 layout padding） | `padding: 24px` |
| `.nv-stat-grid` | 统计卡片栅格 | `gap: 20px` |
| `.nv-actions` / `.nv-toolbar` | 按钮、工具条 | `gap: 8px` / `8px 16px` |
| `.nv-stack` | 普通纵向堆叠 | `gap: 16px` |
| `.nv-form-stack` | 垂直 Form 表单项 | item `margin-bottom: 16px` |
| `.nv-dialog-stack` | 弹窗/抽屉内部堆叠 | `gap: 16px` |
| `.nv-page .ant-tabs-top > .ant-tabs-nav` | Tabs 与下方内容 | `margin-bottom: 16px` |

嵌套 Card：任务中心 Tabs 内的审批/草稿/流程列表改为**只输出 `Card.nv-page-section`**，不再包一层带 padding 的 page-body，避免双层边框和双重 24px。

## 3. 核心布局与主题调用链

```text
ThemeSettingsTrigger
  → ThemeManager / resolveTheme / deriveTokens
  → ThemeProvider.applyCssVariables（:root 与 :host）
  → ThemedConfigProvider.createAntdThemeConfig
HOST：createHostThemeBroadcaster
EMBEDDED：attachEmbeddedThemeBridge
页面：index.css @import '@neorvion/theme/styles.css'
  → .nv-page / .nv-filter-bar / AntD 组件
```

Shell：`AppRouter` → `ShellLayout`（80px Rail，`openApp`）→ `WujieHost` → 子应用 layout → 业务页。

Platform：`Guard` → `PlatformLayout`（模块 Rail + 业务菜单）→ `Outlet` → `.nv-page`。

Copilot：`WorkbenchLayout` → 对话页保持第一阶段；其余页 `nv-page-body` + `nv-page`。

## 4. 推荐阅读顺序（5 个核心文件）

| 顺序 | 文件 | 重点 |
|---|---|---|
| 1 | `packages/theme/src/styles/tokens.css` | Token + 本阶段新增布局类 |
| 2 | `packages/theme/src/adapters/antd.ts` | 控件高度、圆角、无阴影按钮（未改） |
| 3 | `apps/platform/src/pages/data/RuntimePage.tsx` | 金标准：筛选与表格拆成两张 Card |
| 4 | `apps/copilot/src/pages/TaskCenterPage.tsx` | Copilot 工作台 padding + 内嵌列表避免套娃 Card |
| 5 | `apps/platform/src/layouts/PlatformLayout.tsx` | 模块/业务菜单分层（第一阶段，本轮未改） |

辅助：`apps/copilot/src/pages/AIManagementPage.tsx`（Tab 容器）、`apps/platform/src/pages/security/SecurityHubPage.tsx`（风控多页）、`apps/copilot/src/components/ComingSoon.tsx`。

## 5. 修改文件分类

共 35 个已跟踪文件（另新增本说明文档）。

| 分类 | 文件 |
|---|---|
| 共享主题 | `packages/theme/src/styles/tokens.css` |
| Copilot 页面 | `TaskCenterPage` `ApprovalListPage` `ProposalListPage` `WorkflowListPage` `WorkflowDetailPage` `InsightCenterPage` `MemorySettingsPage` `AIManagementPage` `EvaluationCenterPage` `EcosystemManagementPage` `GovernanceCenterPage` |
| Copilot 组件 | `ComingSoon` `WorkflowRecoveryPanel` `WorkflowStepCard` `WorkflowTimeline` |
| Platform 数据中台 | `OverviewPage` `DataHubPage` `RuntimePage`（含 Trace 详情）`PerformancePage` `GovernancePage` |
| Platform 评测中台 | `EvalHubPage` `OptimizationPage` `ExperimentsPage` `ExperimentCreatePage` `ExperimentDetailPage` `EvalPlansPage` `EvalComparePage` `EvalRegressionPage` `EvalGatesPage` `EvalReleasePage` |
| Platform 风控/报告/管理 | `SecurityHubPage` `ReportsPage` `AdminPage` `LoginPage` |
| 未改（刻意） | `CopilotPage`、Shell Rail、`antd.ts`、ERP/Knowledge/IAM 业务页、API、数据库、Redis |

## 6. 全部页面适配清单

验证口径：

- **样式已修改**：源码已套 `.nv-*`。
- **编译通过**：`tsc -b` copilot + platform 退出码 0。
- **单元测试通过**：theme 39/39，copilot 97/97。
- **浏览器验证通过**：本轮真实打开并看到间距/主题。
- **BLOCKED / 未验证**：无数据、未点进详情，或明确未做。

### 6.1 Copilot

| 页面 | 路由 | 文件 | 原有问题 | 修改 | 完成 | 验证 |
|---|---|---|---|---|---|---|
| 对话 | `/chat`、`/chat/:id` | `CopilotPage.tsx` | 第一阶段已改 | **本阶段未改** | 是 | 浏览器回归通过（Wujie） |
| 业务洞察 | `/insights` | `InsightCenterPage.tsx` | `space-y`、硬编码色 | `nv-page-body` + 统计栅格 | 是 | 浏览器验证通过 |
| 我的任务 | `/tasks` | `TaskCenterPage.tsx` | 统计卡紧贴、Tabs 套娃 | 统计栅格 + Segmented + 内嵌列表去双层 padding | 是 | 浏览器验证通过 |
| 待我处理 / 草稿 | `/tasks?tab=pending\|drafts` | 同上 + `ProposalListPage` | 列表再套 Card | 只保留 section Card | 是 | 列表结构已打开；pending 未单独截图 |
| 审批与执行 | `/tasks?tab=approvals` | `ApprovalListPage.tsx` | 双重 padding | 嵌入式 Card + 空状态 | 是 | 浏览器验证通过（空列表） |
| 执行记录 | `/tasks?tab=executions` | `TaskCenterPage.tsx` | 间距混用 | section Card | 是 | 样式已改；本轮未切到该 Tab 截图 |
| 流程进度 | `/tasks?tab=workflows` | `WorkflowListPage.tsx` | 双重 chrome | 嵌入式 Card | 是 | 样式已改；当前租户流程数 0 |
| 工作流详情 | `/workflows/:id` | `WorkflowDetailPage.tsx` + Recovery/Step/Timeline | 嵌套边框、indigo | Token 色 + `nv-page` | 是 | **BLOCKED**：无流程实例可点 |
| 记忆管理 | `/memories` | `MemorySettingsPage.tsx` | 筛选贴表格 | 筛选 Card / 列表 Card 拆开 | 是 | 浏览器验证通过 |
| AI 管理中心 | `/manage` | `AIManagementPage.tsx` | 旧 padding | `nv-page-body` + Tabs 间距 | 是 | 浏览器验证通过 |
| Agent 评测 | `/manage?tab=evaluation` | `EvaluationCenterPage.tsx` | 操作列溢出 | 去掉多余 padding；数据集表 `scroll.x: 1400` | 是 | 浏览器验证通过（出现横向滚动条，操作列可达） |
| Skill / MCP / Agent | `/manage?tab=ecosystem` | `EcosystemManagementPage.tsx` | 旧色/间距 | 共享页布局 + 内层 Tabs | 是 | 浏览器验证通过 |
| 企业 AI 治理 | `/manage?tab=governance` | `GovernanceCenterPage.tsx` | 统计卡紧贴 | `nv-stat-grid` | 是 | 样式已改；本轮未切该 Tab 截图 |
| 广告创作 / 生成历史 | `/ads` `/creative-history` | `ComingSoon.tsx` | indigo、20px 圆角 | Token + 小圆角 | 是 | 先前会话已看到广告创作页 |
| Copilot 登录/独立 8019 | — | — | — | 未改入口 | — | 本轮以 Wujie `8015/copilot/*` 为准，独立端口未复测 |

### 6.2 Platform

| 页面 | 路由 | 文件 | 原有问题 | 修改 | 完成 | 验证 |
|---|---|---|---|---|---|---|
| 登录 | `/login` | `LoginPage.tsx` | 表单项间距 | `nv-form-stack` | 是 | 先前会话已见青绿主按钮 |
| 平台总览 | `/` | `OverviewPage.tsx` | 统计卡/表格间距 | `nv-stat-grid` + 数据源 Card | 是 | 浏览器打开；接口返回「网络异常」，属数据而非样式 |
| 数据概览 | `/data` | `DataHubPage.tsx` `DataOverviewPage` | 标题贴表格 | `nv-page` | 是 | 浏览器验证通过 |
| 数据源管理 / 同步 | `/data/sources` `/data/sync` | `DataSourcesPage` | 多表紧贴 | 多 Card + 20px gap | 是 | 浏览器验证通过 |
| 同步指标页 | `/data/metrics` | `MetricsPage` | 同上 | 同文件改造 | 是 | **未单独打开该路由** |
| AI 运行记录 | `/data/runtime` | `RuntimePage` | 第一阶段金标准 | 保持结构 | 是 | 浏览器回归通过 |
| Trace 详情 | `/data/traces/:source/:tenantId/:traceId` | `TraceDetailPage` | 第一阶段未逐面板适配 | `nv-page` + 多 Card + 顶栏按钮 | 是 | 浏览器验证通过 |
| 性能分析 | `/data/performance` | `PerformancePage.tsx` | 筛选贴图表 | 筛选 Card / 结果 Card | 是 | 浏览器验证通过 |
| AI 数据治理 | `/data/governance` | `GovernanceDashboardPage` | 指标挤在一起 | 指标卡 + 分布表 + 快捷入口 | 是 | 浏览器验证通过 |
| 用户反馈 | `/data/governance/feedbacks` | `GovernanceFeedbackPage` | 间距 | `nv-page` | 是 | DOM：h1 + 20px gap；未截图 |
| 样本工作台 | `/data/governance/samples` | `GovernanceSamplesPage` | 筛选/表单贴表格 | filter-bar + form-stack | 是 | DOM 确认；未截图 |
| 样本详情 | `/data/governance/samples/:id` | `GovernanceSampleDetailPage` | 面板间距 | `nv-page` | 是 | **BLOCKED**：未点进具体样本 |
| 评测概览 | `/eval` | `EvalOverviewPage` | 标题贴内容 | `nv-page` | 是 | 浏览器验证通过（最近任务接口网络异常） |
| 持续优化 | `/eval/optimization` | `OptimizationPage.tsx` | 卡片紧贴 | `nv-page` | 是 | DOM：20px gap |
| 对象与任务 | `/eval/targets` | `EvalTargetsPage` | 多表紧贴 | 三张 Card | 是 | DOM 确认 |
| 评测任务详情 | `/eval/jobs/:id` | `EvalJobDetailPage` | 多面板 | `nv-page` | 是 | **BLOCKED**：未打开具体任务 |
| 实验管理 | `/eval/experiments` | `ExperimentsPage.tsx` | 列表间距 | `nv-page` | 是 | DOM 确认 |
| 创建实验 | `/eval/experiments/new` | `ExperimentCreatePage.tsx` | 表单项/方案卡 | `nv-page` + `nv-form-stack` | 是 | 浏览器验证通过 |
| 实验详情 | `/eval/experiments/:id` | `ExperimentDetailPage.tsx` | 多面板 | `nv-page` | 是 | **BLOCKED**：未打开具体实验 |
| 持续评测计划 | `/eval/plans` | `EvalPlansPage.tsx` | 表单/列表 | form-stack | 是 | DOM 确认 |
| 版本对比 | `/eval/compare` | `EvalComparePage.tsx` | 筛选贴结果 | filter-bar | 是 | DOM 确认 |
| 回归案例 | `/eval/regression` | `EvalRegressionPage.tsx` | 表单间距 | form-stack | 是 | DOM 确认 |
| 质量门禁 | `/eval/gates` | `EvalGatesPage.tsx` | 筛选贴表 | filter-bar | 是 | DOM 确认 |
| 发布评估 | `/eval/releases` | `EvalReleasePage.tsx` | 表单/列表 | form-stack | 是 | DOM 确认 |
| 安全概览 | `/security` | `SecurityOverviewPage` | 标题贴表 | `nv-page` + 顶栏按钮 | 是 | 浏览器验证通过 |
| 风险事件 | `/security/events` | `SecurityEventsPage` | 筛选贴表 | 筛选 Card / 列表 Card | 是 | 浏览器验证通过 |
| 事件详情 | `/security/events/:id` | `SecurityEventDetailPage` | 面板间距 | `nv-page` | 是 | **BLOCKED**：当前无事件可点 |
| 风险规则 | `/security/rules` | `RiskRulesPage` | 列表间距 | `nv-page` | 是 | DOM 确认 |
| 告警记录 | `/security/alerts` | `AlertsPage` | 列表间距 | `nv-page` | 是 | DOM 确认 |
| 审计记录 | `/security/audit` | `AuditPage` | 列表间距 | `nv-page` | 是 | DOM 确认 |
| 治理报告 | `/reports` | `ReportsPage.tsx` | 双卡紧贴 | 20px Card gap；无二级菜单 | 是 | 浏览器验证通过 |
| 平台管理 | `/admin` | `AdminPage.tsx` | 标题贴表 | `nv-page` | 是 | 浏览器验证通过 |

Platform 列表页批量 DOM 抽检（history 切换）均得到 `gap: 20px` 且 `overflowX: false`。

### 6.3 其他微前端（只做兼容，不重构业务页）

| 应用 | 入口 | 验证 | 结论 |
|---|---|---|---|
| Shell | `localhost:8015` | Rail 80px、一级不可折叠、主题抽屉 | 通过 |
| ERP | `/erp/dashboard` | 二级菜单可折叠、青绿控件、嵌入正常 | 通过；KPI 卡间距仍是 ERP 原写法，**未改业务页** |
| Knowledge | `/knowledge/workbench` | 二级菜单、嵌入、主色按钮 | 通过；未逐页改 Knowledge |
| IAM | `/iam/dashboard` | 二级菜单、嵌入、深浅主题 | 通过；柔和深色切换成功后已恢复经典浅色 |

## 7. 浏览器与测试验收

环境：本机 `pnpm dev`；Shell `8015`（Wujie）；Platform 独立 `8020`（已登录平台管理员）。账号「测试1」。

| 检查 | 结果 |
|---|---|
| theme 单元测试 | **39/39 通过** |
| Copilot 单元测试 | **97/97 通过** |
| `tsc -b` copilot | 通过 |
| `tsc -b` platform | 通过 |
| 全站 `!important` | 主题 CSS 与本阶段页面 **0 处** |
| Shell Rail / 一级不可折叠 | 浏览器通过 |
| 二级菜单可折叠入口 | ERP/知识库/IAM 可见折叠按钮；本轮未再点按折叠动作 |
| 深浅主题 | 柔和深色 `--nv-bg-layout: #181C21`、`--nv-primary: #7CBEA9`；已恢复经典浅色 `#F4F6F7` / `#237867` |
| 自定义主题色 | 抽屉可打开并含自定义开关；**未实际保存自定义色值** |
| 浮层 | 主题设置 Drawer 正常；Platform 管理页角色 Select 下拉可见 |
| 横向滚动 | 抽检 Platform 页 `overflowX=false`；评测数据集宽表使用 `scroll.x`，滚动发生在表格内 |
| 文字选中/复制 | Token 仍为 `--nv-selection-*`；**本轮未做复制专项操作** |
| 第一阶段对话页 | Wujie 下未回归破坏（本阶段未改 `CopilotPage`） |
| 生产构建 / 1280·1440·1920 三宽度 | **本轮未跑** `vite build`，未切三种视口 |
| 数据库 / Redis | **不涉及** |

## 8. 异常与兼容性

- Platform 总览、评测概览「网络异常」：页面结构与间距正常，是接口错误提示，不是布局回归。
- Copilot 评测表操作列：浏览器中被挤出后，为该表增加 `scroll={{ x: 1400 }}`，不改列定义。
- Wujie：主题变量在 `:root, :host`；子应用点击需进入 shadowRoot。未改 Wujie 配置。
- Copilot 对话内 `IntentStatusCard` / `SkillRunCard` 仍有旧 indigo 工具色，属于第一阶段对话控件，**本阶段按禁止重做代表性界面未动**。
- 创建实验页方案列表仍用内部 `Card` + `space-y-3` 分组 Baseline/Variant，属于业务分组，不是页面级套娃。
- AI 管理中心 Tab 内的评测/生态页保留自己的模块标题，出现「管理中心标题 + 子模块标题」。未删子标题，以免丢失模块语义。
- ERP/Knowledge/IAM 业务页仍有局部 `text-slate-*`，按范围只修共享主题兼容，不批量重构。

## 9. 尚未解决

1. 无数据详情：**工作流详情、评测任务详情、实验详情、安全事件详情、治理样本详情** 仅完成样式改造，浏览器未进入真实记录。
2. `/data/metrics` 未单独打开。
3. 自定义主色保存、文字复制、二级菜单折叠点击、独立 Copilot `8019`、三档宽度、生产构建：未在本轮验收。
4. Copilot 对话气泡内少量旧 indigo 样式（第一阶段边界）。
5. Platform 部分接口「网络异常」需后端/环境，不是 UI 任务。

## 10. 面试总结

1. **为什么第二阶段不重选颜色？** 微前端视觉一致性来自共享 Token。另起一套会让 Shell 与子应用再次分叉，审查成本高于改几个页面。
2. **间距为什么必须共用类，而不是每页写 margin？** 第一阶段已经证明 inline Form 与 Tailwind gap 会叠距。统一 `.nv-page` / `.nv-filter-bar` 后，新增页面只要套类，不会再发明第三种间距。
3. **如何避免套娃 Card？** 外层页面负责 `nv-page-body` 与标题；内嵌列表只输出 `nv-page-section`。容器和面板职责分开。
4. **如何证明没改业务？** 路由、请求函数、列定义、权限码未动；git diff 集中在 className 与少量布局标签。数据库与 Redis 无迁移、无键变更。
5. **验收怎么分层？** 样式改了 ≠ 编译过 ≠ 单测过 ≠ 浏览器看过。无数据的详情页必须标 BLOCKED，不能用列表页截图冒充。
