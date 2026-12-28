# Neorvion UI 视觉规范 · 第一阶段

日期：2026-12-28。状态：源码已实施，真实浏览器视觉验收待完成。本文件是第二阶段 Cursor 的交接基准；主题运行机制仍以 `frontend-theme-system.md` 为准。

## 1. 背景与范围

旧 Shell 使用 220px 可折叠的一级 Menu，和子应用的业务侧栏争夺横向空间。Copilot 使用全局 14px 圆角、渐变按钮、半透明白侧栏和固定浅色 Skill 菜单；Platform 将模块及业务路由放在同一个菜单树，运行记录筛选区同时依赖 Tailwind 和 AntD 默认间距。

第一阶段建立中性石墨 + 低饱和青绿的工作台视觉。保留所有现有菜单入口、权限判断、租户切换、路由历史、微前端加载和业务调用；不修改数据库、Redis、后端 API、Agent 执行及 SSE 协议。未做所有业务界面的逐页适配。

## 2. 布局与视觉语言

```mermaid
flowchart TD
  A[进入工作台] --> B[最左侧固定应用导航 80px]
  B --> C[点击应用或 Platform 模块]
  C --> D[显示该应用的二级业务菜单]
  D --> E[打开业务页面]
  D --> F[折叠二级菜单]
  F --> E
  E --> G[内容区域独立滚动]
```

```text
┌─────────┬─────────────────────────────────────────┐
│ N       │ Neorvion              租户  主题  账号   │
│ ─────── ├───────────────┬─────────────────────────┤
│ 图标    │ 二级业务菜单   │ 页面标题 / 筛选 / 表格   │
│ 工作台  │ 图标 + 文字    │                         │
│         │ 可独立折叠     │ 内容区域独立滚动        │
│ 图标    │               │                         │
│ ERP     │               │                         │
│ ...     │               │                         │
│ 80 px   │ 208 px        │ 剩余空间                 │
└─────────┴───────────────┴─────────────────────────┘
```

Shell Rail 在视口全高布局中占固定宽度，而非用 `position: fixed` 盖住子应用。Rail 内部可独立滚动；右侧顶栏与内容区域不推动一级导航。Platform 为独立应用，复用相同 Rail 规范，按数据/评测/风控模块展示对应业务菜单；总览、报告、管理没有二级项时不占侧栏宽度。ERP/IAM 保留原有多级菜单及折叠机制；Knowledge 增加可折叠业务侧栏；Copilot 保留移动端覆盖式导航。

### 颜色

| 用途 | 经典浅色 | 柔和深色 | 变量 |
|---|---|---|---|
| 页面 | `#F4F6F7` | `#181C21` | `--nv-bg-layout` |
| 内容面板 | `#FFFFFF` | `#22272D` | `--nv-bg-container` |
| 主色 | `#237867` | `#7CBEA9` | `--nv-primary` |
| 主文字种子 | `#303846` | `#D5D9E0` | `--nv-text-primary`（对比度修正后） |
| 一级 Rail | `#20262D` | `#20262D` | `--nv-rail-bg` |
| Rail 常态文字 | `#BDC7CC` | `#BDC7CC` | `--nv-rail-text` |
| Rail Hover | `#303940` | `#303940` | `--nv-rail-hover` |

Rail Active：`--nv-rail-active` 为主色与 Rail 背景混合，`--nv-rail-active-text` 为主色与白色混合；左边 3px 选中标记。其他状态沿用 `--nv-bg-hover`、`--nv-bg-active`、`--nv-bg-selected`、`--nv-focus`、`--nv-primary-hover`、`--nv-primary-active`、`--nv-primary-text`。边框、次级文字、状态色、浮层用 `--nv-border`、`--nv-text-secondary`、`--nv-text-disabled`、`--nv-success`、`--nv-warning`、`--nv-error`、`--nv-info`、`--nv-bg-elevated`。不把固定的 Rail 深色当成全局背景。其他四个已有预设及自定义配色保留。

文字选择仍使用 `--nv-selection-bg` / `--nv-selection-text`，避免把选中文本背景误用为气泡底色。预设 ID 不变，旧用户选择经典浅色/柔和深色后自动使用新色值；自定义颜色不覆盖。

