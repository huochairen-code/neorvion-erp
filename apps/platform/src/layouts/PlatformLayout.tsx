import { ThemeSettingsTrigger } from '@neorvion/theme';
import {
  LogoutOutlined,
  AppstoreOutlined,
  DatabaseOutlined,
  ExperimentOutlined,
  SafetyCertificateOutlined,
  FileTextOutlined,
  SettingOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  DashboardOutlined,
  UnorderedListOutlined,
  SyncOutlined,
  LineChartOutlined,
  AuditOutlined,
  HistoryOutlined,
  AlertOutlined,
  CheckCircleOutlined,
  FileSearchOutlined,
  RocketOutlined,
  SwapOutlined,
  ControlOutlined,
  CommentOutlined,
  ScheduleOutlined,
  ClusterOutlined,
} from '@ant-design/icons';
import { Button, Layout, Menu, Select, Tag, Tooltip, type MenuProps } from 'antd';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { getMe, getTenants } from '@/api/platform';
import { logoutAccount } from '@/api/auth';
import { expireSession } from '@/api/client';
import { useFilterStore } from '@/stores/filter-store';

const { Sider } = Layout;

function menuItems(isAdmin: boolean): MenuProps['items'] {
  const items: MenuProps['items'] = [
    { key: '/', label: '平台概览' },
    {
      key: 'data',
      label: '数据中台',
      children: [
        { key: '/data', label: '数据概览' },
        { key: '/data/sources', label: '数据源管理' },
        { key: '/data/sync', label: '同步记录' },
        { key: '/data/runtime', label: 'AI 运行记录' },
        { key: '/data/performance', label: '性能分析' },
        { key: '/data/governance', label: 'AI 数据治理' },
        { key: '/data/governance/feedbacks', label: '用户反馈' },
        { key: '/data/governance/samples', label: '样本工作台' },
      ],
    },
    {
      key: 'eval',
      label: '评测中台',
      children: [
        { key: '/eval', label: '评测概览' },
        { key: '/eval/optimization', label: '持续优化' },
        { key: '/eval/targets', label: '对象与任务' },
        { key: '/eval/experiments', label: '实验管理' },
        { key: '/eval/plans', label: '持续评测计划' },
        { key: '/eval/compare', label: '版本对比' },
        { key: '/eval/regression', label: '回归案例' },
        { key: '/eval/gates', label: '质量门禁' },
        { key: '/eval/releases', label: '发布评估' },
      ],
    },
    {
      key: 'security',
      label: '安全风控',
      children: [
        { key: '/security', label: '安全概览' },
        { key: '/security/eval', label: '安全评测任务' },
        { key: '/security/eval/scenarios', label: '安全测试场景' },
        { key: '/security/eval/findings', label: '安全发现' },
        { key: '/security/eval/regression', label: '安全回归追踪' },
        { key: '/security/events', label: '风险事件' },
        { key: '/security/rules', label: '风险规则' },
        { key: '/security/alerts', label: '告警记录' },
        { key: '/security/audit', label: '审计记录' },
      ],
    },
    { key: '/reports', label: '治理报告' },
    {
      key: 'models',
      label: '模型治理',
      children: [
        { key: '/models', label: '模型管理' },
        { key: '/models/routing', label: '路由策略' },
        { key: '/models/cost', label: '成本分析' },
        { key: '/models/budgets', label: '预算管理' },
        { key: '/models/calls', label: '调用记录' },
      ],
    },
  ];
  if (isAdmin) items.push({ key: '/admin', label: '平台管理' });
  return items;
}