### 尺寸与布局变量

| 用途 | 值 | CSS 变量 |
|---|---:|---|
| Rail | 80px | `--nv-rail-width` |
| Rail 项 | 68×68px | `--nv-rail-item-size` |
| Rail 图标 | 25px | `--nv-rail-icon-size` |
| Rail 文字 | 11px | `--nv-rail-font-size` |
| Rail 项间隔 | 5px | `--nv-rail-item-gap` |
| 图标文字间隔 | 6px | `--nv-rail-label-gap` |
| Rail 项圆角 | 5px | `--nv-rail-radius` |
| 业务栏 | 208px | `--nv-sidebar-width` |
| 业务菜单行 | 38px | `--nv-menu-height` |
| 业务菜单图标/文字 | 16px / 13px | `--nv-menu-icon-size` / `--nv-menu-font-size` |
| 表单控件 | 4px | `--nv-radius-control` |
| Card | 6px | `--nv-radius-card` |
| 对话输入/气泡 | 8px | `--nv-radius-composer` |
| 行内间距 | 8px | `--nv-space-inline` |
| 组件间距 | 16px | `--nv-space-component` |
| Card 间距 | 20px | `--nv-space-card` |
| 页面边距 | 24px | `--nv-space-page` |
| 顶栏 | 56px | `--nv-header-height` |
| 对话正文/输入最大宽度 | 1040px | `--nv-chat-max-width` |

`packages/theme/src/adapters/antd.ts` 的 `createAntdThemeConfig` 提供全局 `borderRadius=4`、`controlHeight=32`，Menu 的 `itemHeight=38`、`itemBorderRadius=4`、`itemMarginBlock=2`、`itemMarginInline=8`、`iconSize=16`；Card 的 `borderRadiusLG=6`。Button 默认/主按钮/危险按钮不使用阴影。上述数字是 AntD 类型要求的数值映射，与 CSS 几何变量保持一致，不为每个应用再建 ThemeConfig。

## 3. 公共布局用法

共享类全部定义在 `packages/theme/src/styles/tokens.css`，由各应用 `index.css` 的 `@import '@neorvion/theme/styles.css'` 引入，不需要新 npm 包或额外全局 Provider。优先使用原生语义标签和已有 AntD 组件，而不是引入多层包装。

```tsx
<section className="nv-page">
  <header className="nv-page-header">
    <div><h1>业务页面名称</h1><p>必要的操作说明</p></div>
  </header>
  <Card title="筛选条件" size="small" className="nv-page-section">
    <Form layout="inline" className="nv-filter-bar">
      <Form.Item name="status"><Select /></Form.Item>
    </Form>
  </Card>
  <Card title="结果列表" className="nv-page-section">
    <Table scroll={{ x: 1100 }} />
  </Card>
</section>
```

实际用法见 `apps/platform/src/pages/data/RuntimePage.tsx`（`RuntimePage`）。筛选栏和数据表是两张独立面板；加载中/错误仅替换结果区域，不卸载筛选表单。原有 `onValuesChange`、查询参数、分页与详情链接仍保留。表格 `scroll.x` 防止窄屏挤压列；实际列宽待浏览器验收。

## 4. 间距审查及根本原因

- Copilot、Platform 的 Vite 均加载 `@tailwindcss/vite`，两者 `index.css` 都导入 Tailwind 与共享样式。实际 Vite 产物中确认 `.gap-2 { gap:calc(var(--spacing) * 2) }`、`.space-y-4` 及 `--spacing:.25rem` 存在；`space-y` 规则本身已给子节点设定 `--tw-space-y-reverse:0`。因此**并非 Tailwind 整体未加载**，不应给所有 margin/gap 加 `!important`。
- Wujie 已有 `apps/shell/src/micro/css-plugins.ts` 中 `tailwindV4ShadowCssPlugin()`，将构建 CSS 中的 `:root` 改写为 `:host`。`micro/apps.ts` 给四个应用注册此插件。共享 CSS 保留 `:root, :host`，并显式设置 `--spacing:0.25rem` 作为边界兜底。主题 Provider 仍通过 `collectThemeStyleTargets()` 把动态变量应用给 document/root/shadow host 等目标。构建期可确认规则存在；不能据此断言浏览器中所有 Shadow DOM 间距已正常。
- Platform Runtime 原先 `Form layout="inline" className="mb-4 gap-2"`。本地 AntD 6 的 `es/form/style/index.js` 中 `genInlineStyle` 确认 inline form 为 flex-wrap，并给 `.ant-form-item-inline` 默认 `marginInlineEnd`。这与外部 gap 叠加，形成双重间距；AntD 无层样式与 Tailwind utility cascade layer 的优先级也不同。现在用共享无层 `.nv-filter-bar.ant-form-inline` 明确 `display:flex; flex-wrap:wrap; gap:8px 16px`，子 Form.Item 清除 margin（作用域只限此类）。父级 `.nv-page` 统一 Card gap，避免 `mb-4` 与 Card 之间临时 margin 混搭。
- 本地 AntD 的 `es/space/index.js`：数字 size 转成 root `rowGap/columnGap` 内联样式，预设 size 使用 CSS 类。不要把业务页面所有 Space 机械替换掉；对于无法稳定确认的复杂容器，先在 DevTools 检查 computed `display`、`gap`、`margin`、`--spacing` 和样式来源。SideBar 导航与 Agent 详情关键分组使用显式 flex + gap，避免多个 spacing 来源叠用。
- 没有发现一种证据可以说明全站 Space 失效的统一根因；由于真实页面服务无法启动，具体问题页面的 computed style、AntD 注入位置和 shadow popup 间距仍需实际检查。第二阶段不得将未复现现象标记为已修复。

## 5. 实际代码调用链

```mermaid
flowchart TD
  A[Shell AppRouter / AppShell] --> B[ShellLayout: 按钮点击 openApp]
  B --> C[getMicroApp / getLastMicroHref / getMicroAppEntryHref]
  C --> D[React Router navigate]
  D --> E[对应 MicroApp 组件]
  E --> F[WujieHost: 保留原 props 与 route sync]
  F --> G[子应用 layout / 业务页面]
```

1. `apps/shell/src/app/router.tsx` 的 `AppRouter` → `AppShell`（`ShellLayout` + `Outlet`）。登录、租户守卫不变。
2. `apps/shell/src/layouts/ShellLayout.tsx` 的 `ShellLayout` 按 `myPermissions.permissions` 显示 Copilot 入口；Rail 按钮只将原先 Menu 的 key 交给 `openApp(key)`。应用入口从 `micro/apps.ts` 的 `getMicroApp` 获取，`getLastMicroHref` 读取原已访问路由，`getMicroAppEntryHref` 决定恢复路由或默认路径，再 `navigate`。
3. `apps/shell/src/micro/CopilotMicroApp.tsx` 的 `CopilotMicroApp` 仍调用 `buildMicroAppUrl`、`useMicroHostRouteSync`，把 token、tenantId、user、refresh/expire 与 `getThemeSnapshot` 作为 props 传给 `WujieHost` (`micro/wujie-host.tsx`)。没有改动 Wujie 配置、生命周期或路由桥。
4. `apps/copilot/src/App.tsx` → `TenantWorkspace` → `WorkbenchLayout` → `Sidebar` / `Outlet` → `CopilotPage` → `ChatMessage`、`AgentExecutionPanel`、`ChatComposer`。`WorkbenchLayout` 的权限请求仍要求 `copilot:use`。Composer 接收原 `value/running/skills` 和 `onSend/onStop/onSkillModeChange`，只是自绝对定位改成聊天滚动区后面的非滚动 flex 子项；不会覆盖最后一条消息。会话重命名/删除对话框通过 `App.useApp().modal` 接收主题上下文，操作回调不变。
5. `apps/platform/src/App.tsx` 中 `Guard` → `PlatformLayout`；通过 `location.pathname` 得到当前模块及最长匹配业务路由，原 `platform_role === 'ADMIN'` 决定管理入口。`Outlet` 渲染 `/data/runtime` 的 `RuntimePage`；`getTraces(page, extra)`（`apps/platform/src/api/platform.ts`）仍 GET `/api/v1/data/traces`，筛选和租户作用域保持现状。