export function PlatformLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const tenantId = useFilterStore((s) => s.tenantId);
  const setTenantId = useFilterStore((s) => s.setTenantId);
  const client = useQueryClient();
  const me = useQuery({ queryKey: ['platform-me'], queryFn: getMe });
  const tenants = useQuery({ queryKey: ['platform-tenants'], queryFn: getTenants });

  const [collapsed, setCollapsed] = useState(false);
  const modules = [
    { key: '/', route: '/', label: '平台总览', short: '总览', icon: <AppstoreOutlined /> },
    { key: 'data', route: '/data', label: '数据中台', short: '数据', icon: <DatabaseOutlined /> },
    { key: 'eval', route: '/eval', label: '评测中台', short: '评测', icon: <ExperimentOutlined /> },
    {
      key: 'security',
      route: '/security',
      label: '安全风控',
      short: '风控',
      icon: <SafetyCertificateOutlined />,
    },
    {
      key: 'models',
      route: '/models',
      label: '模型治理',
      short: '模型',
      icon: <ClusterOutlined />,
    },
    {
      key: '/reports',
      route: '/reports',
      label: '治理报告',
      short: '报告',
      icon: <FileTextOutlined />,
    },
    ...(me.data?.platform_role === 'ADMIN'
      ? [
          {
            key: '/admin',
            route: '/admin',
            label: '平台管理',
            short: '管理',
            icon: <SettingOutlined />,
          },
        ]
      : []),
  ];
  const active =
    modules.find(
      (item) =>
        item.route === location.pathname ||
        (item.route !== '/' && location.pathname.startsWith(item.route + '/')),
    ) ?? modules[0];
  const group = menuItems(me.data?.platform_role === 'ADMIN')?.find(
    (item) => item?.key === active.key,
  );
  const children = group && 'children' in group ? group.children : undefined;
  const selected = children
    ?.filter(
      (item) =>
        item &&
        'key' in item &&
        (location.pathname === item.key || location.pathname.startsWith(String(item.key) + '/')),
    )
    .sort((a, b) => String(b?.key).length - String(a?.key).length)[0]?.key;
  const selectedKey = location.pathname.startsWith('/data/traces/')
    ? '/data/runtime'
    : location.pathname.startsWith('/eval/jobs/')
      ? '/eval/plans'
      : location.pathname.startsWith('/security/eval/findings/')
        ? '/security/eval/findings'
        : /^\/security\/eval\/\d+/.test(location.pathname)
          ? '/security/eval'
          : selected;
  const businessIcons: Record<string, React.ReactNode> = {
    '/data/sources': <DatabaseOutlined />,
    '/data/sync': <SyncOutlined />,
    '/data/runtime': <HistoryOutlined />,
    '/data/performance': <LineChartOutlined />,
    '/data/governance': <AuditOutlined />,
    '/data/governance/feedbacks': <CommentOutlined />,
    '/data/governance/samples': <FileSearchOutlined />,
    '/eval/optimization': <ControlOutlined />,
    '/eval/targets': <FileSearchOutlined />,
    '/eval/experiments': <ExperimentOutlined />,
    '/eval/plans': <ScheduleOutlined />,
    '/eval/compare': <SwapOutlined />,
    '/eval/regression': <HistoryOutlined />,
    '/eval/gates': <CheckCircleOutlined />,
    '/eval/releases': <RocketOutlined />,
    '/security/eval': <SafetyCertificateOutlined />,
    '/security/eval/scenarios': <FileSearchOutlined />,
    '/security/eval/findings': <AlertOutlined />,
    '/security/eval/regression': <HistoryOutlined />,
    '/security/events': <AlertOutlined />,
    '/security/rules': <ControlOutlined />,
    '/security/alerts': <AlertOutlined />,
    '/security/audit': <AuditOutlined />,
    '/models/routing': <ControlOutlined />,
    '/models/cost': <LineChartOutlined />,
    '/models/budgets': <CheckCircleOutlined />,
    '/models/calls': <HistoryOutlined />,
  };

  return (
    <div className="nv-workbench platform-workbench">
      <aside className="nv-app-rail" aria-label="平台模块">
        <div className="nv-rail-brand">
          <span className="nv-rail-mark" aria-label="Neorvion">
            N
          </span>
        </div>
        <nav className="nv-rail-nav">
          {modules.map((item) => (
            <Tooltip key={item.key} title={item.label} placement="right">
              <button
                type="button"
                className="nv-rail-item"
                aria-label={item.label}
                aria-current={active.key === item.key ? 'page' : undefined}
                onClick={() => navigate(item.route)}
              >
                {item.icon}
                <span>{item.short}</span>
              </button>
            </Tooltip>
          ))}
        </nav>
      </aside>
      <div className="nv-workbench-body">
        <header className="nv-topbar">
          <div className="nv-topbar-group platform-brand">
            <strong>Neorvion Platform</strong>
            <span>{active.label}</span>
          </div>
          <div className="nv-topbar-group">
            <Select
              allowClear
              placeholder="全部授权租户"
              style={{ width: 220 }}
              value={tenantId}
              onChange={(value) => setTenantId(value)}
              options={(tenants.data ?? []).map((item) => ({
                value: item.id,
                label: `${item.name} (${item.code})`,
              }))}
            />
            <Tag color={me.data?.platform_role === 'ADMIN' ? 'gold' : 'blue'}>
              {me.data?.platform_role === 'ADMIN' ? '平台管理员' : '只读查看者'}
            </Tag>
            <span className="platform-user">{me.data?.display_name}</span>
            <ThemeSettingsTrigger />
            <Button
              icon={<LogoutOutlined />}
              onClick={async () => {
                try {
                  await logoutAccount();
                } finally {
                  expireSession();
                  client.clear();
                  navigate('/login', { replace: true });
                }
              }}
            >
              退出
            </Button>
          </div>
        </header>
        <div className="nv-workbench-content">
          {children?.length ? (
            <Sider
              width={208}
              collapsedWidth={80}
              collapsed={collapsed}
              trigger={null}
              className="platform-secondary"
            >
              <div className="platform-secondary-heading">
                {!collapsed && <span>{active.label}</span>}
                <Button
                  type="text"
                  size="small"
                  aria-label={collapsed ? '展开业务菜单' : '收起业务菜单'}
                  icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
                  onClick={() => setCollapsed(!collapsed)}
                />
              </div>
              <Menu
                mode="inline"
                inlineCollapsed={collapsed}
                selectedKeys={selectedKey == null ? [] : [String(selectedKey)]}
                items={children.map((item, index) =>
                  item && 'label' in item
                    ? {
                        ...item,
                        icon:
                          index === 0 ? (
                            <DashboardOutlined />
                          ) : (
                            (businessIcons[String(item.key)] ?? <UnorderedListOutlined />)
                          ),
                      }
                    : item,
                )}
                onClick={({ key }) => navigate(key)}
              />
            </Sider>
          ) : null}
          <main className="platform-content">
            <Outlet />
          </main>
        </div>
      </div>
    </div>
  );
}