主题链：`ThemeSettingsTrigger` → `ThemeSettings` → `ThemeManager` → `resolveTheme` / `deriveTokens` → `ThemeProvider` 调用 `applyCssVariables` → `ThemedConfigProvider` 调用 `createAntdThemeConfig`。HOST 仍由 `createHostThemeBroadcaster` 广播 snapshot，EMBEDDED 仍由 `attachEmbeddedThemeBridge` 接收；独立运行仍保持自己的本地偏好。`getPopupContainer` 仍由 Copilot 的 `runtime.ts` 定位子应用 root/shadow root。

## 6. 推荐阅读 5 个核心文件

| 顺序 | 文件 | 学习重点 |
|---|---|---|
| 1 | `packages/theme/src/styles/tokens.css` | CSS Token、Rail 与页面 spacing 类、selection |
| 2 | `packages/theme/src/adapters/antd.ts` | `createAntdThemeConfig`，组件库主题适配 |
| 3 | `apps/shell/src/layouts/ShellLayout.tsx` | `openApp`、固定一级导航、权限及选中态 |
| 4 | `apps/copilot/src/components/ChatComposer.tsx` | 主题化控件、Skill 下拉、原发送/停止回调 |
| 5 | `apps/platform/src/layouts/PlatformLayout.tsx` | `menuItems`、模块与业务菜单分层、租户选择 |

辅助文件：`packages/theme/src/presets.ts`、`constants.ts`、`color/derive.ts`、`resolve.ts` 和对应测试；`apps/copilot/src/components/Sidebar.tsx`、`WorkbenchLayout.tsx`、`BrandMark.tsx`、`ChatEmptyState.tsx`、`ChatMessage.tsx`、`AgentExecutionPanel.tsx`，`pages/CopilotPage.tsx`；`apps/knowledge/src/layouts/KnowledgeLayout.tsx`；`apps/platform/src/pages/data/RuntimePage.tsx`；三个应用的 `index.css`。数据库/迁移/Redis/API/Agent 服务代码无变更。

## 7. 代表性页面与验收步骤

前置条件：按本地已有启动方案启动 IAM/ERP/Knowledge/Copilot/Platform 后端，使用真实有权限账号及租户。另一个终端 `pnpm dev` 启动前端。

| 页面入口 | 操作 | 验收点 |
|---|---|---|
| `http://localhost:8015/` 登录后 | 逐项切换工作台/空间/ERP/知识库/Copilot/权限 | Rail 80×全高，项 68×68；无一级折叠入口；返回应用可恢复原路由 |
| Shell → ERP/IAM/Knowledge | 折叠/展开二级菜单、点击业务菜单 | 一级 Rail 尺寸不变化，业务路由正常 |
| Shell → Copilot | 新会话、搜索历史、重命名、删除 | 侧栏 208px；确认弹窗主题与当前主题一致、权限过滤正确 |
| Copilot | Skill 下拉搜索、选择 AUTO/MANUAL/NONE、发送一条查询、停止生成 | 小圆角，焦点清晰；最后一条消息不遮挡；原 SSE、工具及 Agent 状态显示正常 |
| Copilot | 选择 Markdown 正文和表格文本，复制粘贴 | 文字高亮对比足够，表格与复制不受影响 |
| `http://localhost:8020/data/runtime` | 切换模块、展开/折叠业务菜单、筛选服务、状态和 Trace ID | 双层导航、8/16px 筛选间距、20px Card gap，结果请求与分页正确 |
| Platform → AI 运行记录 → 查看链路 | 查看 Trace、回退列表 | 正确高亮 AI 运行记录；已有接口与权限不变 |

在 1280、1440、1920 宽度分别检查上述场景；切换经典浅色、柔和深色、任意自定义主色，检查浮层、选中态和浏览器刷新。进入子应用独立运行入口（如 Copilot 8019，独立模式仍需要合法租户上下文），检查主题设置是否保留其原能力。跨租户/无权限账户需要验证：不存在 `copilot:use` 时不显示入口，非 ADMIN 不显示平台管理；服务失败保持原业务错误提示。与后端一致性、超时、重试、服务重启相关逻辑没有修改，本轮不主张新增后端异常处理能力。

## 8. 第二阶段 Cursor 适配边界

- Platform：`apps/platform/src/pages/data/`（除 RuntimePage 代表性列表）、`pages/eval/`、`pages/security/`、`pages/reports/`、`pages/admin/`、`OverviewPage.tsx`。TraceDetailPage 尚未逐个面板适配。
- Copilot：`apps/copilot/src/pages/` 中任务、洞察、管理、记忆、工作流等页面；`components/` 中审批、草稿、工具详情等大量业务控件；保留 Markdown 与表格渲染。
- ERP/IAM/Knowledge：共享 AntD Menu/控制尺寸和侧栏已接入，不逐页改动；第二阶段只在遵循业务规范的前提下适配各页。
- 不重建主题体系，不复制一套 CSS/AntD token，不改 API、权限、路由、缓存、SSE、执行逻辑。使用 `--nv-*` 与共享布局类；不使用大量 `!important`、固定白底/黑字、渐变、玻璃背景、大圆角、任意散落 margin。
- 先确认本阶段真实视觉，再批量改造；每批挑一个典型表单/表格/弹窗验证深浅主题与自定义配色。业务页面上的现有颜色型状态 Tag 不要机械删除。

## 9. 测试、截图、未验证事项

已有本地依赖可直接执行 `node_modules/.bin/tsc.cmd -b`、`vite.cmd build` 和 `vitest.cmd run`。项目 pnpm 12.3.4 通过 Corepack 下载时因网络 DNS `ENOTFOUND registry.npmjs.org` 失败，未修改包管理器或 lockfile。

| 检查 | 状态 |
|---|---|
| Shell/Copilot/Platform/Knowledge/ERP/IAM TypeScript | 通过 |
| Shell、Copilot、Platform Vite 生产构建 | 通过；有 >500kB chunk 警告，未做拆包优化 |
| 主题包单元测试 | 39/39 |
| Shell 测试 | 33/33 |
| Copilot 测试 | 97/97 |
| Knowledge 测试 | 22/22 |
| Vite 真实样式产物检查 | 已确认共享变量、Rail、gap、space-y 和 filter-bar 规则生成 |
| 真实浏览器局部验证 | 已从桌面 Chrome 的 `localhost:8020/` 页面可访问性树观察到新 Rail、总览/数据/评测/风控/报告/管理入口、租户选择、主题按钮和退出；业务内容报告“加载失败：网络异常” |
| 完整浏览器验收 | BLOCKED：执行环境内启动 8015、8019、8020 时全部返回 `listen EACCES`；现有桌面页面后端请求亦未成功。未确认二级菜单实际尺寸、折叠及业务交互 |
| 截图、三种分辨率、真实主题切换及真实 SSE | 未验证；截图采集未返回目标页面，未保存截图文件，不用模拟图冒充 |
| 真实模型 / 集成 / 生产环境验收 | 本次未执行 |

## 10. 面试复盘

1. 为什么拆两级导航？一级是应用入口，二级是业务能力；分开可以减少横向空间占用，并且折叠业务菜单时不会丢失应用导航。
2. 为什么使用主题 Token？颜色和尺寸由共享层维护，多个微前端统一视觉；自定义主题只改种子值，应用不必知道具体色号。
3. 怎么兼容 Wujie？将根级 CSS 变量放在 `:root/:host`，使用现有 snapshot 同步，子应用保持独立主题 Provider，不依赖宿主 DOM 查询业务元素。
4. Space 和 gap 为什么不好用？先看容器布局，再看真实 CSS 来源；AntD inline form 默认 item margin 与 gap 叠加，需要用局部共享 FilterBar 统一间距，而不是全局强制覆盖。
5. 如何保持改造边界？以现有权限、路由、请求及回调为边界，只调整 React 布局、共享 CSS 与主题适配，用类型检查、组件测试及真实浏览器场景分层确认。
